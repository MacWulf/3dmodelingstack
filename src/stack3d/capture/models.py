"""Pinned optional MediaPipe models and their on-demand provisioning."""

import os
from pathlib import Path
import sys
import tempfile

import httpx

from ..platform import catalog
from ..storage import digest
from . import v2

MODELS = {
    "face": ("face_landmarker/face_landmarker", "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"),
    "hand": ("hand_landmarker/hand_landmarker", "fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1"),
    "pose": ("pose_landmarker/pose_landmarker_lite", "59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a"),
}

def model_path(root, key):
    return root / "models" / "motion" / (MODELS[key][0].split("/")[-1] + ".task")


def metadata(key):
    path, checksum = MODELS[key]
    url = f"https://storage.googleapis.com/mediapipe-models/{path}/float16/1/{path.split('/')[-1]}.task"
    return {"url": url, "sha256": checksum}


def capabilities(root):
    cfg = catalog.settings(root)
    return {
        "tool": "motion_capture", "guidance": "motion-capture-guide",
        "automatic_download": False, "selection": "source prefix (head uses face)",
        "v2_profiles": sorted(cfg.get("motion_v2", {})), "v2_revision": v2.REVISION,
        "video_python": cfg.get("motion_python") or sys.executable,
        "models": {key: {**metadata(key), "present": model_path(root, key).is_file()} for key in MODELS},
        "limits": "Single subject, CFR. Review licenses and playback. V2 requires local setup or matching prediction.",
    }


def provision(root, key, download):
    path = model_path(root, key)
    info = metadata(key)
    if path.exists():
        if digest(path) != info["sha256"]:
            raise ValueError(f"Incorrect {key} model checksum at {path}")
        return str(path)
    if not download:
        raise ValueError(f"Missing {path}. Review terms before setting download_missing=true")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        candidate = Path(temp) / path.name
        with httpx.stream("GET", info["url"], timeout=90) as response, candidate.open("wb") as stream:
            response.raise_for_status()
            for chunk in response.iter_bytes():
                if stream.tell() + len(chunk) > 16 * 1024**2:
                    raise ValueError("Unexpected task model size")
                stream.write(chunk)
        if digest(candidate) != info["sha256"]:
            raise ValueError(f"Incorrect {key} download checksum")
        os.replace(candidate, path)
    return str(path)
