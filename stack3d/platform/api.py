"""The typed agent interface, shared by installed and source builds."""

from pathlib import Path

from mcp.server.fastmcp import Image

from . import flow
from .catalog import BASE, VERSION, digest, doctor, read, select


def register(mcp, root):
    @mcp.tool()
    def get_capabilities() -> dict:
        """Start here. Local character workflows use create_project. For static props use create_asset."""
        return {
            "version": VERSION,
            "sources": list(flow.ROUTES),
            "targets": list(flow.TARGETS),
            "optional": sorted(flow.EXTRAS),
            "imports": str(root / "imports"),
            "workflow": "check_environment, plan_workflow, create_project, explicit user brief approval, approve_project, run_next_step. Poll get_status. Inspect get_evidence then review_step. Repeat until export_project.",
            "templates": list(flow.TEMPLATES),
            "skills": [
                p.parent.name
                for p in Path(__file__).with_name("skills").glob("*/SKILL.md")
            ],
            "limits": "No paid fallback. Physics is a separate trusted Godot scene. Review motion in playback.",
        }

    @mcp.tool()
    def check_environment() -> dict:
        """Check disk, GPU, tools and components. Availability does not imply a successful inference."""
        return doctor(root)

    @mcp.tool()
    def list_components() -> list[dict]:
        """List installed local options by stage with defaults and missing dependencies."""
        return doctor(root)["components"]

    @mcp.tool()
    def get_guidance(topic: str) -> str:
        """Read one bundled skill by name, template by key, or 'baseline' or 'secondary-physics-guide' offline."""
        if topic in flow.TEMPLATES:
            path = BASE / "examples" / (flow.TEMPLATES[topic] + ".template.json")
        elif topic in ("baseline", "secondary-physics-guide"):
            path = BASE / (
                "README.md" if topic == "baseline" else "SECONDARY-PHYSICS.md"
            )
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

    @mcp.tool()
    def plan_workflow(
        source: str = "image",
        target: str = "animated",
        extras: list[str] | None = None,
        overrides: dict[str, str] | None = None,
    ) -> list[dict]:
        """Preview a character plan and missing dependencies. Overrides map stage to registered ID."""
        return flow.plan(root, source, target, extras, overrides)

    @mcp.tool()
    def create_project(
        brief: str,
        source_file: str,
        source: str = "image",
        target: str = "animated",
        extras: list[str] | None = None,
        overrides: dict[str, str] | None = None,
        max_attempts: int = 4,
    ) -> dict:
        """Draft a pinned project from an image or GLB under imports. Optional stages: detail, split, contacts, joint, physics."""
        return flow.create(
            root, brief, source_file, source, target, extras, overrides, max_attempts
        )

    @mcp.tool()
    def list_projects() -> list[dict]:
        """Rediscover saved projects after reconnecting, without running anything."""
        return [
            {k: s[k] for k in ("id", "brief", "status", "index")}
            for s in (read(p) for p in (root / "projects").glob("*/project.json"))
        ]

    @mcp.tool()
    def approve_project(job: str) -> dict:
        """Record explicit user approval of the project brief."""
        return flow.approve(root, job)

    @mcp.tool()
    def get_status(job: str) -> dict:
        """Read pending step, template inputs, last evidence, worker log path and next action."""
        return flow.status(root, job)

    @mcp.tool()
    def run_next_step(job: str, inputs: dict | None = None) -> dict:
        """Start one worker. Supply named JSON objects from get_status. Optional edited FBX or dense GLB are imports filenames."""
        return flow.start(root, job, inputs)

    @mcp.tool()
    def repair_asset(job: str, options: dict) -> dict:
        """Try Blender repair of a rejected generated mesh. Options include method and target_triangles."""
        return flow.start(root, job, repair=options)

    @mcp.tool()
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

    @mcp.tool()
    def compare_versions(job: str, attempts: list[int]) -> list[dict]:
        """Compare evidence, timing, hashes and review notes for numbered attempts. Inspect images separately."""
        history = flow.load(root, job)["history"]
        if not attempts or not all(1 <= n <= len(history) for n in attempts):
            raise ValueError("Invalid attempt")
        return [history[n - 1] for n in attempts]

    @mcp.tool()
    def review_step(job: str, attempt: int, decision: str, findings: str) -> dict:
        """After actual inspection choose approve, revise or stop for the pending attempt."""
        return flow.review(root, job, attempt, decision, findings)

    @mcp.tool()
    def recover_project(job: str) -> dict:
        """Mark an abandoned worker failed after 30 seconds. Never replays generation."""
        return flow.recover(root, job)

    @mcp.tool()
    def export_project(job: str) -> dict:
        """Return verified and approved local deliverables, preserving prior attempts."""
        return flow.export(root, job)

    @mcp.tool()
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

    @mcp.tool()
    def set_default_component(component: str, trial_job: str) -> dict:
        """After a user-requested switch, promote the tested component from a completed and reviewed trial. Existing projects are pinned."""
        return select(root, component, flow.load(root, trial_job))

    @mcp.tool()
    def rollback_component() -> dict:
        """Restore the previous default selection for future projects."""
        return select(root)
