"""Review a separately named garment on an animated GLB. Never alter the input asset."""

import json
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np

source, settings_file, folder = map(Path, sys.argv[sys.argv.index("--") + 1 :])
settings = json.loads(settings_file.read_text(encoding="utf-8-sig"))
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
bpy.ops.import_scene.gltf(filepath=str(source), merge_vertices=True)
(rig,) = [o for o in sc.objects if o.type == "ARMATURE"]
start, end = map(int, rig.animation_data.action.frame_range)
if not 1 <= end - start <= 600:
    raise ValueError("Select a short review clip (2 to 601 frames)")
sc.frame_start = start
sc.frame_end = end
sc.frame_set(start)


def resolve(name):
    by_data = [
        o for o in sc.objects if o.type == "MESH" and o.data.name == "Stack3D__" + name
    ]
    if len(by_data) == 1:
        return by_data[0]
    node = sc.objects[name]
    if node.type == "MESH":
        return node
    children = [o for o in node.children_recursive if o.type == "MESH"]
    if len(children) != 1:
        children = [
            o
            for o in sc.objects
            if o.type == "MESH"
            and o.name.startswith("Stack3D__" + name)
            and o.data.shape_keys
        ]
    if len(children) != 1:
        raise ValueError(
            f"{name} must identify exactly one mesh. Available meshes: {[o.name for o in sc.objects if o.type == 'MESH']}"
        )
    return children[0]


cloth = resolve(settings["garment"])
body = resolve(settings["collider"])
if cloth == body or any(o.type != "MESH" for o in (cloth, body)):
    raise ValueError("Select separate garment and body mesh names")
if len(cloth.data.vertices) > 15000:
    raise ValueError("Use a lower resolution garment")


def evaluated(obj):
    m = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    v = np.empty(3 * len(m.data.vertices), dtype=np.float32)
    m.data.vertices.foreach_get("co", v)
    xf = np.asarray(m.matrix_world)
    return v.reshape(-1, 3) @ xf[:3, :3].T + xf[:3, 3]


if cloth.data.shape_keys:
    raise ValueError("Use a separate garment without morphs")
# glTF splits vertices along UV and normal seams. Stitch coincident points on
# the simulation copy only. UVs stay on face corners.
bm = bmesh.new()
bm.from_mesh(cloth.data)
bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=1e-6)
bm.to_mesh(cloth.data)
bm.free()
cloth.data.update()
bpy.context.view_layer.update()
z = evaluated(cloth)[:, 2]
band = float(settings["pin_top_fraction"])
distance = float(settings["gap"])
if not 0 < band < 0.5 or not 0.00001 <= distance <= 0.05:
    raise ValueError("Use a top band below 50% and contact gap 0.00001 to 0.05")
pins = np.where(z >= z.max() - np.ptp(z) * band)[0].tolist()
hem = np.where(z <= z.min() + np.ptp(z) * 0.1)[0].tolist()
if len(pins) < 2 or not hem or set(pins) & set(hem):
    raise ValueError("Invalid waist or hem grouping")
group = cloth.vertex_groups.new(name="Waist pins")
group.add(pins, 1.0, "REPLACE")
# Store only a small sample of the skinned control, then play the solver sequentially.
samples = set(np.linspace(start, end, min(end - start + 1, 33), dtype=int).tolist())
control = {}
for f in sorted(samples):
    sc.frame_set(f)
    control[f] = evaluated(cloth)[pins + hem]
sc.frame_set(start)
body.modifiers.new("Body contact", "COLLISION")
body.collision.thickness_outer = distance
mod = cloth.modifiers.new("Secondary cloth", "CLOTH")
mod.settings.quality = 6
mod.settings.vertex_group_mass = group.name
mod.settings.pin_stiffness = 1
mod.collision_settings.use_collision = True
mod.collision_settings.distance_min = distance
mod.collision_settings.collision_quality = 4
mod.point_cache.frame_start = start
mod.point_cache.frame_end = end
bpy.ops.file.pack_all()
bpy.ops.wm.save_as_mainfile(filepath=str(folder / "cloth.blend"))
rows = []
for f in range(start, end + 1):
    sc.frame_set(f)
    v = evaluated(cloth)
    if not np.isfinite(v).all():
        raise ValueError("Non-finite simulation")
    if f in samples:
        diff = np.linalg.norm(v[pins + hem] - control[f], axis=1)
        rows.append(
            {
                "frame": f,
                "pin_delta": float(diff[: len(pins)].max()),
                "hem_delta": float(diff[len(pins) :].max()),
            }
        )
report = {
    "frames": end - start + 1,
    "samples": rows,
    "pins": len(pins),
    "hem": len(hem),
    "peak_hem_delta": max(r["hem_delta"] for r in rows),
    "peak_pin_delta": max(r["pin_delta"] for r in rows),
    "review": "Blender scene only. Replay sequentially from start. Check collisions, fit, stiffness and settling visually. No baked cache or GLB physics.",
}
(folder / "simulation.json").write_text(json.dumps(report, indent=2, allow_nan=False))
