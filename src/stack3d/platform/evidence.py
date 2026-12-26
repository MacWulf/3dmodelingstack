"""Validate previously reviewed outputs and anatomical suggestions."""

import math
from pathlib import Path
from ..storage import digest, read
from .planning import AUTO_INPUT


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
    if any(
        a.get("index") == s["index"]
        and key in a.get("automatic_inputs_used", [])
        and a.get("decision") in {"failed", "revise"}
        for a in s["history"]
    ):
        return key, {
            "status": "review",
            "reason": "A prior automatic attempt failed or was rejected; supply a reviewed input.",
        }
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
        if (
            row.get("status") == "candidate"
            and type(confidence) in (float, int)
            and 0.8 <= confidence <= 1
            and isinstance(value, dict)
        ):
            if key == "bone_map":
                mapping = value.get("map")
                valid = (
                    isinstance(mapping, dict)
                    and len(mapping) >= 15
                    and all(isinstance(v, str) and v for v in mapping.values())
                    and len(set(mapping.values())) == len(mapping)
                    and "pelvis" in mapping.values()
                )
            else:

                def vector(v):
                    return (
                        isinstance(v, list)
                        and len(v) == 3
                        and all(type(x) in (int, float) and math.isfinite(x) for x in v)
                    )

                normal = value.get("normal")
                tol = value.get("tolerance")
                valid = (
                    vector(value.get("point"))
                    and vector(normal)
                    and any(normal)
                    and type(tol) in (int, float)
                    and math.isfinite(tol)
                    and 0 < tol <= 0.002
                )
            if valid:
                return key, row
        return key, {
            "status": "review",
            "reason": row.get("reason") or "No validated automatic candidate.",
        }
    return key, {
        "status": "review",
        "reason": "No anatomical analysis for the approved source; supply a reviewed input.",
    }


def automatic_review_block(attempt):
    if attempt.get("stage") != "animate" or "bone_map" not in attempt.get(
        "automatic_inputs_used", []
    ):
        return None
    path = attempt["files"].get("deformation")
    if not path:
        return "Automatic retargeting has no pose measurements."
    report = read(Path(path))
    meshes = list(report.get("meshes", {}).values())
    if not meshes or not any(m.get("peak_motion_by_height", 0) >= 0.01 for m in meshes):
        return "Automatic retargeting did not produce enough measured motion."
    if report.get("warnings") or any(
        m.get("unweighted") or m.get("edges_above_2x") for m in meshes
    ):
        return "Automatic retargeting visibly risks deformation. Revise with a reviewed bone_map or stop."
    return None


def check_files(attempt):
    for key, path in attempt["files"].items():
        if digest(Path(path)) != attempt["digests"][key]:
            raise ValueError("Changed evidence: " + key)


def validate_visual_scores(attempt, scores):
    """Validate the score contract and the evidence it describes."""
    from .multiview import ANGLES

    if attempt["stage"] not in (
        "generate", "repair", "part", "assemble", "finish", "ornaments", "detail",
    ):
        raise ValueError("Score a visual mesh candidate")
    if set(scores) != {"identity", "silhouette", "surface", "fit"} or not all(
        type(v) is int and 0 <= v <= 100 for v in scores.values()
    ):
        raise ValueError("Score identity, silhouette, surface and fit from 0 to 100")
    if not ANGLES.keys() <= attempt["files"].keys():
        raise ValueError("Enable previews for scored visual review")
    check_files(attempt)


def comparable_candidates(history, attempt):
    """Only compare candidates from the same crop, source and input evidence."""
    return [
        x
        for x in history
        if x["index"] == attempt["index"]
        and x["decision"] in ("pending", "revise")
        and x.get("inputs_from") == attempt.get("inputs_from")
        and x.get("scores")
        and x.get("digests", {}).get("reference_set") == attempt.get("digests", {}).get("reference_set")
        and x.get("repair_source") == attempt.get("repair_source")
        and not x["defects"]
        and min(x["scores"].values()) >= 80
    ]


def eligible_for_approval(candidate):
    from .multiview import approval_gate

    try:
        check_files(candidate)
        approval_gate(candidate)
        return not automatic_review_block(candidate)
    except (ValueError, OSError):
        return False


def select_scored_candidate(history, attempt, finalize):
    """Rank only verified, like-for-like candidates; exploration never approves."""
    from .multiview import approval_gate

    eligible = comparable_candidates(history, attempt)
    if not finalize:
        return None
    eligible = [x for x in eligible if eligible_for_approval(x)]
    if not eligible and min(attempt["scores"].values()) >= 80 and not attempt["defects"]:
        approval_gate(attempt)
    if not eligible:
        return None
    winner = max(eligible, key=lambda x: (min(x["scores"].values()), sum(x["scores"].values())))
    check_files(winner)
    return winner
