"""MoCapAnything V2 video2pose2rot bridge. Only operator-owned profiles run code."""

import math
import os
from pathlib import Path

from ..process import hidden_run
import shutil
import subprocess
import tempfile

from ..storage import digest, read

REVISION = "c99fb22c2f6001958c73c197065322b98ca0b93b"


def rotations(path, names, count):
    # Upstream npy2bvh writes one ZYX triplet per joint and a constant
    # 30 Hz header, even for 15 Hz inputs. Use source frame indices.
    if path.stat().st_size > 64 * 1024**2:
        raise ValueError("Oversized V2 result")
    columns = []
    channels = {name: [] for name in names}
    with path.open(encoding="utf-8-sig") as reader:
        joint = None
        for line in reader:
            line = line.strip()
            if line == "MOTION":
                break
            if line.startswith(("ROOT ", "JOINT ")):
                joint = line.split(maxsplit=1)[1]
            if line.startswith("CHANNELS "):
                expected = ["Zrotation", "Yrotation", "Xrotation"]
                if not columns:
                    expected = ["Xposition", "Yposition", "Zposition"] + expected
                if joint is None or line.split()[1:] != [str(len(expected)), *expected]:
                    raise ValueError("Expected V2 ZYX BVH")
                columns.extend(f"v2.{joint}.{key[0].lower()}" if key.endswith("rotation")
                               else None for key in expected)
                joint = None
        if reader.readline().split() != ["Frames:", str(count)] or not reader.readline().startswith("Frame Time:"):
            raise ValueError("Expected V2 BVH with exactly one row per video frame")
        if any(columns.count(name) != 1 for name in names):
            raise ValueError("Unknown or ambiguous V2 joint axis")
        indices = {name: columns.index(name) for name in names}
        for _ in range(count):
            values = list(map(float, reader.readline().split()))
            if len(values) != len(columns) or not all(map(math.isfinite, values)):
                raise ValueError("Invalid V2 motion row")
            for name, index in indices.items():
                channels[name].append((math.radians(values[index]), 1.))
        if reader.read().strip():
            raise ValueError("Trailing V2 samples")
    return channels


def infer(profile, video, folder):
    repo = Path(profile["repo"]).resolve(strict=True)
    config = (repo / profile["config"]).resolve(strict=True)
    pins = {
        "checkpoints/video2pos2rot_epoch60.pt": "f201f553225e937c743486db05c1edf10af37dce096d0c0e8722dda90de0b28f",
        "briaai/RMBG-1.4/model.safetensors": "46ef7fe46f2ae284d8f1aaa24bfa5fca5ef25a34e2c7caa890a0029eb100e87f",
        "facebook/dinov2-large/model.safetensors": "399fba97a95f22c36834418bc69373364a99af3a1153da1c0fb31db567c92e23",
    }
    for path, checksum in pins.items():
        if digest(repo / path) != checksum:
            raise ValueError(f"Unexpected V2 dependency checksum for {path}")
    provenance = {"revision": profile["revision"], "config_sha256": digest(config),
                  "model_sha256": pins, "reference": profile["reference"]}
    if profile["revision"] != REVISION:
        raise ValueError(f"Use pinned MoCapAnything V2 revision {REVISION}")
    # All generated frames and upstream cleanup stay inside this unique run.
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        work = Path(temp)
        inputs = work / "inputs"
        inputs.mkdir()
        shutil.copyfile(video, inputs / ("source" + video.suffix.lower()))
        env = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", MPLBACKEND="Agg")
        with (folder / "v2.log").open("wb") as log:
            result = hidden_run([profile["python"], "-I", Path(__file__).with_name("run_v2.py"),
                            config, work, profile["reference"]], cwd=repo,
                           stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                           env=env, timeout=3600)
        prediction = work / "output/capture_rot6d_pred.bvh"
        if result.returncode or not prediction.is_file():
            raise ValueError(f"Expected one V2 prediction, inspect {folder / 'v2.log'}")
        provenance.update(read(work / "runtime.json"))
        return Path(shutil.copyfile(prediction, folder / "prediction.bvh")), provenance
