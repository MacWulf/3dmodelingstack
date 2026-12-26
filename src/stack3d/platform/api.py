"""The typed agent interface, shared by installed and source builds."""

from pathlib import Path

from ..process import hidden_run

from mcp.server.fastmcp import Image
from mcp.types import ToolAnnotations

from .. import capture
from ..blender import blender_command
from . import capabilities, components, flow, planning, routing, three
from .requirements import ProjectRequirements
from .catalog import BASE, VERSION, digest, doctor, read, select, settings


def register(mcp, root):
    from .queue.api import register as register_queue
    register_queue(mcp, root)
    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True,
    ))
    def motion_capture(request: capture.Request) -> dict:
        """Capture a local video with v2, pose, face/head or hand channels. Read motion-capture-guide.
        Map to a static GLB for one synchronized clip. Only selected MediaPipe tasks can download,
        with explicit download_missing. Review licenses and playback before accepting."""
        return capture.capture(root, request)

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False,
        idempotentHint=True, openWorldHint=False,
    ))
    def get_capabilities() -> dict:
        """Start here. New character references use inspect_reference then plan_components. For static props use create_asset."""
        return {
            "version": VERSION,
            "contracts": {"version": 1, "catalog": "describe_capabilities",
                          "project_requirements": "ProjectRequirements",
                          "verification": "get_evidence", "workflow_policy": "agent_selected"},
            "generators": components.GENERATORS,
            "ornament_recipe": "get_guidance(ornaments), get_guidance(part-assembly)",
            "character_planner": "plan_components",
            "part_repair": {"manual": "repair_asset", "queue": "queue_repair", "guidance": "part-assembly"},
            "multiview": {"input": "views", "strategies": ["auto", "review", "synthesis"], "guidance": "part-assembly"},
            "routing": {"tool": "recommend_tools", "goals": routing.GOALS},
            "motion_capture": capture.capabilities(root),
            "motion_design": {"goal": "motion-design", "guidance": "motion-design-guide", "automatic_download": False, "manual_opt_in": True, "ground_contact": {"extra": "ground", "input": "ground"}},
            "low_poly": {"component": "meshaxiom", "goal": "low-poly", "guidance": "low-poly-guide", "automatic_download": False, "manual_opt_in": True},
            "sources": list(planning.ROUTES),
            "targets": list(planning.TARGETS),
            "optional": sorted(planning.EXTRAS),
            "parts": sorted(planning.BUDGETS.keys() - {"body"}),
            "quality": ["auto", "preview", "standard", "high", "production"],
            "remesh": {"default": "cumesh", "selected": settings(root)["remesh_backend"], "alternatives": ["cgal", "wtivo"], "wtivo_cpu_limit": settings(root)["wtivo_cpu_limit"], "body_triangle_budget": planning.BUDGETS["body"], "component_triangle_defaults": planning.BUDGETS, "per_step_inputs": ["triangle_budget", "max_triangle_budget"], "adaptive_backend": "cumesh", "configuration": "operator-owned workspace/settings.json; create a new project to switch"},
            "imports": str(root / "imports"),
            "workflow": "check_environment, inspect_reference and plan_components for new characters or plan_workflow, create_project, confirm draft matches authorized brief, approve_project, queue_create, queue_plan, queue_resume, queue_wait or manual run_next_step and get_status. Inspect pending reviews and playback before review_step. Passing built-in report checks advance automatically. Resolve waiting_inputs via queue_update. Queue includes export. Ask user for final visual acceptance.",
            "templates": list(planning.TEMPLATES),
            "skills": [
                p.parent.name
                for p in Path(__file__).with_name("skills").glob("*/SKILL.md")
            ],
            "limits": "No paid fallback. Physics is a separate trusted Godot scene. Review motion in playback.",
        }

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False,
        idempotentHint=True, openWorldHint=False,
    ))
    def describe_capabilities(stage: str | None = None, component: str | None = None) -> dict:
        """Describe registered components, workflow inputs and project requirement schema. No installation or execution."""
        return capabilities.describe(root, stage, component)

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False,
        idempotentHint=True, openWorldHint=False,
    ))
    def check_environment() -> dict:
        """Check disk, GPU, tools and components. Availability does not imply a successful inference."""
        return doctor(root)

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False,
        idempotentHint=True, openWorldHint=False,
    ))
    def list_components() -> list[dict]:
        """List installed local options by stage with defaults and missing dependencies."""
        return doctor(root)["components"]

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False,
    ))
    def inspect_reference(source_file: str) -> Image:
        """View a workspace reference before planning. Identify visible details and seam covers."""
        path = flow.incoming(root, source_file, {".png", ".jpg", ".jpeg", ".webp"})
        return Image(path=path, format="jpeg" if path.suffix.lower() == ".jpg" else path.suffix[1:].lower())

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False,
    ))
    def measure_geometry(job: str):
        """Return front image and calibrated mesh bounds for the approved host before fitting.
        Use x=center[0]+(u/pixels-.5)*span, z=center[2]+(.5-v/pixels)*span."""
        import json
        import subprocess
        import tempfile
        from .catalog import tools

        state = flow.load(root,job)
        if state["status"] not in ("ready","revise","failed") or state["plan"][state["index"]]["stage"] != "ornaments":
            raise ValueError("Measure at the approved ornaments step")
        source = Path(flow.current_asset(state))
        for attempt in state["history"]:
            if attempt["decision"] == "approve":
                flow.check_files(attempt)
                if attempt["files"].get("asset") == str(source) and {"front","framing"} <= attempt["files"].keys():
                    return [Image(path=Path(attempt["files"]["front"])), Path(attempt["files"]["framing"]).read_text()]
        if source == Path(state["file"]) and digest(source) != state["sha256"]:
            raise ValueError("Source changed")
        flow.validate_glb(source)
        with tempfile.TemporaryDirectory() as tmp:
            hidden_run(blender_command(tools(root)["blender"], BASE / "engines/blender/render-import-cpu.py",
                                           source, tmp, "front"), check=True, stdout=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,timeout=180)
            return [Image(data=(Path(tmp)/"front.png").read_bytes(),format="png"),
                    json.dumps(read(Path(tmp)/"framing.json"))]

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False,
    ))
    def plan_components(source_file: str, observations: list[components.Observation],
                        target: str = "animated", extras: list[str] | None = None,
                        quality: str = "auto", overrides: dict[str, str] | None = None,
                        prefer: dict[str, list[str]] | None = None,
                        requirements: ProjectRequirements | None = None) -> dict:
        """After visual inspection describe each region, visibility, seam cover and regularity.
        Get organic, isolated and parametric routes. Supply returned arguments plus brief to create_project."""
        return components.recommend(root,source_file,target,observations,extras,quality,overrides,prefer,requirements)

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False,
    ))
    def recommend_tools(goal: str, source_file: str | None = None,
                        extras: list[str] | None = None, parts: list[str] | None = None,
                        quality: str = "auto", overrides: dict[str, str] | None = None,
                        prefer: dict[str, list[str]] | None = None,
                        requirements: ProjectRequirements | None = None) -> dict:
        """Route new work. Goals: preview, mesh, rigged, animated, low-poly, motion-design, motion-capture, prop, repair, godot.
        Supply an import for preview or character goals. Prefer maps stages to desired
        manifest traits. For low-poly follow the returned guidance; no project is created or downloaded. For standard plans use returned arguments with the first tool, adding a project brief."""
        return routing.recommend(root, goal, source_file, extras, parts, quality, overrides, prefer, requirements=requirements)

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False,
    ))
    def preview_glb(source_file: str | None = None, job: str | None = None) -> dict:
        """Write private offline Three.js HTML from one GLB import or completed character job."""
        return three.preview(root, source_file, job)

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False,
        idempotentHint=True, openWorldHint=False,
    ))
    def get_guidance(topic: str) -> str:
        """Read one bundled skill by name, template by key, or a bundled guide (character-guide, secondary-physics-guide, low-poly-guide, motion-design-guide, motion-capture-guide) offline."""
        if topic in planning.TEMPLATES:
            path = BASE / "resources/templates" / (planning.TEMPLATES[topic] + ".template.json")
        elif topic in ("baseline", "character-guide", "secondary-physics-guide"):
            path = BASE / (
                "guides/character.md" if topic != "secondary-physics-guide" else "guides/secondary-physics.md"
            )
        elif topic == "motion-capture-guide":
            path = BASE / "guides/motion-capture.md"
        elif topic == "motion-design-guide":
            path = BASE / "guides/motion-design.md"
        elif topic == "low-poly-guide":
            path = BASE / "guides/low-poly.md"
        else:
            path = next(
                (
                    p
                    for p in Path(__file__).with_name("skills").glob("*/SKILL.md")
                    if p.parent.name == topic
                ),
                None,
            )
            if not path:
                raise ValueError("Use get_capabilities to list topics")
        return path.read_text(encoding="utf-8-sig")

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False,
        idempotentHint=True, openWorldHint=False,
    ))
    def plan_workflow(
        source: str = "image",
        target: str = "animated",
        extras: list[str] | None = None,
        overrides: dict[str, str] | None = None,
        parts: list[str] | None = None,
        quality: str = "auto",
        requirements: ProjectRequirements | None = None,
    ) -> list[dict]:
        """Preview a character plan and missing dependencies. Overrides map stage to registered ID."""
        return planning.plan(root, source, target, extras, overrides, parts, quality, requirements)

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=False,
        idempotentHint=False, openWorldHint=False,
    ))
    def create_project(
        brief: str,
        source_file: str,
        source: str = "image",
        target: str = "animated",
        extras: list[str] | None = None,
        overrides: dict[str, str] | None = None,
        max_attempts: int = 4,
        parts: list[str] | None = None,
        quality: str = "auto",
        observations: list[components.Observation] | None = None,
        requirements: ProjectRequirements | None = None,
    ) -> dict:
        """Draft a pinned project from an image or GLB under imports. Use parts for isolated reconstruction before assembly. See get_guidance("part-assembly")."""
        return flow.create(
            root,
            brief,
            source_file,
            source,
            target,
            extras,
            overrides,
            max_attempts,
            parts,
            quality,
            observations,
            requirements,
        )

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True,
        idempotentHint=True, openWorldHint=False,
    ))
    def list_projects() -> list[dict]:
        """Rediscover saved projects after reconnecting; reconcile abandoned workers and clean up their scheduler tasks without replaying generation."""
        return [
            {k: s[k] for k in ("id", "brief", "status", "index")}
            for s in (
                flow.reconcile(root, p.parent.name)
                for p in (root / "projects").glob("*/project.json")
            )
        ]

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True,
        idempotentHint=False, openWorldHint=False,
    ))
    def approve_project(job: str) -> dict:
        """Confirm the draft matches the user-authorized brief. Ask only if scope is unresolved."""
        return flow.approve(root, job)

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True,
        idempotentHint=True, openWorldHint=False,
    ))
    def get_status(job: str) -> dict:
        """Read pending step, template inputs, last evidence, worker log and next action; reconcile abandoned workers and clean up scheduler tasks without replaying generation."""
        return flow.status(root, job)

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True,
        idempotentHint=False, openWorldHint=False,
    ))
    def run_next_step(job: str, inputs: dict | None = None) -> dict:
        """Start one worker. Supply named JSON objects from get_status. Optional edited FBX, ready part and dense GLB are imports filenames. High-confidence bundled anatomy suggestions can supply the default walk bone_map and split plane. Manual input overrides the suggestion; custom clips need a bone_map. Use variation 1-9999 for a fresh PixelArtistry candidate. PixelArtistry generate/part accepts integer triangle_budget and max_triangle_budget (100-500000). Explicit target alone is fixed. With CuMesh, a higher maximum allows bounded measured retries."""
        return flow.start(root, job, inputs)

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True,
        idempotentHint=False, openWorldHint=False,
    ))
    def repair_asset(job: str, options: dict) -> dict:
        """Repair a rejected generated body or part. Body options include method and target_triangles; parts accept scoped patch or validated replacement import (bounds, joins, tolerance, file)."""
        return flow.start(root, job, repair=options)

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False,
        idempotentHint=True, openWorldHint=False,
    ))
    def get_evidence(job: str, key: str, attempt: int = 0):
        """Read a named evidence image, JSON report or asset location. 0 means latest. Key 'reference' returns the source."""
        s = flow.load(root, job)
        if key == "reference":
            path = Path(s["file"])
            expected = s["sha256"]
        else:
            if not 0 <= attempt <= len(s["history"]) or not s["history"]:
                raise ValueError("Unknown attempt")
            a = s["history"][attempt - 1]
            path = Path(a["files"][key])
            expected = a["digests"][key]
        if digest(path) != expected:
            raise ValueError("Evidence changed")
        fmt = path.suffix.lower()[1:]
        if fmt in ("jpg", "jpeg", "webp", "png"):
            return Image(path=path, format="jpeg" if fmt == "jpg" else fmt)
        if fmt == "json":
            return read(path)
        return {"path": str(path), "sha256": expected}

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False,
        idempotentHint=True, openWorldHint=False,
    ))
    def measure_landmarks(
        job: str, attempt: int, pixels: list[list[float]]
    ) -> list[list[float]]:
        """Convert [front_x, front_y, side_x] pixels of matching landmarks to Blender XYZ from this candidate's previews. Use top-left pixel origin."""
        import math

        s = flow.load(root, job)
        if not 1 <= attempt <= len(s["history"]):
            raise ValueError("Invalid attempt")
        a = s["history"][attempt - 1]
        flow.check_files(a)
        frame = read(Path(a["files"]["framing"]))
        n = frame["pixels"]
        if not pixels or any(
            len(row) != 3 or not all(math.isfinite(x) and 0 <= x <= n for x in row)
            for row in pixels
        ):
            raise ValueError("Use triples within preview")
        return [
            [
                c + (p / n - 0.5) * frame["span"]
                for c, p in zip(frame["center"], (x, side, n - y))
            ]
            for x, y, side in pixels
        ]

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False,
        idempotentHint=True, openWorldHint=False,
    ))
    def compare_versions(job: str, attempts: list[int]) -> list[dict]:
        """Compare evidence, timing, hashes and review notes for numbered attempts. Inspect images separately."""
        history = flow.load(root, job)["history"]
        if not attempts or not all(1 <= n <= len(history) for n in attempts):
            raise ValueError("Invalid attempt")
        return [history[n - 1] for n in attempts]

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True,
        idempotentHint=False, openWorldHint=False,
    ))
    def review_step(job: str, attempt: int, decision: str, findings: str, views:dict|None=None) -> dict:
        """After actual inspection choose approve, revise or stop for the pending attempt."""
        return flow.review(root, job, attempt, decision, findings, views=views)

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True,
        idempotentHint=False, openWorldHint=False,
    ))
    def score_candidate(
        job: str,
        attempt: int,
        scores: dict[str, int],
        findings: str,
        defects: list[str] | None = None,
        explore: bool = False,
        views:dict|None=None,
    ) -> dict:
        """After reviewing all four images, rate identity, silhouette, surface, fit (0-100). Defects or any score below 80 require revision unless a better passing candidate exists. Explore to request another variant while retaining this one."""
        return flow.review(
            root,
            job,
            attempt,
            "revise",
            findings,
            scores=scores,
            defects=defects,
            explore=explore,
            views=views,
        )

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True,
        idempotentHint=False, openWorldHint=False,
    ))
    def revisit_part(
        job: str, attempt: int, part: str, findings: str, recrop: bool = False
    ) -> dict:
        """At assembly reopen a part without rebuilding other branches. At part review recrop=True returns to isolation."""
        return flow.reopen_part(root, job, attempt, part, findings, recrop)

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True,
        idempotentHint=True, openWorldHint=False,
    ))
    def recover_project(job: str) -> dict:
        """Reconcile an abandoned worker; allow 30 seconds if it has not started. Never replays generation."""
        return flow.recover(root, job)

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False,
        idempotentHint=True, openWorldHint=False,
    ))
    def export_project(job: str) -> dict:
        """Return verified and approved local deliverables, preserving prior attempts."""
        return flow.export(root, job)

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False,
        idempotentHint=True, openWorldHint=False,
    ))
    def compare_components(
        trial_jobs: list[str], stage: str = "generate"
    ) -> list[dict]:
        """Compare reviewed timings on the same input. Inspect visual differences with get_evidence."""
        if not 2 <= len(set(trial_jobs)) == len(trial_jobs) <= 10:
            raise ValueError("Supply 2 to 10 distinct project IDs")
        results = []
        for job in trial_jobs:
            flow.export(root, job)
            trial = flow.load(root, job)
            attempt = next(
                (
                    a
                    for a in trial["history"]
                    if a["stage"] == stage and a["decision"] == "approve"
                ),
                None,
            )
            if not attempt:
                raise ValueError("No approved trial for " + stage)
            if results and results[0]["input"] != trial["sha256"]:
                raise ValueError("Use the same reference for each trial")
            results.append(
                {
                    "job": job,
                    "input": trial["sha256"],
                    **{
                        k: attempt[k]
                        for k in (
                            "component",
                            "attempt",
                            "compute_seconds",
                            "findings",
                            "files",
                        )
                    },
                }
            )
        return results

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True,
        idempotentHint=False, openWorldHint=False,
    ))
    def set_default_component(component: str, trial_job: str) -> dict:
        """After a user-requested switch, promote the tested component from a completed and reviewed trial. Existing projects are pinned."""
        return select(root, component, flow.load(root, trial_job))

    @mcp.tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True,
        idempotentHint=False, openWorldHint=False,
    ))
    def rollback_component() -> dict:
        """Restore the previous default selection for future projects."""
        return select(root)
