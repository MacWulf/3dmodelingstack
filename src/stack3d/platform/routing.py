"""Read-only task routing. Return reproducible project arguments, never change defaults."""

from . import catalog, flow, planning, three
from .requirements import normalize

ASSETS = {
    "prop": (
        [
            "create_asset",
            "approve_asset",
            "eligible_providers",
            "generate_version",
            "get_preview",
            "submit_review",
        ],
        "Rank providers against the approved asset brief.",
    ),
    "repair": (
        ["asset_status", "repair_asset_version", "get_preview", "submit_review"],
        "Create a separate Blender candidate for a static asset version.",
    ),
    "godot": (
        ["asset_status", "verify_godot_import"],
        "Use the engine for asset import evidence. Character physics needs the physics extra.",
    ),
}
GOALS = [*planning.TARGETS, "preview", "low-poly", "motion-design", "motion-capture", *ASSETS]


def recommend(
    root,
    goal,
    source_file=None,
    extras=None,
    parts=None,
    quality="auto",
    overrides=None,
    prefer=None,
    *, component_plan=False, requirements=None,
):
    if goal not in GOALS:
        raise ValueError(f"Choose from {GOALS}")
    if goal not in planning.TARGETS and (
        extras or parts or overrides or prefer or quality != "auto" or requirements is not None
    ):
        raise ValueError("Project options require a character target")
    if goal in ASSETS:
        tools, reason = ASSETS[goal]
        environment = catalog.doctor(root)["tools"]
        required = "godot" if goal == "godot" else "blender"
        return {
            "tools": tools,
            "reason": reason,
            "environment": environment,
            "missing": [] if environment[required] else [required],
        }
    if goal == "motion-capture":
        from ..capture import VIDEO, capabilities

        if source_file:
            flow.incoming(root, source_file, VIDEO)
        return {**capabilities(root), "tools": ["get_guidance", "motion_capture", "preview_glb"],
                "guidance": {"topic": "motion-capture-guide"}, "input": source_file,
                "automatic_execution": False}
    if not source_file:
        raise ValueError("Specify a workspace import")
    path = flow.incoming(root, source_file, {".glb", ".jpg", ".jpeg", ".png", ".webp"})
    if goal == "low-poly":
        if path.suffix.lower() == ".glb":
            raise ValueError("MeshAxiom generates new geometry from an image, not an existing GLB")
        return {
            "component": "meshaxiom",
            "mode": "manual-opt-in",
            "automatic_download": False,
            "automatic_execution": False,
            "input": source_file,
            "tools": ["get_guidance", "inspect_reference", "preview_glb", "recommend_tools"],
            "guidance": {"topic": "low-poly-guide"},
            "reason": "Direct low-poly image-to-mesh generation; not high-poly decimation.",
            "note": "Check the local runtime and weights. If missing, ask before downloading. Review geometry, then import the accepted GLB; normal character defaults are unchanged.",
        }
    if goal == "motion-design":
        if path.suffix.lower() != ".glb":
            raise ValueError("Motion design requires a rigged GLB")
        document = flow.validate_glb(path)
        if not document.get("skins"):
            raise ValueError("Rig and review the GLB before motion design")
        return {
            "mode": "manual-opt-in",
            "input": source_file,
            "automatic_download": False,
            "automatic_execution": False,
            "tools": ["get_guidance", "preview_glb", "recommend_tools", "plan_workflow", "create_project"],
            "guidance": {"topic": "motion-design-guide"},
            "reason": "Plan anatomy-aware motion, reference timing, support contacts and review before baking.",
            "motion_routes": {
                "video": {"tool": "motion_capture", "guidance": "motion-capture-guide"},
                "humanoid": ["ardy", "kimodo.cpp (fallback)"],
                "blender": catalog.tools(root)["blender"],
                "ardy_setup": str(catalog.BASE / "adapters/ardy/README.md"),
                "ardy_requirements": str(catalog.BASE / "adapters/ardy/requirements-windows.txt"),
                "ardy_adapter": str(catalog.BASE / "adapters/ardy/generate.py"),
                "soma_clip_adapter": str(catalog.BASE / "engines/blender/soma-motion-to-clip.py"),
                "nonhuman": ["reference/key poses", "mocapanything-v2 (candidate)", "unimate (optional local layer)"],
                "contacts": {"extra": "ground", "input": "ground", "mode": "reviewed explicit chains; walk, stand or explicit support windows", "surface": "flat ground", "root_travel": "separate optional task"},
            },
            "optional_proxy_skin": {
                "script": str(catalog.BASE / "engines/blender/proxy_skin.py"),
                "blender": catalog.tools(root)["blender"],
                "requires": "Static single-mesh skinned GLB; explicit review of severe skinning defects.",
            },
            "note": "The existing character defaults are unchanged. Motion generation, retargeting and deformation review are distinct.",
        }
    if goal == "preview":
        if path.suffix.lower() != ".glb":
            raise ValueError("Generate a GLB before interactive review")
        doc = three.inspect(path)
        return {
            "tools": ["preview_glb"],
            "arguments": {"source_file": source_file},
            "reason": "Inspect geometry and embedded clips offline without regeneration.",
            "clips": len(doc.get("animations", [])),
            **three.status(root),
        }

    source = "image"
    if path.suffix.lower() == ".glb":
        doc = flow.validate_glb(path)
        if doc.get("animations") and not doc.get("skins"):
            raise ValueError(
                "Unskinned animation: preview directly or supply a static rigging input"
            )
        source = (
            "animated"
            if doc.get("animations")
            else "rigged"
            if doc.get("skins")
            else "mesh"
        )
    if source == "image" and "ornaments" in (extras or []) and not component_plan:
        raise ValueError("Inspect the reference with inspect_reference, then use plan_components for image ornaments")
    choices = dict(overrides or {})
    args = {
        "source_file": source_file,
        "source": source,
        "target": goal,
        "extras": extras or [],
        "parts": parts or [],
        "quality": quality,
        "overrides": choices,
    }

    req = normalize(requirements, goal)
    if req:
        args["requirements"] = req

    def plan():
        return planning.plan(root, source, goal, extras, choices, parts, quality, req)

    initial = plan()
    scheduled = {s["stage"] for s in initial} & catalog.BUILTIN.keys()
    if set(prefer or {}) - scheduled:
        raise ValueError("Preferences must refer to scheduled adapter stages")
    active = catalog.defaults(root)["active"]
    available = catalog.catalog(root)
    cfg, gpus = catalog.tools(root), catalog.gpu()
    decisions = []
    for step in initial:
        stage = step["stage"]
        if stage not in scheduled:
            continue
        tags = set((prefer or {}).get(stage, []))
        candidates = []
        for name, spec in available.items():
            if spec["stage"] != stage or name == "import-part":
                continue
            issues = catalog.missing(spec, cfg, gpus, root)
            if stage == "generate" and source == "image" and "ornaments" in (extras or []) and name != "pixelartistry":
                issues.append("Requires reviewed clean-reference preparation")
            if name == "unirig" and (parts or {"finish", "ornaments"} & set(extras or [])):
                issues.append("Retain named meshes and shape keys")
            if stage == "rig" and "ornaments" in (extras or []) and name != "blender-humanoid":
                issues.append("Requires named rigid attachments")
            candidates.append(
                {
                    "id": name,
                    "missing": issues,
                    "matches": sorted(tags.intersection(spec.get("traits", []))),
                }
            )
        current = step["component"]
        reason = "Planner default or built-in fallback"
        if stage in choices or stage in active:
            reason = (
                "Explicit override" if stage in choices else "Operator-selected default"
            )
        else:
            ready = [c for c in candidates if not c["missing"]]
            if ready:
                best = min(
                    ready,
                    key=lambda c: (-len(c["matches"]), c["id"] != current, c["id"]),
                )
                if best["id"] != current:
                    choices[stage] = best["id"]
                    reason = (
                        "Preferred traits" if best["matches"] else "Default unavailable"
                    )
        decisions.append(
            {
                "stage": stage,
                "selected": choices.get(stage, current),
                "reason": reason,
                "candidates": candidates,
            }
        )
    steps = plan() if choices != (overrides or {}) else initial
    return {
        "tools": [
            "create_project",
            "approve_project",
            "run_next_step",
            "get_status",
            "get_evidence",
            "review_step",
            "export_project",
        ],
        "arguments": args,
        "decisions": decisions,
        "steps": steps,
        "missing": sorted({issue for s in steps for issue in s["missing"]}),
        "note": "Add the brief. Disclose substitutions before approval. Presence is not a quality test.",
    }
