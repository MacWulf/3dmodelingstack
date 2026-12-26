"""Read-only API projection of the existing registry and workflow contracts."""
from pathlib import Path, PureWindowsPath

from . import catalog, planning, routing
from .requirements import ProjectRequirements


def _public_issue(issue):
    # Local paths are not part of the capability contract (and may be sensitive).
    return "required local dependency" if Path(issue).is_absolute() or PureWindowsPath(issue).is_absolute() else issue


def describe(root, stage=None, component=None):
    specs = catalog.catalog(root)
    if stage is not None and stage not in planning.CHECKS:
        raise ValueError("Unknown workflow stage")
    if component is not None and component not in specs:
        raise ValueError("Unknown registered component")
    capability = {"prepare": "generate", "isolate": "generate", "part": "generate", "skeleton": "rig"}.get(stage, stage)
    cfg, gpus = catalog.tools(root), catalog.gpu()
    selected = {**catalog.BUILTIN, **catalog.defaults(root)["active"]}
    components = [
        dict(id=name, stage=spec["stage"], version=spec["version"],
             builtin=bool(spec.get("builtin")), output=catalog.OUTPUT.get(spec["stage"]),
             traits=spec.get("traits", []), default=selected.get(spec["stage"]) == name,
             min_vram_gb=spec.get("min_vram_gb", 0), license=spec.get("license"),
             missing=[_public_issue(x) for x in catalog.missing(spec, cfg, gpus, root)])
        for name, spec in sorted(specs.items())
        if (capability is None or spec["stage"] == capability) and (component is None or name == component)
    ]
    if component is not None and not components:
        raise ValueError("Component does not match the requested stage")
    stages = [
        dict(stage=name, required=planning.REQUIRED.get(name, []),
             automatic_inputs=sorted({key for (s, _), key in planning.AUTO_INPUT.items() if s == name}),
             checks=message)
        for name, message in planning.CHECKS.items() if stage is None or name == stage
    ]
    return {
        "schema_version": 1,
        "components": components,
        "stages": stages,
        "sources": list(planning.ROUTES),
        "targets": list(planning.TARGETS),
        "extras": sorted(planning.EXTRAS),
        "templates": list(planning.TEMPLATES),
        "goals": routing.GOALS,
        "selection": {"recommend": "recommend_tools", "overrides": "registered IDs by stage",
                      "external": "operator-installed local adapters or reviewed workspace imports",
                      "requires_project_approval": True},
        "project_requirements": ProjectRequirements.model_json_schema(),
        "verification": {
            "max_triangles": "final active-scene triangle count, including instances",
            "texture": "required maps and image dimensions on used material bindings",
            "symmetry": "estimated rest-surface reflection coverage in Blender world coordinates",
            "rig": "valid used skin and vertex weights; not anatomical or rig symmetry",
            "animation": "validated clip channels and positive duration; review motion visually",
            "status": ["passed", "failed", "unverified"],
        },
    }
