"""Stack3D's private ComfyUI mesh node. No state or upstream checkout modifications."""
from pathlib import Path
import json
import os
import re
import subprocess
import sys
import tempfile
import time

import numpy as np
import torch

try:
    from .budget_policy import trial_budgets, measured, severe, improves
except ImportError:
    from budget_policy import trial_budgets, measured, severe, improves


def arrays(mesh):
    v, f = mesh.vertices, mesh.faces
    if v.ndim == 2:
        v = v.unsqueeze(0)
    if f.ndim == 2:
        f = f.unsqueeze(0)
    if v.ndim != 3 or f.ndim != 3 or v.shape[0] != 1 or f.shape[0] != 1 or v.shape[-1] != 3 or f.shape[-1] != 3:
        raise ValueError("Expected one triangular MESH")
    nv = int(mesh.vertex_counts[0]) if getattr(mesh, 'vertex_counts', None) is not None else v.shape[1]
    nf = int(mesh.face_counts[0]) if getattr(mesh, 'face_counts', None) is not None else f.shape[1]
    v = v[0, :nv].detach().cpu().contiguous().numpy().astype(np.float32)
    f = f[0, :nf].detach().cpu().contiguous().numpy().astype(np.int32)
    if not len(v) or not len(f) or not np.isfinite(v).all() or f.min() < 0 or f.max() >= len(v):
        raise ValueError("Invalid mesh coordinates or faces")
    return v, f


def normalize(v):
    lo, hi = v.min(0), v.max(0)
    center = (lo + hi) / 2
    extent = float((hi - lo).max())
    if extent <= 0 or not np.isfinite(extent):
        raise ValueError("Empty mesh extent")
    return np.ascontiguousarray((v - center) / extent), center, extent


def topology(v, f):
    e = np.concatenate((f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]))
    e.sort(axis=1)
    edges, counts = np.unique(e, axis=0, return_counts=True)
    boundary = edges[counts == 1]
    return dict(vertices=len(v), triangles=len(f), boundary_edges=int(len(boundary)), nonmanifold_edges=int((counts > 2).sum()), boundary_length=float(np.linalg.norm(v[boundary[:,0]] - v[boundary[:,1]], axis=1).sum()))


def simplify_dense(high, target):
    import cumesh
    a, b = high
    m = cumesh.CuMesh()
    m.init(torch.from_numpy(np.ascontiguousarray(a)).cuda(), torch.from_numpy(np.ascontiguousarray(b, dtype=np.int32)).cuda())
    m.remove_unreferenced_vertices(); m.remove_duplicate_faces(); m.remove_degenerate_faces()
    m.repair_non_manifold_edges(); m.fill_holes(max_hole_perimeter=.03)
    m.simplify(max(4, target - max(4, target // 100)), verbose=False)
    m.remove_non_manifold_faces(); m.repair_non_manifold_edges(); m.remove_duplicate_faces(); m.remove_degenerate_faces()
    m.fill_holes(max_hole_perimeter=.03); m.remove_unreferenced_vertices(); m.unify_face_orientations()
    x, y = m.read()
    result = (x.cpu().numpy(), y.cpu().numpy())
    del m, x, y
    torch.cuda.empty_cache()
    return result


def measure_candidate(high, low, target, surface=True):
    v, f = low
    if not len(v) or not len(f) or not np.isfinite(v).all() or f.min() < 0 or f.max() >= len(v) or len(f) > target:
        raise RuntimeError("Invalid or over-budget candidate")
    report = {"budget": target, **topology(v, f), "surface_p95": None, "surface_max": None, "intersection_fraction": None}
    try:
        import pymeshlab as ml
        ms = ml.MeshSet(); ms.add_mesh(ml.Mesh(vertex_matrix=v, face_matrix=f)); ms.compute_selection_by_self_intersections_per_face()
        report["self_intersecting_faces"] = int(ms.current_mesh().selected_face_number())
        report["intersection_fraction"] = report["self_intersecting_faces"] / len(f)
    except Exception as exc:
        report["self_intersecting_faces"] = None
        report["intersection_check_error"] = type(exc).__name__
    if surface:
        try:
            import trimesh
            points = high[0][np.linspace(0, len(high[0])-1, min(512,len(high[0])), dtype=int)]
            model = trimesh.Trimesh(v, f, process=False)
            # Bound memory even for a manually requested large triangle target.
            batch = max(1, min(8, 160000 // len(f)))
            distances = np.concatenate([trimesh.proximity.closest_point_naive(model, points[i:i+batch])[1] for i in range(0,len(points),batch)])
            if not np.isfinite(distances).all():
                raise ValueError("Invalid surface distances")
            report.update(surface_p95=float(np.quantile(distances,.95)), surface_max=float(distances.max()), surface_samples=len(points))
        except Exception as exc:
            report["surface_check_error"] = type(exc).__name__
    return report


def adaptive_simplify(high, target, maximum):
    """All attempts share one dense reconstruction. A candidate is never auto-approved."""
    chosen = None
    attempts = []
    for budget in trial_budgets(target, maximum):
        if chosen is not None and not severe(chosen[1]):
            break
        low = simplify_dense(high, budget)
        stats = measure_candidate(high, low, budget, surface=maximum > target)
        attempts.append(stats)
        print("[Stack3D budget trial]", json.dumps(stats), flush=True)
        if chosen is None or improves(chosen[1], stats):
            chosen = (low, stats)
    low, selected = chosen
    return low, selected, attempts


def cumesh_route(v, f, resolution, target, maximum):
    import cumesh
    if not torch.cuda.is_available():
        raise RuntimeError("CuMesh requires CUDA; no automatic CPU fallback")
    a, b = cumesh.remeshing.reconstruct_mesh_dc_quad(
        torch.from_numpy(v).cuda(), torch.from_numpy(f).cuda(), resolution,
        band=1, remove_inner_faces=True, verbose=False,
    )
    high = (a.cpu().numpy(), b.cpu().numpy())
    del a, b
    torch.cuda.empty_cache()
    low, selected, attempts = adaptive_simplify(high, target, maximum)
    return high, low, selected, attempts


def cgal_route(v, f, target):
    # CGAL (GPL) is a separately installed optional runtime. No code or binary is bundled.
    with tempfile.TemporaryDirectory(prefix="stack3d-cgal-") as temp:
        directory = Path(temp)
        np.savez(directory / "in.npz", v=v, f=f)
        cmd = [sys.executable, str(Path(__file__).with_name("cgal_worker.py")), str(directory), str(target)]
        subprocess.run(cmd, check=True, timeout=300, env={**os.environ, "OMP_NUM_THREADS": "4", "MKL_NUM_THREADS": "4", "OPENBLAS_NUM_THREADS": "4"})
        with np.load(directory / "out.npz", allow_pickle=False) as data:
            return (data['hv'], data['hf']), (data['lv'], data['lf'])


class Stack3DRemesh:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"mesh": ("MESH",), "backend": (["cumesh", "cgal"],), "resolution": ("INT", {"default": 1024, "min": 256, "max": 2048}), "target": ("INT", {"default": 19000, "min": 100, "max": 500000}), "report_name": ("STRING", {"default": "body"}), "max_target": ("INT", {"default": 0, "min": 0, "max": 500000})}}

    RETURN_TYPES = ("MESH", "MESH")
    RETURN_NAMES = ("dense_mesh", "optimized_mesh")
    FUNCTION = "execute"
    CATEGORY = "Stack3D/geometry"

    def execute(self, mesh, backend, resolution, target, report_name, max_target=0):
        if not re.fullmatch(r"[a-z]{2,20}", report_name):
            raise ValueError("Invalid mesh evidence name")
        if backend not in {"cumesh", "cgal"} or resolution not in {256, 512, 1024, 2048} or not 100 <= target <= 500000:
            raise ValueError("Unsupported mesh settings")
        maximum = max_target or target
        if type(target) is not int or type(maximum) is not int or not target <= maximum <= 500000 or (backend != "cumesh" and maximum != target):
            raise ValueError("Invalid adaptive triangle budget")
        v, f = arrays(mesh)
        vn, center, extent = normalize(v)
        start = time.perf_counter()
        if backend == "cumesh":
            high, low, selected, attempts = cumesh_route(vn, f, resolution, target, maximum)
        else:
            high, low = cgal_route(vn, f, target)
            selected = measure_candidate(high, low, target, surface=False)
            attempts = [selected]
        for a, b in (high, low):
            if not len(a) or not len(b) or not np.isfinite(a).all() or b.min() < 0 or b.max() >= len(a):
                raise RuntimeError("Remesher returned invalid geometry")
        if len(low[1]) > selected["budget"]:
            raise RuntimeError(f"Triangle budget exceeded: {len(low[1])} > {selected['budget']}")
        report = {"backend": backend, "target_triangles": target, "max_triangle_budget": maximum, "effective_triangle_budget": selected["budget"], "input_triangles": len(f), "dense_triangles": len(high[1]), "seconds": time.perf_counter() - start, **selected, "budget_trials": attempts, "quality_status": "severe" if severe(selected) else "measured" if measured(selected) else "not_assessed", "requires_visual_review": True, "resolution": resolution if backend == "cumesh" else None, "alpha": .004 if backend == "cgal" else None, "offset": .0007 if backend == "cgal" else None}
        folder = Path(os.environ["STACK3D_REMESH_LOG_DIR"])
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / (report_name + ".json")
        path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print("[Stack3D remesh]", json.dumps(report), flush=True)
        def output(pair):
            a, b = pair
            return type(mesh)(vertices=torch.as_tensor(a * extent + center, dtype=torch.float32).unsqueeze(0), faces=torch.as_tensor(b, dtype=torch.int32).unsqueeze(0))
        return output(high), output(low)


class Stack3DBakedFile:
    """Adapt the pinned Bake Forger's legacy wrapper without changing GLB bytes."""

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"file": ("FILE_3D_GLB",)}}

    RETURN_TYPES = ("FILE_3D_GLB",)
    RETURN_NAMES = ("glb",)
    FUNCTION = "execute"
    CATEGORY = "Stack3D/geometry"

    def execute(self, file):
        from io import BytesIO
        from comfy_api.latest._util.geometry_types import File3D
        if isinstance(file, File3D):
            return (file,)
        content = file.get_bytes()
        if not isinstance(content, bytes) or content[:4] != b"glTF":
            raise ValueError("Bake Forger did not return a valid GLB stream")
        return (File3D(BytesIO(content), "glb"),)


NODE_CLASS_MAPPINGS = {"Stack3DRemesh": Stack3DRemesh, "Stack3DBakedFile": Stack3DBakedFile}
NODE_DISPLAY_NAME_MAPPINGS = {"Stack3DRemesh": "Stack3D detail-preserving remesh", "Stack3DBakedFile": "Stack3D lossless GLB bridge"}
