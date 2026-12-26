"""Calibrated reference sets for individual generation steps and reviewed repairs."""

import math
import shutil
from pathlib import Path
from typing import Literal

from PIL import Image, ImageChops, ImageStat
from pydantic import BaseModel, ConfigDict, Field

from ..storage import atomic, digest, read
from .evidence import check_files

ANGLES = {"front": 0, "side": 90, "back": 180, "threequarter": 35}
# Preserve the legacy order of collected preview evidence.
REVIEW_VIEWS = ("front", "back", "side", "threequarter")
Point = tuple[float, float]


class Reference(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    file: str
    origin: Literal["observed", "inferred"]
    landmarks: dict[str, Point] = Field(default_factory=dict)


class ViewSet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    strategy: Literal["auto", "review", "synthesis"] = "auto"
    reason: str = Field(min_length=1)
    images: dict[str, Reference]
    infer_from: int | None = Field(default=None, ge=1)
    occluded: list[str] = Field(default_factory=list)


def calibration(spec):
    refs = spec.images
    if (
        set(refs) - ANGLES.keys()
        or "front" not in refs
        or refs["front"].origin != "observed"
    ):
        raise ValueError("Supply observed front and known view names")
    keys = set(refs["front"].landmarks)
    if len(refs) > 1 and not keys:
        raise ValueError("Mark at least one common attachment landmark")
    for ref in refs.values():
        if set(ref.landmarks) != keys or any(
            not 0 <= v <= 1 for p in ref.landmarks.values() for v in p
        ):
            raise ValueError("Use identical landmark labels and normalized coordinates")
    for key in keys:
        x, y = refs["front"].landmarks[key]
        for name, ref in refs.items():
            u, v = ref.landmarks[key]
            if abs(y - v) > 0.03 or (name == "back" and abs(1 - x - u) > 0.03):
                raise ValueError("Landmark height or handedness mismatch: " + key)
            if name == "threequarter" and "side" in refs:
                z = refs["side"].landmarks[key][0]
                theta = math.radians(35)
                if (
                    abs(
                        0.5
                        + (x - 0.5) * math.cos(theta)
                        + (z - 0.5) * math.sin(theta)
                        - u
                    )
                    > 0.04
                ):
                    raise ValueError("Off-axis landmark mismatch: " + key)


def mask(image):
    if "A" not in image.getbands():
        return None
    alpha = image.getchannel("A").point(lambda x: 255 if x > 127 else 0)
    if not alpha.getbbox():
        raise ValueError("Empty reference silhouette")
    return alpha if alpha.getextrema()[0] == 0 else None


def prepare(root, path, s, inputs, component):
    from .flow import incoming

    a = s["history"][-1]
    files = {}
    if a.get("repair_source"):
        src = s["history"][a["repair_source"] - 1]
        if "reference_set" not in src["files"]:
            return files, None
        check_files(src)
        for key, f in src["files"].items():
            if key.startswith("reference_"):
                files[key] = Path(shutil.copyfile(f, path / Path(f).name))
        return files, None
    if "views" not in inputs:
        return files, None
    if a["stage"] not in ("generate", "part"):
        raise ValueError("Select views on a generation or part")
    spec = ViewSet.model_validate(inputs.pop("views"))
    calibration(spec)
    prior = None
    if spec.infer_from:
        if spec.infer_from >= a["attempt"]:
            raise ValueError("Use a previous candidate")
        prior = s["history"][spec.infer_from - 1]
        if (
            prior["decision"] != "revise"
            or prior["index"] != a["index"]
            or prior["inputs_from"] != a["inputs_from"]
            or "framing" not in prior["files"]
        ):
            raise ValueError(
                "Inferred views require a rejected, aligned candidate of this component"
            )
        check_files(prior)
    records = {}
    # Front is always observed and visited first. All observed reference
    # dimensions must match; inferred proposals can be normalized to that basis.
    size = None
    height = None
    for name in ANGLES:
        ref = spec.images.get(name)
        if ref:
            src = incoming(root, ref.file, {".png"})
        elif prior:
            src = Path(prior["files"][name])
        else:
            continue
        key = "reference_" + name
        dst = path / (key + ".png")
        original_hash = digest(src)
        origin = ref.origin if ref else "inferred"
        with Image.open(src) as original:
            if original.format != "PNG" or original.width != original.height or original.width > 4096:
                raise ValueError("Use square PNGs up to 4096 pixels")
            original_size = original.size
            if size and original_size != size:
                if origin == "observed":
                    raise ValueError("Use matching observed square PNGs")
                original.resize(size, Image.Resampling.LANCZOS).save(dst, format="PNG")
            else:
                shutil.copyfile(src, dst)
            size = size or original_size
        files[key] = dst
        with Image.open(dst) as im:
            im.load()
            silhouette = mask(im)
            if silhouette:
                _, top, _, bottom = silhouette.getbbox()
                if (
                    height
                    and max(abs(top - height[0]), abs(bottom - height[1]))
                    > 0.05 * im.height
                ):
                    raise ValueError("Inconsistent scale or vertical registration")
                height = height or (top, bottom)
        records[name] = dict(
            origin=origin,
            original_sha256=original_hash,
            original_size=list(original_size),
            normalized_size=list(size),
            resampled=original_size != size,
            angle=ANGLES[name],
            landmarks=ref.landmarks if ref else {},
            sha256=digest(dst),
            inferred_from=None if ref else spec.infer_from,
        )
    capable = "multiview" in component.get("traits", []) and "argv" in component
    if spec.strategy == "synthesis" and (not capable or len(records) < 2):
        raise ValueError("Multi-view synthesis needs two views and a multiview adapter")
    use = bool(capable and len(records) > 1 and spec.strategy != "review")
    report = dict(
        strategy="synthesis" if use else "review",
        reason=spec.reason,
        views=records,
        occluded=spec.occluded,
        unverified=[
            n for n in ANGLES if records.get(n, {}).get("origin") != "observed"
        ],
        frame="orthographic, upright, centered, normalized XY, 35 degrees from front toward right",
    )
    files["reference_set"] = path / "reference_set.json"
    atomic(files["reference_set"], report)
    return files, report if use else None


def compare(path, files):
    report = read(files["reference_set"])
    scores = {}
    for name, ref in report["views"].items():
        src = files["reference_" + name]
        if digest(src) != ref["sha256"]:
            raise ValueError("Reference changed during generation")
        with Image.open(src) as original, Image.open(files[name]) as candidate:
            candidate = candidate.resize(original.size)
            left, right = mask(original), mask(candidate)
            metrics = {"origin": ref["origin"], "silhouette_iou": None, "rgb_mae": None}
            if left and right:
                common = ImageChops.darker(left, right)
                union = ImageChops.lighter(left, right)
                metrics["silhouette_iou"] = (
                    ImageStat.Stat(common).sum[0] / ImageStat.Stat(union).sum[0]
                )
                if common.getbbox():
                    delta = ImageChops.difference(
                        original.convert("RGB"), candidate.convert("RGB")
                    )
                    metrics["rgb_mae"] = sum(ImageStat.Stat(delta, common).mean) / 3
            scores[name] = metrics
    files["view_report"] = path / "view_report.json"
    atomic(
        files["view_report"],
        dict(
            comparison=scores,
            unverified=report["unverified"],
            occluded=report["occluded"],
            note="Inferred views are hypotheses. Inspect all four renders, joins and hidden regions.",
        ),
    )


def approval_gate(a):
    if "reference_set" not in a["files"] and not (
        a["stage"] == "part" and a.get("repair_source")
    ):
        return
    reviews = a.get("view_findings") or {}
    for name in ANGLES:
        row = reviews.get(name)
        if (
            name not in a["files"]
            or not isinstance(row, dict)
            or row.get("pass") is not True
            or not all(
                isinstance(row.get(k), str) and row[k].strip()
                for k in ("geometry", "texture")
            )
        ):
            raise ValueError("Record passing geometry and texture findings for " + name)
    if not all(
        isinstance(reviews.get(k), str) and reviews[k].strip()
        for k in ("joins", "unverified")
    ):
        raise ValueError("Document attachment joins and unverified regions")
