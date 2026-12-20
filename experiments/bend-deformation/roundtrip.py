import bpy,sys,json
from pathlib import Path
src=Path(sys.argv[-1]).resolve();r={}
for name in ['elbow','tube-direct','tube-baked']:
 bpy.ops.wm.read_factory_settings(use_empty=True)
 bpy.context.scene.render.fps=24
 bpy.ops.import_scene.gltf(filepath=str(src/(name+'.glb')))
 bpy.context.scene.frame_set(19);bpy.context.view_layer.update()
 o=next(o for o in bpy.context.scene.objects if o.type=='MESH')
 if name=='tube-baked':
  ad=o.data.shape_keys.animation_data
  print("NLA",ad.action,[(t.name,t.mute) for t in ad.nla_tracks])
  for t in ad.nla_tracks:
   if "baked" in t.name:
    t.mute=False
  bpy.context.scene.frame_set(19);bpy.context.view_layer.update()
 mod=o.evaluated_get(bpy.context.evaluated_depsgraph_get());vs=[v.co for v in mod.data.vertices]
 r[name]={'max_x':max(v.x for v in vs),'min_x':min(v.x for v in vs),'key_names':[k.name for k in o.data.shape_keys.key_blocks] if o.data.shape_keys else []}
 assert (bool(r[name]['key_names']) == (name!='tube-direct'))
assert r['tube-direct']['max_x']<.16 and r['tube-baked']['max_x']>.59,r
(src/'blender-roundtrip.json').write_text(json.dumps(r,indent=2));print(r)
