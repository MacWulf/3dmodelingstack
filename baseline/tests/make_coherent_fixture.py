import bpy,sys,math
from mathutils import Quaternion
out=sys.argv[sys.argv.index('--')+1]
bpy.ops.wm.read_factory_settings(use_empty=True)
sc=bpy.context.scene
rig=bpy.data.objects.new('TestRig',bpy.data.armatures.new('Fixture'))
sc.collection.objects.link(rig)
bpy.context.view_layer.objects.active=rig
rig.select_set(True)
bpy.ops.object.mode_set(mode='EDIT')
j=rig.data.edit_bones.new('Joint')
j.head=(0,0,0);j.tail=(0,0,1)
bpy.ops.object.mode_set(mode='OBJECT')
bpy.ops.mesh.primitive_cube_add(size=1)
mesh=bpy.context.object; mesh.parent=rig
mesh.vertex_groups.new(name='Joint').add(list(range(len(mesh.data.vertices))),1,'REPLACE')
m=mesh.modifiers.new('Rig','ARMATURE');m.object=rig
mat=bpy.data.materials.new('TestMaterial'); mat.use_nodes=True
tex=mat.node_tree.nodes.new('ShaderNodeTexImage'); tex.image=bpy.data.images.new('FixturePixel',width=2,height=2); tex.image.pack()
mat.node_tree.links.new(tex.outputs['Color'],mat.node_tree.nodes.get('Principled BSDF').inputs['Base Color'])
mesh.data.materials.append(mat)
bone=rig.pose.bones['Joint'];bone.rotation_mode='QUATERNION'
sc.render.fps=24
for frame,theta in ((0,0),(24,90),(48,180)):
 bone.rotation_quaternion=Quaternion((1,0,0),math.radians(theta))
 bone.keyframe_insert('rotation_quaternion',frame=frame)
rig.animation_data.action.name='FixtureWalk'
sc.frame_start=0;sc.frame_end=48
bpy.ops.export_scene.gltf(filepath=out,export_format='GLB',export_animations=True)
