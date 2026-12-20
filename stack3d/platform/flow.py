"""Persistent, review-gated projects. All mutation happens under a per-project OS lock."""

import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

from filelock import FileLock, Timeout

from baseline.runtime.export_quality import glb_document

from ..orchestrator import atomic
from .catalog import (
    BASE,
    BUILTIN,
    VERSION,
    catalog,
    defaults,
    digest,
    fingerprint,
    gpu,
    missing,
    read,
    tools,
)


def validate_glb(path):
    doc = glb_document(path)
    if not doc.get("meshes") or any(
        "uri" in entry for key in ("images", "buffers") for entry in doc.get(key, [])
    ):
        raise ValueError("Use a self-contained GLB with mesh data")
    return doc


CHECKS = {
    "prepare": "Inspect body and head crops, identity, silhouette and background.",
    "generate": "Compare geometry, silhouette, missing parts, floating faces and textures against the reference.",
    "detail": "Compare relief under matched directional lighting. Check UV seams and mirrored areas.",
    "skeleton": "Inspect joint centres, axes, hierarchy and bind pose. Supply edited FBX at rig if necessary.",
    "rig": "Inspect joint placement, weights, elbows, knees and shoulders in representative poses.",
    "animate": "Inspect playback, joint mapping, scale, timing, contacts and deformation.",
    "split": "Check the seam report, weights, shading and silhouette during motion.",
    "contacts": "Report only. Compare sliding, hovering and penetration against intended contact windows.",
    "joint": "Report only. Inspect bend deformation and intersections.",
    "physics": "Report only. Compare synchronized on/off playback, clipping and settling. Effects stay in Godot.",
    "verify": "Read export metrics and inspect final appearance. Confirm required motion in engine.",
    "repair": "Compare against prior geometry and materials. Reject losses to silhouette or texture.",
}
REQUIRED = {
    "prepare": ["split"],
    "animate": ["bone_map"],
    "split": ["plane"],
    "contacts": ["contacts"],
    "joint": ["joint"],
    "physics": ["scene"],
    "detail": ["dense", "ray_distance"],
}
TEMPLATES = {
    "split": "split",
    "bone_map": "bone-map",
    "plane": "plane",
    "joint": "joint",
    "contacts": "contact",
    "physics": "secondary-motion",
}
ROUTES = {"image": 0, "mesh": 1, "rigged": 2, "animated": 3}
TARGETS = {"mesh": 1, "rigged": 2, "animated": 3}
EXTRAS = {"detail", "split", "contacts", "joint", "physics"}


def plan(root, source="image", target="animated", extras=None, overrides=None):
    extras = set(extras or [])
    if (
        source not in ROUTES
        or target not in TARGETS
        or ROUTES[source] > TARGETS[target]
        or extras - EXTRAS
    ):
        raise ValueError("Invalid source, target or optional stages")
    if (
        extras - {"detail"}
        and target != "animated"
        or "detail" in extras
        and ROUTES[source] > 1
    ):
        raise ValueError(
            "Motion checks require animated output. Normal baking requires an unrigged mesh."
        )
    selected = {**BUILTIN, **defaults(root)["active"], **(overrides or {})}
    cat = catalog(root)
    stages = []
    if source == "image":
        if selected["generate"] == "pixelartistry":
            stages.append("prepare")
        stages.append("generate")
    if "detail" in extras:
        stages.append("detail")
    if ROUTES[source] < 2 <= TARGETS[target]:
        if selected["rig"] == "unirig":
            stages.append("skeleton")
        stages.append("rig")
    if target == "animated" and source != "animated":
        stages.append("animate")
    stages.extend(x for x in ["split", "joint", "contacts", "physics"] if x in extras)
    stages.append("verify")
    if set(overrides or {}) - set(stages) or set(overrides or {}) - BUILTIN.keys():
        raise ValueError("Select adapters only for scheduled capabilities")
    cfg = tools(root)
    gpus = gpu()
    steps = []
    for stage in stages:
        capability = {"prepare": "generate", "skeleton": "rig"}.get(stage, stage)
        name = selected[capability]
        if name not in cat or cat[name]["stage"] != capability:
            raise ValueError("No compatible component for " + capability)
        spec = cat[name]
        issues = missing(spec, cfg, gpus)
        if stage == "verify" and "split" in extras and not shutil.which(cfg["godot"]):
            issues.append("Godot for animation comparison")
        if stage == "skeleton" and any(x in str(root) for x in " ,*?[]"):
            issues.append(
                "UniRig requires a short workspace path without spaces, commas or glob characters"
            )
        steps.append(
            {
                "stage": stage,
                "component": name,
                "version": spec["version"],
                "fingerprint": fingerprint(spec),
                "required": REQUIRED.get(stage, []) if spec.get("builtin") else [],
                "checks": CHECKS[stage],
                "missing": issues,
            }
        )
    return steps


def incoming(root, name, extensions):
    base = root / "imports"
    p = (base / name).resolve(strict=True)
    if (
        not p.is_relative_to(base)
        or not p.is_file()
        or p.suffix.lower() not in extensions
    ):
        raise ValueError("Expected " + str(extensions) + " inside workspace/imports")
    return p


def folder(root, job):
    return root / "projects" / str(uuid.UUID(job))


def load(root, job):
    return read(folder(root, job) / "project.json")


def create(
    root,
    brief,
    source_file,
    source="image",
    target="animated",
    extras=None,
    overrides=None,
    max_attempts=4,
):
    if not brief.strip() or not 1 <= max_attempts <= 15:
        raise ValueError("Specify a brief and 1–15 attempts per step")
    steps = plan(root, source, target, extras, overrides)
    original = incoming(
        root,
        source_file,
        {".png", ".jpg", ".jpeg", ".webp"} if source == "image" else {".glb"},
    )
    if source != "image":
        validate_glb(original)
    job = str(uuid.uuid4())
    work = folder(root, job)
    work.mkdir(parents=True)
    copy = work / ("source" + original.suffix.lower())
    shutil.copyfile(original, copy)
    state = {
        "id": job,
        "stack": VERSION,
        "brief": brief,
        "source": source,
        "target": target,
        "file": str(copy),
        "sha256": digest(copy),
        "plan": steps,
        "index": 0,
        "status": "draft",
        "max_attempts": max_attempts,
        "history": [],
        "settings": fingerprint(tools(root)),
    }
    atomic(work / "project.json", state)
    return status(root, job)


def latest(s, key):
    return next(
        (
            a["files"][key]
            for a in reversed(s["history"])
            if a["decision"] == "approve" and key in a["files"]
        ),
        None,
    )


def current_asset(s):
    return latest(s, "asset") or (s["file"] if s["source"] != "image" else None)


def status(root, job):
    s = load(root, job)
    current = s["plan"][s["index"]] if s["index"] < len(s["plan"]) else None
    last = s["history"][-1] if s["history"] else None
    action = {
        "draft": "approve_project",
        "ready": "run_next_step",
        "running": "get_status",
        "review": "get_evidence then review_step",
        "revise": "run_next_step with corrected inputs",
        "failed": "inspect log then run_next_step with corrected inputs",
        "complete": "export_project",
        "stopped": "stopped by reviewer or attempt limit",
    }[s["status"]]
    result = {
        k: s[k]
        for k in (
            "id",
            "brief",
            "source",
            "target",
            "status",
            "index",
            "max_attempts",
            "file",
            "stack",
        )
    }
    result.update(
        step=current,
        next_action=action,
        last_attempt=last,
        asset=current_asset(s),
        attempts=len(s["history"]),
        remaining=len(s["plan"]) - s["index"],
    )
    if current:
        result["templates"] = {
            k: read(BASE / "examples" / (TEMPLATES[k] + ".template.json"))
            for k in current["required"]
            if k in TEMPLATES
        }
        if current["stage"] == "physics":
            result["scenes"] = list(tools(root)["physics_projects"])
    return result


def lock(work):
    return FileLock(str(work / "project.lock"), timeout=4)


def approve(root, job):
    work = folder(root, job)
    with lock(work):
        s = load(root, job)
        if s["status"] != "draft":
            raise ValueError("Only a draft can be approved")
        s["status"] = "ready"
        atomic(work / "project.json", s)
    return status(root, job)


def exhausted(s):
    return sum(a["index"] == s["index"] for a in s["history"]) >= s["max_attempts"]


def review(root, job, attempt, decision, findings):
    work = folder(root, job)
    with lock(work):
        s = load(root, job)
        if (
            s["status"] != "review"
            or len(s["history"]) != attempt
            or decision not in ("approve", "revise", "stop")
            or not findings.strip()
        ):
            raise ValueError(
                "Review the pending attempt number with findings and approve, revise or stop"
            )
        a = s["history"][-1]
        if decision == "approve":
            check_files(a)
            s["index"] += 1
            s["status"] = "complete" if s["index"] == len(s["plan"]) else "ready"
        else:
            s["status"] = "stopped" if decision == "stop" or exhausted(s) else "revise"
        a.update(decision=decision, findings=findings)
        atomic(work / "project.json", s)
    return status(root, job)


def check_files(attempt):
    for key, path in attempt["files"].items():
        if digest(Path(path)) != attempt["digests"][key]:
            raise ValueError("Changed evidence: " + key)


def fail(s, error):
    a = s["history"][-1]
    a.update(error=str(error)[:1500], decision="failed")
    s["status"] = "stopped" if exhausted(s) else "failed"


def start(root, job, inputs=None, repair=None, *, sync=False):
    work = folder(root, job)
    inputs = inputs or {}
    with lock(work):
        s = load(root, job)
        if s["status"] not in ("ready", "revise", "failed"):
            raise ValueError("Check get_status before advancing")
        step = s["plan"][s["index"]]
        if repair is not None:
            if step["stage"] != "generate" or not any(
                a["decision"] == "revise" and a["index"] == s["index"]
                for a in s["history"]
            ):
                raise ValueError("Repair requires a rejected unrigged generation")
            step = {
                **step,
                "stage": "repair",
                "component": "blender-repair",
                "required": [],
                "checks": CHECKS["repair"],
            }
        if set(step["required"]) - inputs.keys():
            raise ValueError("Supply inputs: " + str(step["required"]))
        if s["stack"] != VERSION or s["settings"] != fingerprint(tools(root)):
            raise ValueError(
                "Runtime changed. Restore the pinned version/settings or start a new project"
            )
        if step["stage"] != "repair":
            spec = catalog(root).get(step["component"])
            if not spec or fingerprint(spec) != step["fingerprint"]:
                raise ValueError("Restore the pinned adapter or create a new project")
            issues = missing(spec, tools(root), gpu())
            if issues:
                raise ValueError(
                    "Resolve missing requirements before running: " + str(issues)
                )
        n = len(s["history"]) + 1
        path = work / f"v{n:03}"
        path.mkdir(exist_ok=True)
        a = {
            **step,
            "attempt": n,
            "index": s["index"],
            "decision": "pending",
            "files": {},
            "started": time.time(),
            "log": str(path / "worker.log"),
        }
        atomic(path / "inputs.json", {"inputs": inputs, "repair": repair})
        s["history"].append(a)
        s["status"] = "running"
        atomic(work / "project.json", s)
        if not sync:
            try:
                with open(a["log"], "wb") as stream:
                    proc = subprocess.Popen(
                        [
                            sys.executable,
                            "-I",
                            "-m",
                            "stack3d.platform.worker",
                            str(root),
                            s["id"],
                            str(n),
                        ],
                        stdin=subprocess.DEVNULL,
                        stdout=stream,
                        stderr=subprocess.STDOUT,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                        start_new_session=os.name != "nt",
                    )
                a["pid"] = proc.pid
                atomic(work / "project.json", s)
            except OSError as exc:
                fail(s, exc)
                atomic(work / "project.json", s)
    if sync:
        from .worker import work_once

        work_once(root, job, n)
    return status(root, job)


def recover(root, job):
    work = folder(root, job)
    try:
        with FileLock(str(work / "worker.lock"), timeout=0), lock(work):
            s = load(root, job)
            if (
                s["status"] != "running"
                or time.time() - s["history"][-1]["started"] < 30
            ):
                raise ValueError(
                    "Only abandoned workers after the 30 second launch grace can be recovered"
                )
            fail(
                s,
                "Worker interrupted. Inspect retained outputs before explicitly retrying.",
            )
            atomic(work / "project.json", s)
    except Timeout:
        raise ValueError("Worker is still active") from None
    return status(root, job)


def export(root, job):
    s = load(root, job)
    if s["status"] != "complete":
        raise ValueError("Finish export verification and review first")
    if digest(Path(s["file"])) != s["sha256"]:
        raise ValueError("Source changed")
    for a in s["history"]:
        if a["decision"] == "approve":
            check_files(a)
    return {
        "asset": current_asset(s),
        "head": latest(s, "head"),
        "report": latest(s, "verify"),
        "evidence": [a["files"] for a in s["history"] if a["decision"] == "approve"],
        "note": "Godot secondary physics is scene-side only.",
    }
