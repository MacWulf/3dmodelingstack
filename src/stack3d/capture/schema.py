"""CFR motion tracks and explicit per-channel retargeting. No inference imports."""

import math
import re
from collections import defaultdict
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Name = Annotated[str, Field(min_length=1, max_length=256)]
Score = Annotated[float, Field(ge=0, le=1)]
MAX_FRAMES = 4000


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)


class Target(Record):
    kind: Literal["rotation", "ik", "morph"]
    name: Name
    axis: Literal["x", "y", "z"] | None = None
    mesh: Name | None = None
    chain: int | None = Field(default=None, ge=1, le=8)

    @model_validator(mode="after")
    def fields_for_kind(self):
        morph = self.kind == "morph"
        if (self.mesh is not None) != morph or (self.axis is None) != morph:
            raise ValueError("Morph needs mesh and no axis. Bones need axis and no mesh")
        if (self.chain is not None) != (self.kind == "ik"):
            raise ValueError("Only IK requires a chain length")
        return self


class Binding(Record):
    source: Name
    target: Target | None = None
    priority: int = 0
    gain: float = 1
    offset: float = 0
    minimum: float | None = None
    maximum: float | None = None

    @model_validator(mode="after")
    def limits(self):
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("Reversed limits")
        return self

    def apply(self, value):
        value = value * self.gain + self.offset
        if not math.isfinite(value):
            raise ValueError("Non-finite retargeted value")
        if self.minimum is not None:
            value = max(self.minimum, value)
        if self.maximum is not None:
            value = min(self.maximum, value)
        if self.target.kind == "morph":
            value = min(1., max(0., value))
        return value


class Request(Record):
    video_file: Name
    origin: Name
    license: Name
    tracks: list[Binding] = Field(min_length=1, max_length=512)
    target_file: Name | None = None
    v2_profile: Name | None = None
    v2_bvh: Name | None = None
    download_missing: bool = Field(default=False, strict=True)
    min_confidence: Score = 0.5
    max_gap: int = Field(default=3, ge=0, le=120)
    missing: Literal["error", "hold", "neutral"] = "error"

    @model_validator(mode="after")
    def check_request(self):
        if bool(self.target_file) != any(t.target for t in self.tracks):
            raise ValueError("Provide a static target GLB exactly when mapping channels")
        if int(bool(self.v2_profile)) + int(bool(self.v2_bvh)) != int("v2" in self.components):
            raise ValueError("V2 tracks require exactly one operator profile or reviewed BVH")
        self.layers()
        return self

    @property
    def components(self):
        groups = defaultdict(set)
        for t in self.tracks:
            prefix, _, path = t.source.partition(".")
            if prefix not in ("face", "head", "hand", "pose", "v2") or not path:
                raise ValueError("Use face, head, hand, pose or v2 source channels")
            if prefix == "head" and path not in ("x", "y", "z"):
                raise ValueError("Use head.x, head.y or head.z")
            if prefix == "pose" and not re.fullmatch(r"([0-9]|[12][0-9]|3[0-2])\.[xyz]", path):
                raise ValueError("Use pose.0.x through pose.32.z")
            if prefix == "hand" and not re.fullmatch(
                r"(Left|Right)\.(([0-9]|1[0-9]|20)\.[xyz]|(2|3|6|7|10|11|14|15|18|19)\.bend)", path
            ):
                raise ValueError("Use a named hand, landmark index and valid axis or bend")
            if prefix == "v2" and not re.fullmatch(r".+\.[xyz]", path):
                raise ValueError("Use v2.JointName.x, y or z")
            groups["face" if prefix == "head" else prefix].add(t.source)
        return {key: sorted(names) for key, names in groups.items()}

    def layers(self):
        channels = defaultdict(list)
        chains = {}
        for track in self.tracks:
            t = track.target
            if t:
                if t.kind == "ik" and chains.setdefault(t.name, t.chain) != t.chain:
                    raise ValueError("One chain length per IK effector")
                layers = channels[t.kind, t.mesh, t.name, t.axis]
                if any(row.priority == track.priority for row in layers):
                    raise ValueError("Competing channels require distinct priorities")
                layers.append(track)
        return [sorted(rows, key=lambda row: -row.priority) for rows in channels.values()]


class Motion(Record):
    version: Literal[1] = 1
    fps: float = Field(ge=1, le=120)
    timestamps_ms: list[int] = Field(min_length=2, max_length=MAX_FRAMES)
    # null = absent, otherwise [value, confidence proxy]
    channels: dict[Name, list[tuple[float, Score] | None]]

    @model_validator(mode="after")
    def aligned(self):
        count = len(self.timestamps_ms)
        if self.timestamps_ms != [round(i * 1000 / self.fps) for i in range(count)]:
            raise ValueError("Invalid source clock")
        if not self.channels or any(len(row) != count for row in self.channels.values()):
            raise ValueError("Missing or unsynchronized channels")
        return self


def repair(samples, request, angle):
    values = [s[0] if s and s[1] >= request.min_confidence else None for s in samples]
    valid = [i for i, v in enumerate(values) if v is not None]
    filled = 0
    for a, b in zip(valid, valid[1:]):
        if angle:
            values[b] = values[a] + math.remainder(values[b] - values[a], math.tau)
        if b - a - 1 <= request.max_gap:
            for i in range(a + 1, b):
                values[i] = values[a] + (values[b] - values[a]) * (i-a) / (b-a)
                filled += 1
    return values, {"accepted": len(valid), "interpolated": filled,
                    "missing": len(values) - len(valid) - filled}


def compose(motion, request):
    stats, sources, output = {}, {}, []
    for name in {track.source for track in request.tracks}:
        angle = name.startswith(("head.", "v2."))
        sources[name], stats[name] = repair(motion.channels[name], request, angle)
    for layers in request.layers():
        values = []
        used = defaultdict(int)
        for i in range(len(motion.timestamps_ms)):
            for layer in layers:
                value = sources[layer.source][i]
                if value is not None:
                    values.append(layer.apply(value))
                    used[layer.source] += 1
                    break
            else:
                if request.missing == "error" or (request.missing == "hold" and not values):
                    raise ValueError(f"No usable layer for {layers[0].target.name} at frame {i}")
                values.append(values[-1] if request.missing == "hold" else 0.)
        if not used:
            raise ValueError(f"No detections for {layers[0].target.name}")
        output.append(dict(target=layers[0].target.model_dump(), values=values, used=dict(used)))
    return output, stats
