"""Check the evaluated exported mesh, including accessories, at 33 sample times."""

import json
import sys
from pathlib import Path

import bpy
import numpy as np

source, result = sys.argv[sys.argv.index("--") + 1 :]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=source, merge_vertices=True)
scene = bpy.context.scene
(rig,) = [o for o in scene.objects if o.type == "ARMATURE"]
start, end = rig.animation_data.action.frame_range
times = np.linspace(start, end, 33)
report = {
    "samples": len(times),
    "meshes": {},
    "warnings": [],
    "units": "Blender world units",
}


def world(o):
    x = np.empty(3 * len(o.data.vertices), dtype=np.float32)
    o.data.vertices.foreach_get("co", x)
    m = np.asarray(o.matrix_world)
    return x.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]


helpers={b.custom_shape for b in rig.pose.bones if b.custom_shape}
for o in scene.objects:
    if o.type != "MESH" or o in helpers:
        continue
    groups = {g.index for g in o.vertex_groups if g.name in rig.data.bones}
    missing = sum(
        not any(x.group in groups and x.weight > 0 for x in v.groups)
        for v in o.data.vertices
    )
    p = world(o)
    pairs = np.array([list(e.vertices) for e in o.data.edges], dtype=int).reshape(-1, 2)
    a, b = pairs.T
    rest = np.linalg.norm(p[a] - p[b], axis=1)
    keep = rest > max(1e-8, np.ptp(p, axis=0).max() * 0.002)
    a, b, rest = a[keep], b[keep], rest[keep]
    peaks = np.zeros(len(a))
    first = None
    max_motion = 0.0
    height = max(float(np.ptp(p[:, 2])), 1e-8)
    for t in times:
        scene.frame_set(int(t), subframe=float(t % 1))
        v = world(o.evaluated_get(bpy.context.evaluated_depsgraph_get()))
        if v.shape != p.shape or not np.isfinite(v).all():
            raise ValueError("Invalid evaluated geometry")
        if first is None:
            first = v
        max_motion = max(max_motion, float(np.linalg.norm(v - first, axis=1).max()))
        peaks = np.maximum(peaks, np.linalg.norm(v[a] - v[b], axis=1) / rest)
    stretched = int((peaks > 2).sum())
    report["meshes"][o.name] = {
        "unweighted": missing,
        "edges_above_2x": stretched,
        "max_stretch": float(peaks.max(initial=0)),
        "peak_motion_by_height": max_motion / height,
        "endpoint_distance": float(np.linalg.norm(v - first, axis=1).max()),
    }
    if missing or stretched:
        report["warnings"].append(o.name)
if not report["meshes"]:
    raise ValueError("No character meshes")
Path(result).write_text(json.dumps(report, indent=2, allow_nan=False))
