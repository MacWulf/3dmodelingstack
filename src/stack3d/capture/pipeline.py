"""Coordinate the validated capture steps without loading inference models here."""

from dataclasses import dataclass
import importlib.util
from pathlib import Path

from ..process import hidden_run
import subprocess
import sys
import tempfile

from ..blender import blender_command
from ..platform import catalog, flow
from ..quality.animation import check_capture
from ..quality.appearance import verify_appearance
from ..quality.glb_data import BinaryGLB
from ..storage import atomic, digest, read
from . import v2
from .models import MODELS, metadata, provision
from .schema import MAX_FRAMES, Motion, Request, compose

VIDEO = {".mp4", ".mov", ".avi", ".mkv"}


@dataclass(frozen=True)
class _Inputs:
    video: Path
    target: Path | None
    bvh: Path | None
    cfg: dict
    profile: dict | None
    source: dict


def _resolve_inputs(root, request):
    video = flow.incoming(root, request.video_file, VIDEO)
    source = {"video_sha256": digest(video), "request": request.model_dump()}
    target = None
    if request.target_file:
        target = flow.incoming(root, request.target_file, {".glb"})
        if flow.validate_glb(target).get("animations"):
            raise ValueError("Use a static GLB to avoid replacing existing clips")
        source["target_sha256"] = digest(target)
    cfg = catalog.tools(root)
    profile = cfg.get("motion_v2", {}).get(request.v2_profile) if request.v2_profile else None
    if request.v2_profile and not profile:
        raise ValueError("Unknown motion_v2 profile. Read motion-capture-guide")
    bvh = flow.incoming(root, request.v2_bvh, {".bvh"}) if request.v2_bvh else None
    return _Inputs(video, target, bvh, cfg, profile, source)


def _select_models(root, cfg, groups, download):
    keys = sorted(groups.keys() & MODELS.keys())
    if not cfg.get("motion_python"):
        for package in ["cv2"] + (["mediapipe"] if keys else []):
            if importlib.util.find_spec(package) is None:
                raise ValueError(f"Missing {package}. Read motion-capture-guide for optional setup")
    return {k: provision(root, k, download) for k in keys}


def execute(cmd, log, timeout):
    with log.open("wb") as stream:
        result = hidden_run(cmd, stdin=subprocess.DEVNULL, stdout=stream,
                                stderr=subprocess.STDOUT, timeout=timeout)
    if result.returncode:
        raise ValueError(f"See {log}: " + log.read_bytes()[-800:].decode(errors="replace"))


def _decode_motion(inputs, groups, models, folder):
    params = folder / "decode.json"
    raw = folder / "samples.json"
    atomic(params, dict(video=str(inputs.video), models=models, names=[name for k in models for name in groups[k]],
                        limit=301 if "v2" in groups else MAX_FRAMES))
    python = inputs.cfg.get("motion_python") or sys.executable
    execute([python, "-I", Path(__file__).with_name("video.py"), params, raw], folder / "video.log", 1800)
    data = read(raw)
    inputs.source["versions"] = data.pop("versions")
    return data


def _attach_v2(inputs, names, data, folder):
    if inputs.profile:
        bvh, inputs.source["v2"] = v2.infer(inputs.profile, inputs.video, folder)
    else:
        bvh = inputs.bvh
        inputs.source["v2"] = {"mode": "user-supplied prediction, alignment unverified"}
    inputs.source["v2"]["bvh_sha256"] = digest(bvh)
    data["channels"].update(v2.rotations(bvh, names, len(data["timestamps_ms"])))


def _export_capture(root, inputs, folder, motion, layers, result):
    plan = folder / "layers.json"
    out = folder / "capture.glb"
    atomic(plan, {"fps": motion.fps, "count": result["frames"], "layers": layers})
    if digest(inputs.target) != inputs.source["target_sha256"]:
        raise ValueError("Target changed during capture")
    execute(blender_command(inputs.cfg["blender"], catalog.BASE / "engines/blender/capture.py",
                            inputs.target, plan, out), folder / "blender.log", 900)
    candidate = BinaryGLB(out)
    result["appearance"] = verify_appearance(inputs.target, candidate)
    result["channels"] = check_capture(candidate, layers, motion.fps, result["frames"])
    result.update(asset=str(out), blend=str(out.with_suffix(".blend")), sha256=digest(out),
                  source_file=out.relative_to(root / "imports").as_posix(), layers=str(plan))


def capture(root, request: Request):
    inputs = _resolve_inputs(root, request)
    groups = request.components
    models = _select_models(root, inputs.cfg, groups, request.download_missing)
    inputs.source["models"] = {k: metadata(k) for k in models}
    folder = Path(tempfile.mkdtemp(prefix="capture-", dir=root / "imports"))
    data = _decode_motion(inputs, groups, models, folder)
    if "v2" in groups:
        _attach_v2(inputs, groups["v2"], data, folder)
    motion = Motion.model_validate(data)
    if digest(inputs.video) != inputs.source["video_sha256"]:
        raise ValueError("Video changed during capture")
    layers, stats = compose(motion, request)
    if not any(row["accepted"] for row in stats.values()):
        raise ValueError("No usable detections. Check channels, visibility and confidence")
    atomic(folder / "motion.json", motion.model_dump())
    atomic(folder / "provenance.json", inputs.source)
    result = dict(status="review", directory=str(folder), frames=len(motion.timestamps_ms),
                  fps=motion.fps, stats=stats, components=sorted(groups),
                  motion=str(folder / "motion.json"), provenance=str(folder / "provenance.json"))
    if request.target_file:
        _export_capture(root, inputs, folder, motion, layers, result)
    atomic(folder / "report.json", result)
    return result
