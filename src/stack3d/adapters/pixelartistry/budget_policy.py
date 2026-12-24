"""Bounded per-component budgets; no automatic recovery on unmeasured geometry."""
BUDGETS = {
    "body": 19000,
    "head": 4500,
    "loincloth": 2000,
    "arm": 2200,
    "leg": 2200,
    "glasses": 1600,
    "hand": 2400,
    "foot": 1800,
    "hair": 2800,
    "garment": 3000,
    "accessory": 1500,
}

MAX_TRIANGLES = 500_000


def resolve_budget(part, backend, requested=None, maximum=None):
    if part not in BUDGETS or backend not in {"cumesh", "cgal", "wtivo"}:
        raise ValueError("Unsupported component or remesh backend")
    target = BUDGETS[part] if requested is None else requested
    if type(target) is not int or not 100 <= target <= MAX_TRIANGLES:
        raise ValueError("triangle_budget must be an integer from 100 to 500000")
    # An explicit target is strict unless the operator also grants a higher ceiling.
    if maximum is None:
        maximum = max(target, 19000) if requested is None and part != "body" and backend == "cumesh" else target
    if type(maximum) is not int or not target <= maximum <= MAX_TRIANGLES:
        raise ValueError("max_triangle_budget must be an integer >= triangle_budget and <= 500000")
    if maximum > target and backend != "cumesh":
        raise ValueError("Adaptive triangle budgets currently require CuMesh; use an explicit fixed target")
    return target, maximum


def trial_budgets(target, maximum):
    # At most two additional simplifications of the same dense mesh.
    return sorted({target, min(2 * target, maximum), maximum})


def measured(report):
    return all(report.get(k) is not None for k in ("surface_p95", "intersection_fraction", "boundary_length"))


def severe(report):
    return measured(report) and (report["surface_p95"] >= .015 or report["intersection_fraction"] >= .10)


def improves(old, new):
    if not measured(old) or not measured(new):
        return False
    # Do not trade a worse boundary or self-intersection rate for resolution.
    if any(new[k] > old[k] * 1.05 + 1e-6 for k in ("surface_p95", "intersection_fraction", "boundary_length")):
        return False
    if new.get("nonmanifold_edges", 0) > old.get("nonmanifold_edges", 0):
        return False
    if new.get("surface_max") is not None and old.get("surface_max") is not None and new["surface_max"] > old["surface_max"] * 1.05 + 1e-6:
        return False
    return any(old[k] > 0 and new[k] <= .75 * old[k] for k in ("surface_p95", "intersection_fraction"))
