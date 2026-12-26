"""Small synthetic asset for native requirements checks (not a production character)."""
import math
from pathlib import Path
import sys

import bpy

out = Path(sys.argv[sys.argv.index("--") + 1])
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, .5))
mesh = bpy.context.object
mesh.name = "Symmetric block"
bpy.ops.object.transform_apply(location=True, rotation=False, scale=True)
material = bpy.data.materials.new("Paint")
material.use_nodes = True
nodes = material.node_tree.nodes
image = bpy.data.images.new("Color", width=16, height=16)
image.generated_color = (.3, .6, .8, 1)
image.pack()
tex = nodes.new("ShaderNodeTexImage")
tex.image = image
material.node_tree.links.new(tex.outputs["Color"], nodes.get("Principled BSDF").inputs["Base Color"])
mesh.data.materials.append(material)
bpy.ops.object.armature_add(enter_editmode=True)
rig = bpy.context.object
bone = rig.data.edit_bones[0]
bone.name = "root"
bone.head, bone.tail = (0, 0, 0), (0, 0, 1)
bpy.ops.object.mode_set(mode="OBJECT")
mesh.vertex_groups.new(name="root").add(list(range(len(mesh.data.vertices))), 1, "REPLACE")
mesh.modifiers.new("Rig", "ARMATURE").object = rig
mesh.parent = rig
pose = rig.pose.bones["root"]
pose.rotation_mode = "XYZ"
for frame, angle in [(1, 0), (25, math.pi / 4)]:
    pose.rotation_euler = (0, angle, 0)
    pose.keyframe_insert(data_path="rotation_euler", frame=frame)
rig.animation_data.action.name = "Turn"
bpy.context.scene.frame_start, bpy.context.scene.frame_end = 1, 25
bpy.context.scene.frame_set(1)
bpy.ops.export_scene.gltf(filepath=str(out / "symmetric.glb"), export_format="GLB")
# Actual asymmetry, not a change to topology alone.
for vertex in mesh.data.vertices:
    if vertex.co.x > 0:
        vertex.co.x += .3
bpy.ops.export_scene.gltf(filepath=str(out / "asymmetric.glb"), export_format="GLB")

# Exercise the exact Blender surface function on mixed valid and degenerate
# geometry independently of exporter cleaning/triangulation.
import runpy
from mathutils import Vector
measurement = runpy.run_path(str(Path(__file__).resolve().parents[2] / "src/stack3d/engines/blender/measure_symmetry.py"))["measure"]
points = [Vector(v) for v in [(-1,0,0), (1,0,0), (0,1,0), (10,0,0)]]
spec = {"axis":"X", "plane_offset":0, "max_distance_ratio":.005, "min_coverage":.98}
result = measurement(points, [(0,1,2), (1,3,3)], spec)
assert result["triangles"] == 2 and result["degenerate_triangles"] == 1
assert result["negative_coverage"] == result["positive_coverage"] == 1
assert result["bounds"][1][0] == 1, result
try:
    measurement(points, [(1,3,3)], spec)
except ValueError:
    pass
else:
    raise AssertionError("all-degenerate surface accepted")
print("PASS: zero-area triangles excluded, empty surface rejected")
