import os,sys,math,json
from pathlib import Path
import bpy
import numpy as np
from mathutils import Vector
root=Path(__file__).parent
sys.path.insert(0, os.environ.get('POSE_SHAPE_KEYS_ADDON_PATH', str(root/'scripts-blender/addons')))
import pose_shape_keys as psk
# Reuse only the common input fixture and its authored reference, not the previous correction code.
fixture=(root/'fixture.py').read_text(encoding='utf-8')
exec(fixture)
psk.register()
results={}
sc.frame_start=1; sc.frame_end=25; sc.render.fps=24
def select(o):
    bpy.ops.object.select_all(action='DESELECT')
    bpy.context.view_layer.objects.active=o
    o.select_set(True)
def armature(name,bones,segments=1):
    a=bpy.data.armatures.new(name);r=bpy.data.objects.new(name,a);sc.collection.objects.link(r)
    select(r);bpy.ops.object.mode_set(mode='EDIT')
    for n,z0,z1,p in bones:
        b=a.edit_bones.new(n);b.head=(0,0,z0);b.tail=(0,0,z1)
        if p:b.parent=a.edit_bones[p]
        b.bbone_segments=segments
    bpy.ops.object.mode_set(mode='OBJECT');return r
def link(o,r):
    o.parent=r
    m=o.modifiers.new('Armature','ARMATURE');m.object=r
    return m
def native(o):
    bpy.context.view_layer.update()
    ev=o.evaluated_get(bpy.context.evaluated_depsgraph_get()); return np.array([v.co[:] for v in ev.data.vertices])
def width(a):
    mid=rings//2*sides
    return np.linalg.norm(a[mid]-a[mid+sides//2])/(2*radius)
def exports(obj,arm,name):
    select(arm);obj.select_set(True)
    bpy.ops.export_scene.gltf(filepath=str(out/(name+'.glb')),export_format='GLB',use_selection=True,
        export_animations=True,export_animation_mode='SCENE',export_force_sampling=True)
def mat(name,color):
    m=bpy.data.materials.new(name);m.diffuse_color=(*color,1)
    m.use_nodes=True; m.node_tree.nodes.get('Principled BSDF').inputs['Base Color'].default_value=(*color,1)
    m.node_tree.nodes.get('Principled BSDF').inputs['Roughness'].default_value=.88
    return m
def shadow_sample(coords,idx=np.linspace(0,rings*sides-1,31).astype(int)):
    return coords[idx].tolist()
obj=mesh_object(geo(0,False));obj.name='Elbow'
rig=armature('Elbow rig',[('upper',-.91,0,None),('fore',0,.91,'upper')]); md=link(obj,rig)
m=mat('Fabric',(.08,.27,.39));obj.data.materials.append(m)
for name in ['upper','fore']:obj.vertex_groups.new(name=name)
for i,s in enumerate(ss):
    w=smooth((s+.22)/.44); ids=list(range(i*sides,(i+1)*sides))
    obj.vertex_groups['upper'].add(ids,1-w,'REPLACE')
    obj.vertex_groups['fore'].add(ids,w,'REPLACE')
fore=rig.pose.bones['fore'];fore.rotation_mode='XYZ'
for f,deg in [(1,0),(10,45),(19,90),(25,120)]:
    fore.rotation_euler.z=-math.radians(deg);fore.keyframe_insert('rotation_euler',frame=f)
sc.frame_set(19);select(obj)
elbow_raw=native(obj)
obj.shape_key_add(name='Basis')
sk=obj.shape_key_add(name='Elbow correct 90')
p=obj.data.pose_keys.add();p.name='Elbow at 90';p.frame=19;p.action=rig.animation_data.action
p.target_shapes.add().name=sk.name
print('SAVE',bpy.ops.object.posekey_save())
assert p.storage_object
target=p.storage_object.data.shape_keys.key_blocks['Morph Target']
# Known posed geometry stands in for the artist's sculpt; add-on transfers it.
for i,s in enumerate(ss):
    for j,a in enumerate(aa):target.data[i*sides+j].co=round_pose(s,radius*math.cos(a),radius*math.sin(a),math.pi/2)
p.storage_object.data.update()
assert bpy.ops.object.posekey_push()=={'FINISHED'}
sk.value=1;sk.id_data.update_tag()
elbow_correct=native(obj)
expected=np.array([v.co[:] for v in target.data])
delta=float(abs(elbow_correct-expected).max())
assert delta<1e-4,delta
fc=sk.driver_add('value');dv=fc.driver;dv.type='SCRIPTED';v=dv.variables.new();v.name='a';v.type='TRANSFORMS'
t=v.targets[0];t.id=rig;t.bone_target='fore';t.transform_type='ROT_Z';t.transform_space='LOCAL_SPACE'
dv.expression='min(1.0, max(0.0, -a/1.57079632679))'
results['elbow']={'raw_width':width(elbow_raw),'correct_width':width(elbow_correct),'target_max_component_error':delta}
samples={}
for f in [1,10,14,19,25]:
    sc.frame_set(f);v=native(obj);samples[str(f)]={'weight':sk.value,'width':width(v),'coords':shadow_sample(v)}
results['elbow']['samples']=samples
exports(obj,rig,'elbow')
p.storage_object.hide_render=True
tube=mesh_object(geo(0,False));tube.name='Foam tube';tube.data.materials.append(mat('Foam',(.44,.19,.075)))
tube_rig=armature('Tube rig',[('bow',-.91,.91,None)],16);tube_md=link(tube,tube_rig)
tube.vertex_groups.new(name='bow').add(list(range(rings*sides)),1.,'REPLACE')
bow=tube_rig.pose.bones['bow']
for f,offset,length_scale in [(1,0,1.0),(19,.62,.85),(25,0,1.0)]:
    bow.scale.y=length_scale;bow.keyframe_insert('scale',frame=f)
    bow.bbone_curveinx=offset;bow.bbone_curveoutx=offset
    bow.keyframe_insert('bbone_curveinx',frame=f);bow.keyframe_insert('bbone_curveoutx',frame=f)
sc.frame_set(19);tube_bb=native(tube)
def centers(v):return v.reshape(rings,sides,3).mean(1)
base_chord=centers(tube_bb); mid_offset=float(abs(base_chord[rings//2,0]))
tube_rig.data.bones['bow'].bbone_segments=1
tube_one=native(tube)
tube_rig.data.bones['bow'].bbone_segments=16
assert mid_offset>.2 and abs(centers(tube_one)[rings//2,0])<1e-5
results['tube']={'bbone_midpoint_x':mid_offset,'single_bone_midpoint_x':float(centers(tube_one)[rings//2,0]),'diameter_width':width(tube_bb),'centerline_length_ratio':float(np.linalg.norm(np.diff(base_chord,axis=0),axis=1).sum()/1.82)}
exports(tube,tube_rig,'tube-direct')
# Stock Apply as Shape Key on a copy, preserving the original native tube rig.
baked=tube.copy();baked.data=tube.data.copy();sc.collection.objects.link(baked);baked.name='Tube baked with stock Blender'
select(baked)
keyframes=[1,4,7,10,13,16,19,20,21,22,23,24,25]
for f in keyframes[1:-1]:
    sc.frame_set(f);native(baked)
    assert bpy.ops.object.modifier_apply_as_shapekey(keep_modifier=True,modifier='Armature')=={'FINISHED'}
    key=baked.data.shape_keys.key_blocks[-1];key.name=f'At frame {f}';key.value=0.
baked.modifiers.clear()
samples={}
for f in range(1,26):
    lo,hi=next((x for x in zip(keyframes,keyframes[1:]) if x[0]<=f<=x[1]))
    for key in list(baked.data.shape_keys.key_blocks)[1:]:
        when=int(key.name.split()[-1]);key.value=((hi-f)/(hi-lo) if when==lo else (f-lo)/(hi-lo) if when==hi else 0)
        key.keyframe_insert('value',frame=f)
    sc.frame_set(f)
    src=native(tube);v=native(baked)
    samples[str(f)]={'error':float(np.linalg.norm(v-src,axis=1).max()),'coords':shadow_sample(v)}
results['tube']['baked_max_error']=max(s['error'] for s in samples.values())
assert results['tube']['baked_max_error'] < 0.01
results['tube']['baked_samples']=samples
exports(baked,tube_rig,'tube-baked')
# Static Blender previews with shared camera and lights per pair.
def make_cam():
    bpy.ops.object.camera_add(location=(0,-6,0));cam=bpy.context.object;cam.rotation_euler=(Vector((0,0,0))-cam.location).to_track_quat('-Z','Y').to_euler()
    cam.data.type='ORTHO';cam.data.ortho_scale=2.38;sc.camera=cam
    for pos,power,size in [((-2,-4,3),370,4),((2,-3,-1),140,3)]:
        bpy.ops.object.light_add(type='AREA',location=pos);o=bpy.context.object;o.data.energy=power;o.data.shape='DISK';o.data.size=size
        o.rotation_euler=(-o.location).to_track_quat('-Z','Y').to_euler()
    sc.world=bpy.data.worlds.new('World'); sc.world.use_nodes=True;sc.world.node_tree.nodes['Background'].inputs[0].default_value=(.24,.24,.24,1)
    sc.render.engine='CYCLES';sc.cycles.samples=10;sc.cycles.use_denoising=False
    sc.render.resolution_x=360;sc.render.resolution_y=360;sc.render.resolution_percentage=100
def mesh_vis(name,v,matl):
    o=mesh_object([tuple(q) for q in v]);o.name=name;o.data.materials.append(matl);return o
make_cam()
obj.hide_render=tube.hide_render=baked.hide_render=True
for name,verts,material in [('elbow-raw',elbow_raw,m),('elbow-addon',elbow_correct,m),('tube-one',tube_one,tube.data.materials[0]),('tube-bendy',tube_bb,tube.data.materials[0])]:
    preview=mesh_vis(name,verts,material)
    sc.render.filepath=str(out/(name+'.png'));bpy.ops.render.render(write_still=True)
    bpy.data.objects.remove(preview,do_unlink=True)
# Native Blender material nodes: an additional shading-only option.
wrinkled=m.copy();wrinkled.name='Optional folds - Blender nodes'
nt=wrinkled.node_tree
nodes=nt.nodes;links=nt.links
def math_node(op,a,b):
    n=nodes.new('ShaderNodeMath');n.operation=op
    for i,val in enumerate((a,b)):
        if isinstance(val,(float,int)):n.inputs[i].default_value=val
        else:links.new(val,n.inputs[i])
    return n.outputs[0]
uv=nodes.new('ShaderNodeTexCoord').outputs['UV'];sep=nodes.new('ShaderNodeSeparateXYZ');links.new(uv,sep.inputs[0])
x,y=sep.outputs[:2]
v_mask=math_node('MAXIMUM',0.,math_node('SUBTRACT',1.,math_node('MULTIPLY',7.,math_node('ABSOLUTE',math_node('SUBTRACT',y,.5),0.))))
u_mask=math_node('MAXIMUM',0.,math_node('SUBTRACT',1.,math_node('MULTIPLY',7.,math_node('MINIMUM',x,math_node('SUBTRACT',1.,x)))))
phase=math_node('ADD',math_node('MULTIPLY',y,205.),math_node('MULTIPLY',math_node('SINE',math_node('MULTIPLY',x,math.tau),0.),1.8))
bump=nodes.new('ShaderNodeBump');bump.inputs['Distance'].default_value=.009
links.new(math_node('MULTIPLY',math_node('MULTIPLY',v_mask,u_mask),math_node('SINE',phase,0.)),bump.inputs['Height'])
links.new(bump.outputs['Normal'],nodes.get('Principled BSDF').inputs['Normal'])
f=bump.inputs['Strength'].driver_add('default_value'); drv=f.driver; v=drv.variables.new();v.name='a';v.type='TRANSFORMS'
t=v.targets[0];t.id=rig;t.bone_target='fore';t.transform_type='ROT_Z';t.transform_space='LOCAL_SPACE'
drv.expression='0.85*min(1.0, max(0.0, (-a-0.35)/1.22))'
sc.frame_set(19)
preview=mesh_vis('Shaded elbow',elbow_correct,wrinkled)
sc.render.filepath=str(out/'elbow-native-folds.png');bpy.ops.render.render(write_still=True)
bpy.data.objects.remove(preview,do_unlink=True)
obj.data.materials.append(wrinkled)
for poly in obj.data.polygons:poly.material_index=1
obj.hide_render=tube.hide_render=False
rig.location.x=-1.05
tube_rig.location.x=1.15
p.storage_object.hide_set(True)
baked.hide_set(True)
select(obj)
sc.frame_set(19)
(out/'report.json').write_text(json.dumps(results,indent=2))
bpy.ops.wm.save_as_mainfile(filepath=str(out/'Hajlatok-Blender.blend'))
