import bpy,sys,math,json
from pathlib import Path
from mathutils import Vector
args=sys.argv[sys.argv.index('--')+1:]
source,out=map(Path,args[:2])
out.mkdir(exist_ok=True,parents=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=str(source),merge_vertices=True)
meshes=[o for o in bpy.context.scene.objects if o.type=='MESH']
if not meshes:raise RuntimeError('No imported meshes')
world=[o.matrix_world@Vector(v) for o in meshes for v in o.bound_box]
lo=Vector([min(v[i] for v in world) for i in range(3)])
hi=Vector([max(v[i] for v in world) for i in range(3)])
d=max(hi-lo); center=(hi+lo)/2
# Matched orthographic projection and mesh bounds allow calibrated landmarks.
(out/'framing.json').write_text(json.dumps(dict(center=list(center),span=d*1.17,pixels=512,axes="Blender X right, Y depth, Z up. Front u=X, side u=Y, v=-Z.",
    objects={o.name:[list(map(min,zip(*(o.matrix_world@Vector(v) for v in o.bound_box)))),list(map(max,zip(*(o.matrix_world@Vector(v) for v in o.bound_box))))] for o in meshes}),indent=2))
sc=bpy.context.scene
sc.render.engine='CYCLES';sc.cycles.device='CPU';sc.cycles.samples=12;sc.cycles.use_denoising=True
sc.render.resolution_x=512; sc.render.resolution_y=512;sc.render.resolution_percentage=100
sc.view_settings.view_transform='AgX'
sc.world=bpy.data.worlds.new('Studio');sc.world.use_nodes=True
sc.world.node_tree.nodes.get('Background').inputs[0].default_value=(.24,.25,.29,1)
sc.world.node_tree.nodes.get('Background').inputs[1].default_value=.65
def look(o,p):o.rotation_euler=(p-o.location).to_track_quat('-Z','Y').to_euler()
for idx,(xyz,energy) in enumerate([((-.8,-2,2),450),((1.6,-1,.85),275),((0,1.3,1.5),345)]):
    data=bpy.data.lights.new(f'Softbox{idx}','AREA');data.energy=energy*d*d;data.shape='DISK';data.size=2*d
    ob=bpy.data.objects.new(data.name,data);sc.collection.objects.link(ob)
    ob.location=center+d*Vector(xyz);look(ob,center)
cam=bpy.data.cameras.new('Reference Review');cam.type='ORTHO';cam.ortho_scale=d*1.17
obj=bpy.data.objects.new('Reference Review',cam);sc.collection.objects.link(obj);sc.camera=obj
sc.render.image_settings.file_format='PNG';sc.render.film_transparent=True
for label,angle in [('front',0),('threequarter',35),('side',90),('back',180)]:
    theta=math.radians(angle)
    obj.location=center+d*Vector((2.8*math.sin(theta),-2.8*math.cos(theta),0.03 if angle==35 else 0))
    look(obj,center)
    sc.render.filepath=str(out/(label+'.png'))
    bpy.ops.render.render(write_still=True)
print('OUTPUT',len(meshes),lo,hi,out)
