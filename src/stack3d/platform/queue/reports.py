"""Advance successful, read-only built-in checks. Never rate a visual change."""

from pathlib import Path

from ...quality.review_quality import review_evidence
from ...storage import read
from ..catalog import BUILTIN
from ..evidence import check_files, current_asset, latest
from ...quality.requirements import require_pass
from ..requirements import state_contract
from . import branches


def passing_report(state, stage, report):
    if stage == "verify":
        if state_contract(state):
            require_pass(state, report, current_asset(state))
        expected = "passed" if latest(state, "before_split") else "not_applicable"
        if report["preservation"]["status"] != expected:
            return None
        if not report["triangles"] or not report["materials"]:
            return None
        if report.get("appearance", {}).get("status") == "review":
            return None
        normals = report["normal_maps"]
        if normals["status"] not in {"not_applicable", "needs_visual_review", "warning"}:
            return None
        return f"GLB verified. Preservation {expected}. Normal maps {normals['status']}."
    if stage == "joint" and report["status"] == "keep" and report.get("source"):
        return "Joint check recommends keeping the existing mesh."
    if stage == "contacts":
        result = review_evidence(report)["contacts"]
        if result["status"] == "within_supplied_limits" and result["windows"]:
            return "Measured contact windows within supplied limits."
    return None


def complete_report(state, attempt):
    stage = attempt["stage"]
    if (
        not attempt.get("queue_token")
        or attempt.get("require_review", True)
        or stage not in {"verify", "joint", "contacts"}
        or attempt["component"] != BUILTIN[stage]
        or set(attempt["files"]) != {stage}
    ):
        return
    check_files(attempt)
    try:
        summary = passing_report(state, stage, read(Path(attempt["files"][stage])))
    except (KeyError, TypeError, ValueError, OSError):
        summary = None
    if summary:
        attempt.update(decision="approve", automatic_report=summary, findings=summary)
        branches.advance(state)
