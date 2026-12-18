"""A simple animated, weighted test mesh. Not a character-quality model."""
import sys
import bpy
import math
from pathlib import Path
out=Path(sys.argv[sys.argv.index("--")+1])
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.mesh.primitive_cube_add(size=1,location=(0,0,.5))
mesh=bpy.context.object
mesh.name="Animated block"
bpy.ops.object.transform_apply(location=True,rotation=False,scale=True)
bpy.ops.object.armature_add(enter_editmode=True,location=(0,0,0))
rig=bpy.context.object
bone=rig.data.edit_bones[0];bone.name="root";bone.head=(0,0,0);bone.tail=(0,0,1)
bpy.ops.object.mode_set(mode="OBJECT")
group=mesh.vertex_groups.new(name="root");group.add(list(range(len(mesh.data.vertices))),1,"REPLACE")
mod=mesh.modifiers.new("Rig","ARMATURE");mod.object=rig
mesh.parent=rig
pose=rig.pose.bones["root"];pose.rotation_mode="XYZ"
for frame,angle in [(1,0),(49,math.pi/12),(97,0)]:
    pose.rotation_euler=(0,angle,0);pose.keyframe_insert(data_path="rotation_euler",frame=frame)
rig.animation_data.action.name="Idle"
bpy.context.scene.frame_start=1;bpy.context.scene.frame_end=97
bpy.context.scene.frame_set(1)
bpy.ops.export_scene.gltf(filepath=str(out),export_format="GLB",export_animations=True)
