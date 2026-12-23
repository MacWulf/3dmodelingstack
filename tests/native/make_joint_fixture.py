"""Synthetic skinned intersection fixture; assets are generated on demand."""
import bpy,json,struct,sys
from pathlib import Path
out=Path(sys.argv[-1]);out.mkdir(parents=True,exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
sc=bpy.context.scene
d=bpy.data.armatures.new('Rig')
rig=bpy.data.objects.new('Rig',d);sc.collection.objects.link(rig)
bpy.context.view_layer.objects.active=rig;rig.select_set(True)
bpy.ops.object.mode_set(mode='EDIT')
b=d.edit_bones.new('Joint');b.head=(0,0,0);b.tail=(0,.2,0)
bpy.ops.object.mode_set(mode='OBJECT')
bp=rig.pose.bones['Joint'];bp.rotation_mode='XYZ'
for f,ang in [(1,0),(12,.8),(25,1.5)]:
 bp.rotation_euler.x=ang;bp.keyframe_insert('rotation_euler',frame=f)
verts=[];polys=[]
N=12
for k in range(2):
 for y in range(N+1):
  for x in range(N+1):
   if k==0: verts.append((x*.01-.06,y*.01-.06,0.0))
   else: verts.append((x*.009-.051,y*.009-.05+.002*x,0.025 + .007*(y%2)))
 for j in range(N):
  for i in range(N):
   a=k*(N+1)**2+j*(N+1)+i
   polys.extend([(a,a+1,a+N+2),(a,a+N+2,a+N+1)])
m=bpy.data.meshes.new('Body');m.from_pydata(verts,[],polys);m.update()
o=bpy.data.objects.new('Body',m);sc.collection.objects.link(o)
g=o.vertex_groups.new(name='Joint');g.add(list(range(len(verts))),1,'REPLACE')
M=o.modifiers.new('Skin','ARMATURE');M.object=rig;o.parent=rig
mat=bpy.data.materials.new('Mat');mat.use_nodes=True;m.materials.append(mat)
o.shape_key_add(name='Basis')
key=o.shape_key_add(name='Damage')
for i in range((N+1)**2,len(verts)): key.data[i].co.z-=.028
for label,peak in [('bad',1.),('fixed',.01)]:
 for f,v in [(1,0),(9,peak),(25,peak)]:
  key.value=v;key.keyframe_insert('value',frame=f)
 sc.frame_start=1;sc.frame_end=25;sc.frame_set(1)
 bpy.ops.export_scene.gltf(filepath=str(out/(label+'-unpacked.glb')),export_animation_mode='SCENE',export_force_sampling=True)

 # Blender 4.3 exports transform and morph data in two clips. Join the
 # non-overlapping animation channels without touching binary samples.
 raw=(out/(label+'-unpacked.glb')).read_bytes()
 size=struct.unpack_from('<I',raw,12)[0]
 data=json.loads(raw[20:20+size])
 pose,weights=data['animations']
 assert {c['target']['path'] for c in weights['channels']}=={'weights'}
 assert all(c['target']['path']!='weights' for c in pose['channels'])
 for c in weights['channels']:
  c['sampler']+=len(pose['samplers'])
 pose['samplers']+=weights['samplers']
 pose['channels']+=weights['channels']
 pose['name']='Elbow bend QA'
 data['animations']=[pose]
 blob=json.dumps(data,separators=(',',':')).encode()
 blob+=b' '*(-len(blob)%4)
 binary=raw[20+size:]
 header=struct.pack('<4sII',b'glTF',2,20+len(blob)+len(binary))
 (out/(label+'.glb')).write_bytes(header+struct.pack('<I4s',len(blob),b'JSON')+blob+binary)
(out/'spec.json').write_text(json.dumps({'clip':'Elbow bend QA','mesh':'Body','bone':'Joint','radius':.2,'attenuate_morph':'Damage'}))
