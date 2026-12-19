import bpy,sys,json
from pathlib import Path
w=Path(__file__).parent
inp=Path(sys.argv[sys.argv.index('--')+1])
bpy.ops.wm.read_factory_settings(use_empty=True)
if inp.suffix=='.fbx':bpy.ops.import_scene.fbx(filepath=str(inp))
else:bpy.ops.import_scene.gltf(filepath=str(inp),merge_vertices=True)
sc=bpy.context.scene
a,=[o for o in sc.objects if o.type=='ARMATURE']
def v(o):return list(o)
bones=[dict(name=b.name,parent=b.parent.name if b.parent else None,head=v(a.matrix_world@b.head_local),tail=v(a.matrix_world@b.tail_local)) for b in a.data.bones]
meshes=[]
for o in sc.objects:
 if o.type!='MESH':continue
 coords=[v(o.matrix_world@m.co) for m in o.data.vertices]
 meshes.append(dict(name=o.name,points=coords,materials=[m.name for m in o.data.materials if m],weighted=sum(bool(v.groups) for v in o.data.vertices)))
(w/(inp.stem+'-audit.json')).write_text(json.dumps(dict(bones=bones,meshes=meshes,animations=[a.name for a in bpy.data.actions]),indent=2))
for b in bones: print(b['name'],b['parent'],[round(x,3) for x in b['head']])
