"""Build a pinned sequence of stages without changing the workspace."""

import shutil
from ..adapters.pixelartistry.recipes import BUDGETS, quality as resolve_quality, resolve_budget
from .catalog import BUILTIN, catalog, defaults, fingerprint, gpu, missing, tools
from .requirements import normalize

CHECKS = {
    "ornaments": "Inspect fit report, contact, reference silhouette, attachment and clipping before rigging.",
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
    "ground": "Review corrected ground contact, actual deformed mesh and exported inter-key samples.",
    "contacts": "Report only. Compare sliding, hovering and penetration against intended contact windows.",
    "joint": "Report only. Inspect bend deformation and intersections.",
    "physics": "Report only. Compare synchronized on/off playback, clipping and settling. Effects stay in Godot.",
    "verify": "Read export metrics and inspect final appearance. Confirm required motion in engine.",
    "repair": "Compare against prior geometry and materials. Reject losses to silhouette or texture.",
}
REQUIRED = {
    "ornaments": ["ornaments"],
    "prepare": ["split"],
    "isolate": ["isolation"],
    "assemble": ["fit"],
    "finish": ["finish"],
    "cloth": ["cloth"],
    "animate": ["bone_map"],
    "split": ["plane"],
    "contacts": ["contacts"],
    "ground": ["ground"],
    "joint": ["joint"],
    "physics": ["scene"],
    "detail": ["dense", "ray_distance"],
}
TEMPLATES = {
    "ornaments": "ornaments",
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
    "ground": "ground",
    "physics": "secondary-motion",
}
ROUTES = {"image": 0, "mesh": 1, "rigged": 2, "animated": 3}
TARGETS = {"mesh": 1, "rigged": 2, "animated": 3}
EXTRAS = {"ornaments", "cloth", "finish", "detail", "split", "contacts", "joint", "physics", "ground"}
AUTO_INPUT = {("animate", "retarget"): "bone_map", ("split", "coherent"): "plane"}
FIXED_STAGE_COMPONENTS = {"prepare": "pixelartistry", "isolate": "pixelartistry", "skeleton": "unirig"}


def stage_capability(stage):
    return {"prepare": "generate", "isolate": "generate", "part": "generate", "skeleton": "rig"}.get(stage, stage)


def supports_stage(stage, name, spec):
    return (spec["stage"] == stage_capability(stage)
            and FIXED_STAGE_COMPONENTS.get(stage, name) == name
            and not (name == "import-part" and stage != "part"))



def inputs_for(stage, name, spec):
    """Baseline inputs; concrete plans may remove context-dependent requirements."""
    if name == "import-part":
        return ["file"]
    return list(REQUIRED.get(stage, [])) if spec.get("builtin") else []


def plan(
    root,
    source="image",
    target="animated",
    extras=None,
    overrides=None,
    parts=None,
    quality="auto",
    requirements=None,
):
    requirements = normalize(requirements, target)
    parts = parts or []
    if (
        not isinstance(parts, list)
        or len(parts) != len(set(parts))
        or set(parts) - (BUDGETS.keys() - {"body"})
    ):
        raise ValueError("Use unique supported part names")
    extras = set(extras or [])
    if "ornaments" in extras and (source not in ("image", "mesh") or "split" in extras):
        raise ValueError("Fit ornaments on an unrigged host without coherent split")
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
        extras - {"detail", "finish", "ornaments"}
        and target != "animated"
        or "detail" in extras
        and ROUTES[source] > 1
    ):
        raise ValueError(
            "Motion checks require animated output. Normal baking requires an unrigged mesh."
        )
    if "ground" in extras and (parts or {"finish", "ornaments", "cloth"} & extras):
        raise ValueError("Ground correction needs a single intact skinned body without morphs")
    selected = {**BUILTIN, **defaults(root)["active"], **(overrides or {})}
    if source == "image" and "ornaments" in extras and selected["generate"] != "pixelartistry":
        raise ValueError("Image ornaments require PixelArtistry's reviewed clean-reference preparation; use a clean mesh for another generator")
    if "ground" in extras and selected["ground"]!="blender-ground-contact":
        raise ValueError("Ground correction requires the built-in audited Blender stage")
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
        if parts or {"finish", "ornaments"} & extras:
            fallback.append("Retain named meshes and shape keys")
        if "ornaments" in extras or (fallback and not missing(cat["blender-humanoid"], cfg, gpus)):
            selected["rig"] = "blender-humanoid"
    if "ornaments" in extras and ROUTES[source] < 2 <= TARGETS[target] and selected["rig"] != "blender-humanoid":
        raise ValueError("Use blender-humanoid for named rigid attachments or export the fitted mesh")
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
    stages.extend(x for x in ("detail", "finish", "ornaments") if x in extras)
    if ROUTES[source] < 2 <= TARGETS[target]:
        if selected["rig"] == "unirig":
            stages.append("skeleton")
        stages.append("rig")
    if target == "animated" and source != "animated":
        stages.append("animate")
    stages.extend(
        x for x in ["ground", "split", "joint", "contacts", "cloth", "physics"] if x in extras
    )
    stages.append("verify")
    if set(overrides or {}) - set(stages) or set(overrides or {}) - BUILTIN.keys() - {
        "part:" + p for p in parts
    }:
        raise ValueError("Select adapters only for scheduled capabilities")
    steps = []
    for token in stages:
        stage, _, part = token.partition(":")
        capability = stage_capability(stage)
        name = FIXED_STAGE_COMPONENTS.get(stage) or selected.get(
            token, "import-part" if source == "mesh" and part else selected[capability],
        )
        if name not in cat or not supports_stage(stage, name, cat[name]):
            raise ValueError("No compatible component for " + capability)
        spec = cat[name]
        issues = missing(spec, cfg, gpus, root)
        if stage == "verify" and "split" in extras and not shutil.which(cfg["godot"]):
            issues.append("Godot for animation comparison")
        options = {}
        if stage == "verify" and requirements:
            if name != BUILTIN["verify"]:
                raise ValueError("Explicit project requirements need the built-in export verifier")
            options["requirements"] = requirements
            if requirements.get("symmetry") and not shutil.which(cfg["blender"]):
                issues.append("Blender for surface symmetry measurement")
        required = inputs_for(stage, name, spec)
        if part:
            options.update(part=part, triangles=BUDGETS[part])
        if name == "pixelartistry":
            options["quality"] = preset
            options["remesh_backend"] = cfg.get("remesh_backend", "cumesh")
            if options["remesh_backend"] == "wtivo":
                options["wtivo_cpu_limit"] = cfg.get("wtivo_cpu_limit", 8)
            if stage == "generate":
                options["triangles"] = BUDGETS["body"]
            if stage in ("generate", "part"):
                options["triangles"], options["max_triangle_budget"] = resolve_budget(part or "body", options["remesh_backend"])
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
