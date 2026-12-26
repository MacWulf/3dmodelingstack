"""Turn visual observations from the host agent into a reviewable project plan."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from . import planning, routing

GENERATORS = {
    "glasses": "Paired rims, lenses, bridge and temples. Anchor at bridge.",
    "button": "Bevelled circular button with thread holes. Repeat down a garment.",
    "ring": "Torus. Adjust rotation for a hoop or jewellery.",
    "buckle": "Rounded rectangular frame with a central bar.",
    "ornament": "Radial rosette with adjustable petals and centre.",
    "custom": "Compose bounded sphere, box, cylinder, torus, tube, lathe and extrude primitives.",
}


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,30}$")
    evidence: str = Field(min_length=3, max_length=400)
    kind: Literal[
        "head",
        "hand",
        "arm",
        "leg",
        "foot",
        "hair",
        "garment",
        "loincloth",
        "accessory",
        "glasses",
        "button",
        "ring",
        "buckle",
        "ornament",
        "other",
    ]
    visible: bool = True
    detailed: bool = False
    covered_seam: bool = False
    regular: bool = False
    count: int = Field(default=1, ge=1, le=24)
    generator: (
        Literal["glasses", "button", "ring", "buckle", "ornament", "custom"] | None
    ) = None


def classify(observations):
    if not 1 <= len(observations) <= 48:
        raise ValueError("Supply 1 to 48 observations")
    rows = [Observation.model_validate(o) for o in observations]
    if len({r.label for r in rows}) != len(rows):
        raise ValueError("Give each observation a unique label")
    parts, recipes, decisions = [], [], []
    for row in rows:
        kind = row.kind
        family = (
            "accessory" if kind in {"ornament", "buckle", "button", "ring"} else kind
        )
        route, reason = "base", "Keep continuous geometry"
        if not row.visible:
            reason = "Insufficient visual evidence"
        elif row.generator or (row.regular and kind in GENERATORS):
            generator = row.generator or kind
            recipes.append(
                {"label": row.label, "generator": generator, "count": row.count}
            )
            route, reason = "procedural", "Explicit generator or regular geometry"
        elif kind in {"head", "hand", "arm", "leg", "foot"} and not row.covered_seam:
            reason = "Exposed joint: keep coherent, inspect the full limb"
        elif family in planning.BUDGETS and (row.detailed or kind == "head"):
            if family in parts or row.count > 2:
                route, reason = (
                    "review",
                    "One reconstruction per family. Group symmetric pairs or keep the region coherent.",
                )
            else:
                parts.append(family)
                route, reason = (
                    "separate",
                    "Dedicated reconstruction and texture budget",
                )
        elif row.detailed:
            route, reason = (
                "review",
                "Choose a custom recipe or a registered part family",
            )
        decisions.append(
            {
                **row.model_dump(),
                "route": route,
                "reason": reason,
                "part": family if route == "separate" else None,
            }
        )
    if len(recipes) > 32:
        raise ValueError("At most 32 distinct recipes per stage")
    if sum(r["count"] for r in recipes) > 48:
        raise ValueError("At most 48 fitted instances per stage")
    return {"decisions": decisions, "parts": parts, "recipes": recipes}


def recommend(
    root, source_file, target, observations, extras, quality, overrides, prefer, requirements=None
):
    design = classify(observations)
    extras = list(extras or [])
    if not design["recipes"] and "ornaments" in extras:
        raise ValueError("Describe procedural details in observations")
    if design["recipes"] and "ornaments" not in extras:
        extras.append("ornaments")
    if target not in planning.TARGETS:
        raise ValueError("Choose a character target")
    route = routing.recommend(
        root, target, source_file, extras, design["parts"], quality, overrides, prefer, component_plan=True, requirements=requirements
    )
    route["arguments"]["observations"] = [
        Observation.model_validate(o).model_dump() for o in observations
    ]
    route["components"] = design
    route["note"] += (
        " Mesh inputs require imported replacement parts. Resolve review rows before drafting."
    )
    return route
