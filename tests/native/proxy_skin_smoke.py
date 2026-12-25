"""Blender-run native smoke; no third-party assets or generated files committed.

blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
    --python tests/native/proxy_skin_smoke.py -- <empty output directory>
"""
import math
import runpy
import sys
from pathlib import Path

import bpy
import numpy as np

work = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
work.mkdir(parents=True, exist_ok=True)
backend = Path(__file__).resolve().parents[2] / "src/stack3d/engines/blender/proxy_skin.py"
source, result = work / "source.glb", work / "proxy.glb"
bpy.ops.wm.read_factory_settings(use_empty=True)
# Organic shape with a completely different 3-joint chain; no humanoid or animal template.
bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16)
mesh = bpy.context.object
mesh.scale = (1.5, 0.3, 0.3)
bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
bpy.ops.object.armature_add(enter_editmode=True)
arm = bpy.context.object
bones = arm.data.edit_bones
root = bones[0]
root.name = "base"
root.head, root.tail = (-1.1, 0, 0), (-0.35, 0, 0)
mid = bones.new("hinge1")
mid.head, mid.tail = root.tail, (0.4, 0, 0)
mid.parent = root
tip = bones.new("hinge2")
tip.head, tip.tail = mid.tail, (1.1, 0, 0)
tip.parent = mid
bpy.ops.object.mode_set(mode="OBJECT")
groups = [mesh.vertex_groups.new(name=n) for n in ("base", "hinge1", "hinge2")]
for v in mesh.data.vertices:
    # All three joints genuinely deform the source, with purposely abrupt weights.
    groups[0 if v.co.x < -0.35 else 1 if v.co.x < 0.4 else 2].add([v.index], 1, "REPLACE")
mod = mesh.modifiers.new("Rig", "ARMATURE")
mod.object = arm
mesh.parent = arm
bpy.ops.export_scene.gltf(filepath=str(source), export_format="GLB", export_animations=False)
sys.argv = ["proxy_skin.py", "--", str(source), str(result), "0.009"]
runpy.run_path(str(backend), run_name="__main__")
assert result.is_file()
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=str(result))
arm = next(o for o in bpy.context.scene.objects if o.type == "ARMATURE")
mesh = next(o for o in bpy.context.scene.objects if o.type == "MESH" and any(m.type == "ARMATURE" for m in o.modifiers))
assert set(arm.data.bones.keys()) == {"base", "hinge1", "hinge2"}
assert all(abs(sum(g.weight for g in v.groups) - 1) < 1e-5 for v in mesh.data.vertices)
assert all(len([g for g in v.groups if g.weight > 1e-8]) <= 4 for v in mesh.data.vertices)
assert any(len([g for g in v.groups if g.weight > 1e-4]) > 1 for v in mesh.data.vertices)
def positions():
    ev = mesh.evaluated_get(bpy.context.evaluated_depsgraph_get())
    proxy = ev.to_mesh()
    p = np.array([v.co[:] for v in proxy.vertices])
    ev.to_mesh_clear()
    return p
before = positions()
arm.pose.bones["hinge1"].rotation_mode = "XYZ"
arm.pose.bones["hinge1"].rotation_euler.z = math.pi / 6
bpy.context.view_layer.update()
after = positions()
assert np.max(np.linalg.norm(after - before, axis=1)) > 0.1
print("PROXY_SKIN_NATIVE_PASS")
