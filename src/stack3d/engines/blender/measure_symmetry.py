"""Read-only, deterministic surface reflection measurement in Blender world coordinates."""
import bisect
import hashlib
import json
import math
import runpy
from pathlib import Path
import sys

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

# Blender owns its Python/NumPy runtime. Load only the lightweight protocol
# constants; never prepend the host venv's site-packages to Blender's sys.path.
protocol = runpy.run_path(str(Path(__file__).resolve().parents[2] / "quality/symmetry_spec.py"))
METHOD, SAMPLES = protocol["METHOD"], protocol["SAMPLES"]


def surface(asset):
    """Import the asset's rest base surfaces, rather than a sampled animation pose."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(asset), merge_vertices=False)
    for obj in bpy.context.scene.objects:
        if obj.animation_data:
            obj.animation_data_clear()
        if obj.type == "ARMATURE":
            obj.data.pose_position = "REST"
    bpy.context.view_layer.update()
    # Blender's glTF importer creates custom bone widgets in the scene.
    # They are not delivered GLB geometry.
    widgets = {bone.custom_shape for obj in bpy.context.scene.objects if obj.type == "ARMATURE"
               for bone in obj.pose.bones if bone.custom_shape is not None}
    vertices, triangles = [], []
    for obj in bpy.context.scene.objects:
        if obj.type != "MESH" or obj in widgets:
            continue
        mesh = obj.data
        mesh.calc_loop_triangles()
        offset = len(vertices)
        vertices.extend(obj.matrix_world @ v.co for v in mesh.vertices)
        triangles.extend(tuple(offset + i for i in tri.vertices) for tri in mesh.loop_triangles)
    if not vertices or not triangles or not all(math.isfinite(x) for v in vertices for x in v):
        raise ValueError("Empty or invalid surface")
    return vertices, triangles


def measure(vertices, triangles, spec):
    axis = "XYZ".index(spec["axis"])
    plane = spec["plane_offset"]
    # Zero-area triangles have no surface and should neither receive samples
    # nor serve as nearest-surface matches. Keep the original triangle count
    # for the independent GLB-count check, and report omitted degenerates.
    valid, cumulative, used = [], [], set()
    total = 0.0
    for indices in triangles:
        a, b, c = (vertices[i] for i in indices)
        area = (b-a).cross(c-a).length * 0.5
        if not math.isfinite(area):
            raise ValueError("Nonfinite surface area")
        if area == 0:
            continue
        valid.append(indices)
        used.update(indices)
        total += area
        cumulative.append(total)
    if not valid or not math.isfinite(total) or total <= 0:
        raise ValueError("No nondegenerate surface area")
    bounds = [Vector([f(vertices[j][i] for j in used) for i in range(3)]) for f in (min, max)]
    extent = (bounds[1] - bounds[0]).length
    if not math.isfinite(extent) or extent <= 0:
        raise ValueError("Degenerate surface extent")
    tolerance = extent * spec["max_distance_ratio"]
    tree = BVHTree.FromPolygons(vertices, valid, all_triangles=True)
    sides = {"negative": [0, 0], "positive": [0, 0], "plane": [0, 0]}
    distances = []
    eps = extent * 1e-9
    for i in range(SAMPLES):
        index = bisect.bisect_left(cumulative, total * ((i+0.5)/SAMPLES))
        a, b, c = (vertices[j] for j in valid[index])
        # Low-discrepancy barycentric samples, uniform in triangle area.
        u = math.sqrt(((i+0.5)*0.7548776662466927) % 1)
        v = ((i+0.5)*0.5698402909980532) % 1
        point = (1-u)*a + u*(1-v)*b + u*v*c
        side = "plane" if abs(point[axis]-plane) <= eps else "negative" if point[axis] < plane else "positive"
        reflected = point.copy()
        reflected[axis] = 2*plane-point[axis]
        _, _, _, distance = tree.find_nearest(reflected)
        if distance is None or not math.isfinite(distance):
            raise ValueError("No matching surface available")
        sides[side][0] += 1
        sides[side][1] += int(distance <= tolerance)
        distances.append(distance / extent)
    # A wholly planar model lying on the symmetry plane is trivially symmetric;
    # if one actual half is missing, its coverage is zero, not vacuous success.
    planar = not sides["negative"][0] and not sides["positive"][0]
    def coverage(side):
        observed, matched = sides[side]
        return matched / observed if observed else 1.0 if planar else 0.0
    distances.sort()
    return dict(method=METHOD, status="measured", spec=spec,
                coordinates="Blender world; rest base geometry; sampled surface, not topology, weights or textures",
                samples=SAMPLES, triangles=len(triangles), degenerate_triangles=len(triangles)-len(valid),
                bounds=[list(x) for x in bounds],
                extent=extent, absolute_tolerance=tolerance,
                negative_coverage=coverage("negative"), positive_coverage=coverage("positive"),
                sample_counts={k: v[0] for k,v in sides.items()},
                p95_distance_ratio=distances[math.ceil(0.95*len(distances))-1],
                max_distance_ratio=max(distances))


def main():
    asset, specification, output = map(Path, sys.argv[sys.argv.index("--")+1:])
    spec = json.loads(specification.read_text(encoding="utf-8-sig"))
    try:
        with asset.open("rb") as stream:
            asset_sha = hashlib.file_digest(stream, "sha256").hexdigest()
        result = measure(*surface(asset), spec)
        result["asset_sha256"] = asset_sha
    except (ValueError, RuntimeError, OSError, TypeError, KeyError) as exc:
        result = dict(method=METHOD, status="unverified", spec=spec, reason=str(exc)[:500])
    output.write_text(json.dumps(result, indent=2, allow_nan=False)+"\n", encoding="utf-8")


if __name__ == "__main__":
    main()
