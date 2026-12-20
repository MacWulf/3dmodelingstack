"""Evaluate supplied reference and world-space contact measurements without gate failures."""
import math


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("a finite number is required")
    return value


def reference_review(entry):
    source = entry.get("source")
    observations = entry.get("observations", [])
    if not isinstance(source, str) or not source.strip() or not observations:
        return {"status": "not_assessed", "reason": "No applicable reference and measurements"}
    rows = []
    for observed in observations:
        low, high = map(number, observed["range"])
        actual = number(observed["actual"])
        if low > high or not observed["name"] or not observed["units"]:
            raise ValueError("Named observation, units and ordered reference range required")
        rows.append({**observed, "outside_reference_range": not low <= actual <= high})
    return {"status": "warning" if any(r["outside_reference_range"] for r in rows) else "within_supplied_ranges",
            "source": source, "observations": rows}


def contact_review(entry):
    windows = entry.get("windows", [])
    if not windows:
        return {"status": "not_assessed", "reason": "No annotated contact windows"}
    if entry.get("surface") != "flat":
        return {"status": "not_assessed", "reason": "Only flat support surfaces are implemented"}
    tolerances = {key: number(entry["limits"][key]) for key in ("slide_speed", "hover", "penetration")}
    if min(tolerances.values()) < 0:
        raise ValueError("Contact thresholds cannot be negative")
    rows = []
    for window in windows:
        points = [(number(t), number(x), number(y), number(z)) for t, x, y, z in window["samples"]]
        if len(points) < 2 or any(a[0] >= b[0] for a, b in zip(points, points[1:])):
            raise ValueError("Each contact window needs at least two strictly increasing sample times")
        floor_y = number(window["floor_y"])
        # Worlds are Y-up. Evaluate only the intended plant window, not flight/swing.
        speeds = sorted(math.hypot(b[1]-a[1], b[3]-a[3])/(b[0]-a[0]) for a, b in zip(points, points[1:]))
        values = {"slide_speed": speeds[math.ceil(0.95 * len(speeds))-1],
                  "hover": max(0.0, max(p[2]-floor_y for p in points)),
                  "penetration": max(0.0, max(floor_y-p[2] for p in points))}
        rows.append({"contact": window["contact"], "samples": len(points), **values,
                     "warnings": [key for key, dist in values.items() if dist > tolerances[key]]})
    return {"status": "warning" if any(r["warnings"] for r in rows) else "within_supplied_limits",
            "windows": rows, "limits": tolerances}


def review_evidence(data):
    result = {}
    if not isinstance(data, dict):
        return {"status": "not_assessed", "reason": "Review evidence must be a JSON object"}
    for key, check in (("plausibility", reference_review), ("contacts", contact_review)):
        try:
            result[key] = check(data.get(key, {}))
        except (ValueError, KeyError, TypeError, AttributeError) as err:
            result[key] = {"status": "not_assessed", "reason": f"Invalid review evidence: {err}"}
    return result
