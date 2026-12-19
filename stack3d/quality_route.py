"""Keep measured refinement methods discoverable in CLI and MCP without auto-promoting a result."""
import argparse
import json
from pathlib import Path

import yaml

RECIPE = Path(__file__).with_name("policies") / "quality-workflow.yaml"


def recipe_locator():
    return {"tool": "asset_quality_route", "cli": "asset-quality-route",
            "version": _recipe()["version"], "finish_cli": "asset-character-finish"}


def _recipe():
    return yaml.safe_load(RECIPE.read_text(encoding="utf-8"))


def quality_route(usage="static", geometry="unverified", color="unverified",
                  clean_reference=False, matched_uv=False, assembled=False):
    """Return the versioned recipe, next operation, and (where eligible) exact UltraTex flags."""
    if usage not in ("static", "animated_humanoid", "animated_other"):
        raise ValueError("Invalid asset usage")
    if geometry not in ("unverified", "good", "defect"):
        raise ValueError("Invalid geometry diagnosis")
    if color not in ("unverified", "clean", "source_defect", "projection_defect"):
        raise ValueError("Invalid color diagnosis")
    if any(type(x) is not bool for x in (clean_reference, matched_uv, assembled)):
        raise ValueError("Evidence flags must be booleans")
    recipe = _recipe()
    flags = None
    if geometry == "defect":
        step = "repair_geometry"
    elif geometry == "unverified":
        step = "inspect_geometry"
    elif color == "unverified":
        step = "compare_clay_base_color_pbr"
    elif color == "projection_defect":
        step = "rebake_existing_uv" if matched_uv else "prepare_matching_uv_target"
    elif color == "source_defect":
        if assembled:
            step = "plan_component_texture_pass"
        elif not clean_reference:
            step = "prepare_clean_front_reference"
        elif not matched_uv:
            step = "prepare_matching_uv_target"
        else:
            step = "ultratex_base_color_comparison"
            flags = [x for item in recipe["color"]["ultratex"]["settings"].items()
                     for x in ("--" + item[0], str(item[1]))]
    elif assembled and usage != "static":
        step = "verify_component_motion_in_target_engine"
    elif usage == "animated_humanoid":
        step = "verify_idle_walk_run_in_godot"
    elif usage == "animated_other":
        step = "verify_motion_in_target_engine"
    else:
        step = "review_static_asset"
    return {"next_stage": step, "ultratex_flags": flags, "recipe": recipe,
            "can_promote_automatically": False,
            "motion_unverified": usage != "static",
            "whole_character_rig_compatible": False if assembled else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--usage", choices=("static", "animated_humanoid", "animated_other"), default="static")
    parser.add_argument("--geometry", choices=("unverified", "good", "defect"), default="unverified")
    parser.add_argument("--color", choices=("unverified", "clean", "source_defect", "projection_defect"), default="unverified")
    parser.add_argument("--clean-reference", action="store_true")
    parser.add_argument("--matched-uv", action="store_true")
    parser.add_argument("--assembled", action="store_true")
    print(json.dumps(quality_route(**vars(parser.parse_args())), indent=2))


if __name__ == "__main__":
    main()
