"""Persistent, review-gated projects. All mutation happens under a per-project OS lock."""

import os
import shutil
import time
import uuid
from pathlib import Path

from filelock import FileLock, Timeout

from stack3d.quality.export_quality import glb_document

from ..storage import atomic
from . import dispatch
from .queue import branches
from ..adapters.pixelartistry.budget_policy import resolve_budget
from .planning import CHECKS, TEMPLATES, plan, prompts
from .evidence import (
    anatomy_input,
    automatic_review_block,
    check_files,
    current_asset,
    latest,
)
from .catalog import (
    BASE,
    VERSION,
    catalog,
    digest,
    fingerprint,
    gpu,
    missing,
    read,
    tools,
    settings,
)


def validate_glb(path):
    doc = glb_document(path)
    if not doc.get("meshes") or any(
        "uri" in entry for key in ("images", "buffers") for entry in doc.get(key, [])
    ):
        raise ValueError("Use a self-contained GLB with mesh data")
    return doc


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
    observations=None,
):
    from .components import classify
    design = classify(observations) if observations is not None else None
    if design and (design["parts"] != (parts or []) or
                   bool(design["recipes"]) != ("ornaments" in (extras or [])) or
                   any(d["route"] == "review" for d in design["decisions"])):
        raise ValueError("Resolve component decisions and use the plan_components arguments")
    if source == "image" and "ornaments" in (extras or []) and not (design and design["recipes"]):
        raise ValueError("Describe procedural image details with plan_components before generation")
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
        "components": design,
        "source": source,
        "target": target,
        "file": str(copy),
        "sha256": digest(copy),
        "plan": steps,
        "index": 0,
        "status": "draft",
        "max_attempts": max_attempts,
        "history": [],
        "settings": fingerprint(settings(root)),
    }
    atomic(work / "project.json", state)
    return status(root, job)


def status(root, job):
    s = reconcile(root, job)
    current = s["plan"][s["index"]] if s["index"] < len(s["plan"]) else None
    last = branches.latest(s,s["index"]) or (s["history"][-1] if s["history"] else None)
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
        components=s.get("components"),
        step=current,
        next_action=action,
        last_attempt=last,
        asset=current_asset(s),
        attempts=len(s["history"]),
        remaining=len(s["plan"]) - len(branches.approved(s)),
        pending_reviews=[a["attempt"] for a in s["history"] if a["decision"]=="pending" and a.get("files")],
    )
    if s["status"] == "review" and last and last.get("automatic_inputs_used"):
        check_files(last)
        block = automatic_review_block(last)
        if block:
            result["approval_blocked"] = block
            result["next_action"] = (
                "Review the evidence, then revise with a manual input or stop"
            )
    if current:
        if s["status"] in {"ready", "revise", "failed"}:
            key, proposal = anatomy_input(s, current)
            if key:
                result["input_suggestions"] = {key: proposal}
        result["templates"] = {
            k: read(BASE / "resources/templates" / (TEMPLATES[k] + ".template.json"))
            for k in current["required"]
            if k in TEMPLATES
        }
        if current["stage"] in ("generate", "part") and current["component"] == "pixelartistry":
            target, maximum = resolve_budget(current.get("part", "body"), current.get("remesh_backend", "cumesh"))
            result["input_suggestions"] = {**result.get("input_suggestions", {}), "triangle_budget": target, "max_triangle_budget": maximum}
        if current["stage"] == "prepare" and any(
            step["stage"] == "part" for step in s["plan"]
        ):
            result["templates"]["split"].pop("head", None)
        if current["stage"] == "isolate":
            result["templates"]["isolation"].update(prompts(current["part"]))
        if current["component"] == "blender-humanoid":
            result["templates"]["humanoid"] = read(
                BASE / "resources/templates/humanoid.template.json"
            )
        if current["stage"] == "ornaments":
            from .ornaments import Recipe
            result["recipe_schema"] = Recipe.model_json_schema()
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
            or not 1 <= attempt <= len(s["history"])
            or branches.latest(s,s["index"]) != s["history"][attempt-1]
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
            s["history"][attempt-1].update(decision="revise", findings=findings)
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
    root, job, attempt, decision, findings, *, scores=None, explore=False, defects=None, views=None
):
    work = folder(root, job)
    with lock(work):
        s = load(root, job)
        if 1 <= attempt <= len(s["history"]) and s["status"] in ("review","ready","revise","failed"):
            candidate = s["history"][attempt - 1]
            if candidate["decision"] == "pending" and candidate.get("queue_token"):
                branches.focus(s,candidate["index"])
        if (
            s["status"] != "review"
            or not 1 <= attempt <= len(s["history"])
            or branches.latest(s,s["index"]) != s["history"][attempt-1]
            or decision not in ("approve", "revise", "stop")
            or not findings.strip()
        ):
            raise ValueError(
                "Review the pending attempt number with findings and approve, revise or stop"
            )
        a = s["history"][attempt-1]
        if views is not None:
            a["view_findings"]=views
        if scores is not None:
            if a["stage"] not in (
                "generate",
                "repair",
                "part",
                "assemble",
                "finish",
                "ornaments",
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
                and x.get("digests",{}).get("reference_set")==a.get("digests",{}).get("reference_set")
                and x.get("repair_source")==a.get("repair_source")
                and not x["defects"]
                and min(x["scores"].values()) >= 80
            ]
            from .multiview import approval_gate
            def eligible_for_approval(candidate):
                try:
                    check_files(candidate)
                    approval_gate(candidate)
                    return not automatic_review_block(candidate)
                except (ValueError, OSError):
                    return False
            # A scored exploration may retain an incomplete candidate but never
            # rank it above a fully inspected passing candidate.
            if not explore or exhausted(s):
                eligible = [x for x in eligible if eligible_for_approval(x)]
                if not eligible and min(scores.values()) >= 80 and not a["defects"]:
                    approval_gate(a)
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
            from .multiview import approval_gate
            approval_gate(a)
            block = automatic_review_block(a)
            if block:
                raise ValueError(block)
            if a["stage"] == "part" and "resume_assembly" in s:
                s["index"] = s.pop("resume_assembly")
                s["status"] = "ready"
            else:
                a["decision"] = "approve"
                branches.advance(s)
        else:
            s["status"] = "stopped" if decision == "stop" or exhausted(s) else "revise"
        a.update(decision=decision, findings=findings)
        atomic(work / "project.json", s)
    return status(root, job)


def fail(s, error):
    a = s["history"][-1]
    a.update(error=str(error)[:1500], decision="failed")
    s["status"] = "stopped" if exhausted(s) else "failed"


def repair_source(s, index, attempt=None):
    """Immutable rejected generation; retry authorization is a separate attempt."""
    stage = s["plan"][index]["stage"]
    return next((a for a in reversed(s["history"])
                 if a["index"] == index and a["stage"] == stage
                 and not a.get("repair_source") and a["decision"] == "revise"
                 and (attempt is None or a["attempt"] == attempt)), None)


class MissingInputs(ValueError):
    """The host can supply these before reserving a worker attempt."""


def start(root, job, inputs=None, repair=None, *, sync=False, claim=None):
    work = folder(root, job)
    inputs = dict(inputs or {})
    reconcile(root, job)
    with lock(work):
        s = load(root, job)
        if claim:
            if len(s["history"]) != claim["before"]:
                raise ValueError("Project changed after reservation")
            branches.select(s,claim["index"])
        if s["status"] not in ("ready", "revise", "failed") or exhausted(s):
            raise ValueError("Check get_status before advancing")
        step = s["plan"][s["index"]]
        if repair is not None:
            original = repair_source(s, s["index"], claim.get("repair_source") if claim else None)
            if step["stage"] not in ("generate","part") or not original:
                raise ValueError("Repair requires a rejected unrigged generation or part")
            if claim and branches.latest(s,s["index"])["attempt"]!=claim["repair_after"]:
                raise ValueError("Stale repair request")
            check_files(original)
            # Keep the actual rejected component's budget, not the plan default.
            # CuMesh may have chosen a larger effective budget during recovery.
            repair_budget = original.get("triangles", step.get("triangles"))
            if original.get("files", {}).get("remesh"):
                report = read(Path(original["files"]["remesh"]))
                from ..adapters.pixelartistry.budget_policy import accepted_cap
                repair_budget = accepted_cap(report, repair_budget)
            step = {
                **step,
                "triangles": repair_budget,
                "repair_source":original["attempt"],
                "stage": "part" if step["stage"]=="part" else "repair",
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
            raise MissingInputs("Supply the custom clip bone_map")
        automatic = []
        if repair is None:
            auto_key, proposal = anatomy_input(s, step)
            if (
                auto_key
                and auto_key not in inputs
                and proposal["status"] == "candidate"
            ):
                inputs[auto_key] = proposal["value"]
                automatic.append(auto_key)
        if set(step["required"]) - inputs.keys():
            extra = " " + proposal["reason"] if repair is None and proposal else ""
            raise MissingInputs("Supply inputs: " + str(sorted(set(step["required"]) - inputs.keys())) + "." + extra)
        if s["stack"] != VERSION or s["settings"] != fingerprint(settings(root)):
            raise ValueError(
                "Runtime changed. Restore the pinned version/settings or start a new project"
            )
        if step["stage"] == "ornaments":
            from .ornaments import validate
            inputs["ornaments"] = validate(inputs["ornaments"], s.get("components"))
        if repair is None:
            spec = catalog(root).get(step["component"])
            if not spec or fingerprint(spec) != step["fingerprint"]:
                raise ValueError("Restore the pinned adapter or create a new project")
            issues = missing(spec, tools(root), gpu(), root)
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
            target, maximum = resolve_budget(step.get("part", "body"), step.get("remesh_backend", "cumesh"), inputs.get("triangle_budget"), inputs.get("max_triangle_budget"))
            step = {**step, "variation": variation, "triangles": target, "max_triangle_budget": maximum}
        elif "triangle_budget" in inputs or "max_triangle_budget" in inputs:
            raise ValueError("Triangle budgets apply only to PixelArtistry generate and part stages")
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
                and (not step.get("part") or p.get("part") in (None,step["part"]))
            ],
        }
        if claim:
            a["queue_token"] = claim["token"]
            a["require_review"] = claim.get("require_review", True)
        if repair is not None:
            a["repair_options"]=repair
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
        "ornaments": latest(s, "ornaments"),
        "assembly_scene": latest(s, "assembly_scene"),
        "evidence": [a["files"] for a in s["history"] if a["decision"] == "approve"],
        "note": "Godot secondary physics is scene-side only.",
    }
