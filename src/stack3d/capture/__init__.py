"""Local motion capture. Models are provisioned only for selected channels."""

import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import httpx

from ..platform import catalog, flow
from ..storage import atomic, digest, read
from . import v2
from .schema import MAX_FRAMES, Motion, Request, compose

MODELS = {
    "face": ("face_landmarker/face_landmarker", "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"),
    "hand": ("hand_landmarker/hand_landmarker", "fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1"),
    "pose": ("pose_landmarker/pose_landmarker_lite", "59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a"),
}
VIDEO = {".mp4", ".mov", ".avi", ".mkv"}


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


def execute(cmd, log, timeout):
    with log.open("wb") as stream:
        result = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=stream,
                                stderr=subprocess.STDOUT, timeout=timeout)
    if result.returncode:
        raise ValueError(f"See {log}: " + log.read_bytes()[-800:].decode(errors="replace"))


def capture(root, request: Request):
    video = flow.incoming(root, request.video_file, VIDEO)
    source = {"video_sha256": digest(video), "request": request.model_dump()}
    if request.target_file:
        target = flow.incoming(root, request.target_file, {".glb"})
        if flow.validate_glb(target).get("animations"):
            raise ValueError("Use a static GLB to avoid replacing existing clips")
        source["target_sha256"] = digest(target)
    cfg = catalog.tools(root)
    profile = cfg.get("motion_v2", {}).get(request.v2_profile) if request.v2_profile else None
    if request.v2_profile and not profile:
        raise ValueError("Unknown motion_v2 profile. Read motion-capture-guide")
    if request.v2_bvh:
        bvh = flow.incoming(root, request.v2_bvh, {".bvh"})
    python = cfg.get("motion_python") or sys.executable
    groups = request.components
    keys = sorted(groups.keys() & MODELS.keys())
    if not cfg.get("motion_python"):
        for package in ["cv2"] + (["mediapipe"] if keys else []):
            if importlib.util.find_spec(package) is None:
                raise ValueError(f"Missing {package}. Read motion-capture-guide for optional setup")
    models = {k: provision(root, k, request.download_missing) for k in keys}
    source["models"] = {k: metadata(k) for k in keys}
    folder = Path(tempfile.mkdtemp(prefix="capture-", dir=root / "imports"))
    params = folder / "decode.json"
    raw = folder / "samples.json"
    atomic(params, dict(video=str(video), models=models, names=[name for k in keys for name in groups[k]],
                        limit=301 if "v2" in groups else MAX_FRAMES))
    execute([python, "-I", Path(__file__).with_name("video.py"), params, raw], folder / "video.log", 1800)
    data = read(raw)
    source["versions"] = data.pop("versions")
    if "v2" in groups:
        if profile:
            bvh, source["v2"] = v2.infer(profile, video, folder)
        else:
            source["v2"] = {"mode": "user-supplied prediction, alignment unverified"}
        source["v2"]["bvh_sha256"] = digest(bvh)
        data["channels"].update(v2.rotations(bvh, groups["v2"], len(data["timestamps_ms"])))
    motion = Motion.model_validate(data)
    if digest(video) != source["video_sha256"]:
        raise ValueError("Video changed during capture")
    layers, stats = compose(motion, request)
    if not any(row["accepted"] for row in stats.values()):
        raise ValueError("No usable detections. Check channels, visibility and confidence")
    atomic(folder / "motion.json", motion.model_dump())
    atomic(folder / "provenance.json", source)
    result = dict(status="review", directory=str(folder), frames=len(motion.timestamps_ms),
                  fps=motion.fps, stats=stats, components=sorted(groups),
                  motion=str(folder / "motion.json"), provenance=str(folder / "provenance.json"))
    if request.target_file:
        plan = folder / "layers.json"
        out = folder / "capture.glb"
        atomic(plan, {"fps": motion.fps, "count": result["frames"], "layers": layers})
        if digest(target) != source["target_sha256"]:
            raise ValueError("Target changed during capture")
        execute([cfg["blender"], "-b", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1",
                 "--python", catalog.BASE / "engines/blender/capture.py", "--", target, plan, out],
                folder / "blender.log", 900)
        doc = flow.validate_glb(out)
        animations = doc.get("animations", [])
        if len(animations) != 1 or not animations[0].get("channels"):
            raise ValueError("Expected one synchronized GLB animation")
        animation = animations[0]
        paths = {c["target"]["path"] for c in animation["channels"]}
        expected = {"weights" if row["target"]["kind"] == "morph" else "rotation" for row in layers}
        times = [doc["accessors"][s["input"]] for s in animation["samplers"]]
        end = (result["frames"] - 1) / motion.fps
        if not expected <= paths or any(
            abs(t["min"][0]) > 1e-4 or abs(t["max"][0] - end) > 1e-4 for t in times
        ):
            raise ValueError("GLB lost requested tracks or source timing")
        result.update(asset=str(out), blend=str(out.with_suffix(".blend")), sha256=digest(out),
                      source_file=out.relative_to(root / "imports").as_posix(), layers=str(plan))
    atomic(folder / "report.json", result)
    return result
