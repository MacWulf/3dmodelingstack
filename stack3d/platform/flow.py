"""Persistent, review-gated projects. All mutation happens under a per-project OS lock."""

import math
import os
import shutil
import time
import uuid
from pathlib import Path

from filelock import FileLock, Timeout

from baseline.runtime.export_quality import glb_document
from baseline.runtime.recipes import BUDGETS
from baseline.runtime.recipes import quality as resolve_quality

from ..orchestrator import atomic
from . import dispatch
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
    "isolate": "Inspect the same-camera crop against the original. Check identity, clean background and full seam cover.",
    "part": "Inspect all views and compare to crop. Check attachment, handedness and missing thin features.",
    "assemble": "Check projected landmarks, depth, cut caps, overlaps, occlusion and seams before rigging.",
    "cloth": "Inspect the simulated scene for pin drift, hem motion, intersections and settling.",
    "finish": "Compare material regions, silhouette, bend topology and any authored facial shape keys.",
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
    "isolate": ["isolation"],
    "assemble": ["fit"],
    "finish": ["finish"],
    "cloth": ["cloth"],
    "animate": ["bone_map"],
    "split": ["plane"],
    "contacts": ["contacts"],
    "joint": ["joint"],
    "physics": ["scene"],
    "detail": ["dense", "ray_distance"],
}
TEMPLATES = {
    "split": "split",
    "isolation": "isolation",
    "fit": "fit",
    "finish": "finish",
    "cloth": "cloth",
    "humanoid": "humanoid",
    "bone_map": "bone-map",
    "plane": "plane",
    "joint": "joint",
    "contacts": "contact",
    "physics": "secondary-motion",
}
ROUTES = {"image": 0, "mesh": 1, "rigged": 2, "animated": 3}
TARGETS = {"mesh": 1, "rigged": 2, "animated": 3}
EXTRAS = {"cloth", "finish", "detail", "split", "contacts", "joint", "physics"}
AUTO_INPUT = {("animate", "retarget"): "bone_map", ("split", "coherent"): "plane"}


def plan(
    root,
    source="image",
    target="animated",
    extras=None,
    overrides=None,
    parts=None,
    quality="auto",
):
    parts = parts or []
    if (
        not isinstance(parts, list)
        or len(parts) != len(set(parts))
        or set(parts) - (BUDGETS.keys() - {"body"})
    ):
        raise ValueError("Use unique supported part names")
    extras = set(extras or [])
    if (
        parts
        and source not in ("image", "mesh")
        or "finish" in extras
        and source not in ("image", "mesh")
    ):
        raise ValueError("Assemble and finish before rigging")
    if "cloth" in extras and (
        source == "image"
        and not set(parts) & {"garment", "loincloth"}
        or "split" in extras
    ):
        raise ValueError("Cloth needs a separate garment and an intact animated host")
    if ("split" in extras and (parts or "finish" in extras)) or (
        parts and "detail" in extras
    ):
        raise ValueError(
            "Coherent split and dense detail need a single compatible mesh. Bake individual parts before assembly."
        )
    if (
        source not in ROUTES
        or target not in TARGETS
        or ROUTES[source] > TARGETS[target]
        or extras - EXTRAS
    ):
        raise ValueError("Invalid source, target or optional stages")
    if (
        extras - {"detail", "finish"}
        and target != "animated"
        or "detail" in extras
        and ROUTES[source] > 1
    ):
        raise ValueError(
            "Motion checks require animated output. Normal baking requires an unrigged mesh."
        )
    selected = {**BUILTIN, **defaults(root)["active"], **(overrides or {})}
    cat = catalog(root)
    cfg = tools(root)
    gpus = gpu()
    preset = resolve_quality(quality, gpus)
    if selected["generate"] == "import-part":
        raise ValueError("Use source=mesh for an existing body")
    fallback = []
    if (
        ROUTES[source] < 2 <= TARGETS[target]
        and selected["rig"] == "unirig"
        and "rig" not in (overrides or {})
        and "rig" not in defaults(root)["active"]
    ):
        fallback = missing(cat["unirig"], cfg, gpus)
        if parts or "finish" in extras:
            fallback.append("Retain named meshes and shape keys")
        if fallback and not missing(cat["blender-humanoid"], cfg, gpus):
            selected["rig"] = "blender-humanoid"
    stages = []
    if source == "image":
        if selected["generate"] == "pixelartistry":
            stages.append("prepare")
        stages.append("generate")
    for part in parts:
        name = selected.get(
            "part:" + part, selected["generate"] if source == "image" else "import-part"
        )
        if source == "mesh" and name != "import-part":
            raise ValueError("Mesh projects accept imported parts")
        if name != "import-part":
            stages.append("isolate:" + part)
        stages.append("part:" + part)
    if parts:
        stages.append("assemble")
    stages.extend(x for x in ("detail", "finish") if x in extras)
    if ROUTES[source] < 2 <= TARGETS[target]:
        if selected["rig"] == "unirig":
            stages.append("skeleton")
        stages.append("rig")
    if target == "animated" and source != "animated":
        stages.append("animate")
    stages.extend(
        x for x in ["split", "joint", "contacts", "cloth", "physics"] if x in extras
    )
    stages.append("verify")
    if set(overrides or {}) - set(stages) or set(overrides or {}) - BUILTIN.keys() - {
        "part:" + p for p in parts
    }:
        raise ValueError("Select adapters only for scheduled capabilities")
    steps = []
    for token in stages:
        stage, _, part = token.partition(":")
        capability = {"prepare": "generate", "skeleton": "rig"}.get(stage, stage)
        if part:
            capability = "generate"
        name = (
            "pixelartistry"
            if stage == "isolate"
            else selected.get(
                token,
                "import-part" if source == "mesh" and part else selected[capability],
            )
        )
        if name not in cat or cat[name]["stage"] != capability:
            raise ValueError("No compatible component for " + capability)
        spec = cat[name]
        issues = missing(spec, cfg, gpus)
        if stage == "verify" and "split" in extras and not shutil.which(cfg["godot"]):
            issues.append("Godot for animation comparison")
        options = {}
        required = REQUIRED.get(stage, []) if spec.get("builtin") else []
        if part:
            options.update(part=part, triangles=BUDGETS[part])
        if name == "pixelartistry":
            options["quality"] = preset
        if name == "import-part":
            required = ["file"]
        if stage == "rig" and fallback and name == "blender-humanoid":
            options["fallback_reasons"] = fallback
        if (
            stage == "animate"
            and selected["rig"] == "blender-humanoid"
            and "rig" in stages
            and name == "retarget"
        ):
            required = []
        automatic_key = AUTO_INPUT.get((stage, name))
        if automatic_key and automatic_key in required:
            options["automatic_inputs"] = [automatic_key]
        steps.append(
            {
                "stage": stage,
                "component": name,
                "version": spec["version"],
                "fingerprint": fingerprint(spec),
                "required": required,
                **options,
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
    parts=None,
    quality="auto",
):
    if not brief.strip() or not 1 <= max_attempts <= 15:
        raise ValueError("Specify a brief and 1–15 attempts per step")
    steps = plan(root, source, target, extras, overrides, parts, quality)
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


def anatomy_input(s, step):
    """Use only hash-checked advice generated for the latest approved asset."""
    key = AUTO_INPUT.get((step["stage"], step["component"]))
    if not key or key not in step["required"]:
        return None, None
    if any(a.get("index") == s["index"] and key in a.get("automatic_inputs_used", [])
           and a.get("decision") in {"failed", "revise"} for a in s["history"]):
        return key, {"status": "review", "reason": "A prior automatic attempt failed or was rejected; supply a reviewed input."}
    asset = current_asset(s)
    for a in reversed(s["history"]):
        if a["decision"] != "approve" or a["files"].get("asset") != asset:
            continue
        path = a["files"].get("anatomy")
        if not path:
            break
        check_files(a)
        report = read(Path(path))
        row = report.get(key, {}) if report.get("schema_version") == 1 else {}
        if not isinstance(row, dict):
            row = {}
        value = row.get("value")
        confidence = row.get("confidence")
        if (row.get("status") == "candidate" and type(confidence) in (float, int)
                and 0.8 <= confidence <= 1 and isinstance(value, dict)):
            if key == "bone_map":
                mapping = value.get("map")
                valid = (isinstance(mapping, dict) and len(mapping) >= 15
                         and all(isinstance(v, str) and v for v in mapping.values())
                         and len(set(mapping.values())) == len(mapping)
                         and "pelvis" in mapping.values())
            else:
                def vector(v):
                    return isinstance(v, list) and len(v) == 3 and all(
                        type(x) in (int, float) and math.isfinite(x) for x in v
                    )
                normal = value.get("normal")
                tol = value.get("tolerance")
                valid = (vector(value.get("point")) and vector(normal) and any(normal)
                         and type(tol) in (int, float) and math.isfinite(tol) and 0 < tol <= 0.002)
            if valid:
                return key, row
        return key, {"status": "review", "reason": row.get("reason") or "No validated automatic candidate."}
    return key, {"status": "review", "reason": "No anatomical analysis for the approved source; supply a reviewed input."}


def automatic_review_block(attempt):
    if (attempt.get("stage") != "animate"
            or "bone_map" not in attempt.get("automatic_inputs_used", [])):
        return None
    path = attempt["files"].get("deformation")
    if not path:
        return "Automatic retargeting has no pose measurements."
    report = read(Path(path))
    meshes = list(report.get("meshes", {}).values())
    if not meshes or not any(m.get("peak_motion_by_height", 0) >= 0.01 for m in meshes):
        return "Automatic retargeting did not produce enough measured motion."
    if report.get("warnings") or any(
            m.get("unweighted") or m.get("edges_above_2x") for m in meshes):
        return "Automatic retargeting visibly risks deformation. Revise with a reviewed bone_map or stop."
    return None


def prompts(part):
    details = {
        "glasses": (
            "Keep both rims, bridge, hinges and two temples. Remove face, eyes and hair.",
            "the complete bridge and temple ends",
        ),
        "hand": (
            "Keep the exact hand and finger pose. Exclude the torso and other hand.",
            "wrist, cuff and a short overlapping forearm section",
        ),
        "arm": (
            "Keep forearm, hand and bracer together.",
            "full bracer over the forearm cut",
        ),
        "leg": ("Keep the lower leg and foot together.", "wrap covering the shin cut"),
        "foot": ("Keep the exact foot, footwear and ankle.", "ankle and boot rim"),
        "head": (
            "Preserve the complete head, face, ears and hair without shoulders.",
            "neck with collar overlap and any beard",
        ),
    }
    text, join = details.get(
        part,
        (
            "Keep only the full " + part + " and its attachment points.",
            "complete edges that overlap the host",
        ),
    )
    return {"prompt": text, "join": join}


def status(root, job):
    s = reconcile(root, job)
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
    if s["status"] == "review" and last and last.get("automatic_inputs_used"):
        check_files(last)
        block = automatic_review_block(last)
        if block:
            result["approval_blocked"] = block
            result["next_action"] = "Review the evidence, then revise with a manual input or stop"
    if current:
        if s["status"] in {"ready", "revise", "failed"}:
            key, proposal = anatomy_input(s, current)
            if key:
                result["input_suggestions"] = {key: proposal}
        result["templates"] = {
            k: read(BASE / "examples" / (TEMPLATES[k] + ".template.json"))
            for k in current["required"]
            if k in TEMPLATES
        }
        if current["stage"] == "prepare" and any(
            step["stage"] == "part" for step in s["plan"]
        ):
            result["templates"]["split"].pop("head", None)
        if current["stage"] == "isolate":
            result["templates"]["isolation"].update(prompts(current["part"]))
        if current["component"] == "blender-humanoid":
            result["templates"]["humanoid"] = read(
                BASE / "examples/humanoid.template.json"
            )
        if current["stage"] == "assemble":
            result["part_files"] = {
                a["part"]: a["files"]["piece"]
                for a in s["history"]
                if a["stage"] == "part" and a["decision"] == "approve"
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


def reopen_part(root, job, attempt, part, findings, recrop=False):
    """From assembly review revisit only one approved branch, retaining all other parts."""
    with lock(folder(root, job)):
        s = load(root, job)
        if (
            s["status"] not in ("review", "failed", "revise")
            or len(s["history"]) != attempt
            or not findings.strip()
            or s["plan"][s["index"]]["stage"] not in ("assemble", "part")
        ):
            raise ValueError("Revisit at a current part or assembly review")
        current = s["plan"][s["index"]]
        if current["stage"] == "part" and current["part"] != part:
            raise ValueError("Reopen the current part or wait for assembly")
        start = next(
            (
                i
                for i, step in enumerate(s["plan"])
                if step.get("part") == part
                and step["stage"] == ("isolate" if recrop else "part")
            ),
            None,
        )
        if start is None or start >= s["index"]:
            raise ValueError("No previous matching part stage")
        end = s["index"]
        for i in range(start, end + 1):
            if (i == end or s["plan"][i].get("part") == part) and sum(
                a["index"] == i for a in s["history"]
            ) >= s["max_attempts"]:
                raise ValueError("Attempt limit for dependent stage")
        if s["status"] == "review":
            s["history"][-1].update(decision="revise", findings=findings)
        if current["stage"] == "assemble":
            s["resume_assembly"] = end
        for a in s["history"]:
            if (
                a.get("part") == part
                and a["index"] >= start
                and a["decision"] in ("approve", "revise")
            ):
                a["decision"] = "superseded"
        s.update(index=start, status="ready")
        atomic(folder(root, job) / "project.json", s)
    return status(root, job)


def review(
    root, job, attempt, decision, findings, *, scores=None, explore=False, defects=None
):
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
        if scores is not None:
            if a["stage"] not in (
                "generate",
                "repair",
                "part",
                "assemble",
                "finish",
                "detail",
            ):
                raise ValueError("Score a visual mesh candidate")
            if set(scores) != {"identity", "silhouette", "surface", "fit"} or not all(
                type(v) is int and 0 <= v <= 100 for v in scores.values()
            ):
                raise ValueError(
                    "Score identity, silhouette, surface and fit from 0 to 100"
                )
            if not all(
                view in a["files"] for view in ("front", "back", "side", "threequarter")
            ):
                raise ValueError("Enable previews for scored visual review")
            check_files(a)
            a.update(scores=scores, defects=defects or [], findings=findings)
            # Do not compare against another crop or another assembly's parts.
            eligible = [
                x
                for x in s["history"]
                if x["index"] == a["index"]
                and x["decision"] in ("pending", "revise")
                and x.get("inputs_from") == a.get("inputs_from")
                and x.get("scores")
                and not x["defects"]
                and min(x["scores"].values()) >= 80
            ]
            decision = "revise"
            if eligible and (not explore or exhausted(s)):
                winner = max(
                    eligible,
                    key=lambda x: (
                        min(x["scores"].values()),
                        sum(x["scores"].values()),
                    ),
                )
                check_files(winner)
                decision = "approve"
                if winner is not a:
                    a.update(decision="regression", restored=winner["attempt"])
                    a = winner
                    findings = winner["findings"]
        if decision == "approve":
            check_files(a)
            block = automatic_review_block(a)
            if block:
                raise ValueError(block)
            if a["stage"] == "part" and "resume_assembly" in s:
                s["index"] = s.pop("resume_assembly")
            else:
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
    inputs = dict(inputs or {})
    reconcile(root, job)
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
        if (
            "motion" in inputs
            and step["stage"] == "animate"
            and step["component"] == "retarget"
            and not inputs.get("bone_map")
        ):
            raise ValueError("Supply the custom clip bone_map")
        automatic = []
        if repair is None:
            auto_key, proposal = anatomy_input(s, step)
            if auto_key and auto_key not in inputs and proposal["status"] == "candidate":
                inputs[auto_key] = proposal["value"]
                automatic.append(auto_key)
        if set(step["required"]) - inputs.keys():
            extra = " " + proposal["reason"] if repair is None and proposal else ""
            raise ValueError("Supply inputs: " + str(step["required"]) + "." + extra)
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
        if (
            step["stage"] in ("generate", "part")
            and step["component"] == "pixelartistry"
        ):
            variation = inputs.get("variation", 0)
            if type(variation) is not int or not 0 <= variation <= 9999:
                raise ValueError("Use variation 0 to 9999")
            step = {**step, "variation": variation}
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
            "inputs_from": [
                p["attempt"]
                for p in s["history"]
                if p["decision"] == "approve" and p["index"] < s["index"]
            ],
        }
        if automatic:
            a["automatic_inputs_used"] = automatic
        atomic(path / "inputs.json", {"inputs": inputs, "repair": repair})
        Path(a["log"]).touch()
        if not sync and os.name == "nt":
            a["scheduler_id"] = uuid.uuid4().hex
        s["history"].append(a)
        s["status"] = "running"
        atomic(work / "project.json", s)
        if not sync:
            try:
                pid = dispatch.launch(root, s["id"], n, a["log"], a.get("scheduler_id"))
                a["dispatched"] = time.time()
                if pid is not None:
                    a["pid"] = pid
                atomic(work / "project.json", s)
            except OSError as exc:
                fail(s, exc)
                atomic(work / "project.json", s)
    if sync:
        from .worker import work_once

        work_once(root, job, n)
    return status(root, job)


def reconcile(root, job, *, manual=False):
    """The OS-held lock is a liveness lease, not an on-disk PID."""
    s = load(root, job)
    work = folder(root, job)
    if s["status"] == "running":
        try:
            # Same lock order as work_once: worker lock, then project lock.
            with FileLock(str(work / "worker.lock"), timeout=0), lock(work):
                s = load(root, job)
                if s["status"] == "running":
                    a = s["history"][-1]
                    if (
                        "worker_entered" in a
                        or time.time() - a.get("dispatched", a["started"]) >= 30
                    ):
                        a["interrupted"] = True
                        fail(
                            s,
                            "Worker interrupted. Inspect retained outputs before explicitly retrying.",
                        )
                        atomic(work / "project.json", s)
        except Timeout:
            if manual:
                raise ValueError("Worker is still active") from None
            return load(root, job)
    cleanup = [
        a
        for a in s["history"]
        if a.get("scheduler_id")
        and not a.get("scheduler_cleaned")
        and not (s["status"] == "running" and a["attempt"] == len(s["history"]))
    ]
    for a in cleanup:
        token = a["scheduler_id"]
        if dispatch.discard(token, stop=a.get("interrupted", False)):
            with lock(work):
                current = load(root, job)
                current["history"][a["attempt"] - 1]["scheduler_cleaned"] = True
                atomic(work / "project.json", current)
                s = current
    if manual and not (s["history"] and s["history"][-1].get("interrupted")):
        raise ValueError(
            "Only abandoned workers can be recovered; allow 30 seconds for launch"
        )
    return s


def recover(root, job):
    reconcile(root, job, manual=True)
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
        "cloth_scene": latest(s, "cloth_scene"),
        "parts": {
            a["part"]: a["files"]["piece"]
            for a in s["history"]
            if a["stage"] == "part" and a["decision"] == "approve"
        },
        "report": latest(s, "verify"),
        "evidence": [a["files"] for a in s["history"] if a["decision"] == "approve"],
        "note": "Godot secondary physics is scene-side only.",
    }
