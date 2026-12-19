"""Extract motion only: this publishes no source rig, images, meshes or textures."""
import bpy,sys,json
from pathlib import Path
src,target=map(Path,sys.argv[sys.argv.index('--')+1:])
bpy.ops.wm.open_mainfile(filepath=str(src))
sc=bpy.context.scene
arm,=[o for o in sc.objects if o.type=='ARMATURE']
clip,=[a for a in bpy.data.actions if a.name.lower().startswith('walk')]
ad=arm.animation_data
for tr in ad.nla_tracks:tr.mute=True
ad.action=clip
bones=['pelvis','spine_01','spine_02','spine_03','neck_01','Head']
for k in ('l','r'):
 bones += [f'{n}_{k}' for n in ('clavicle','upperarm','lowerarm','hand','thigh','calf','foot','ball')]
rot=arm.matrix_world.to_quaternion()
rest={n:(rot@arm.data.bones[n].matrix_local.to_quaternion()).inverted() for n in bones}
q=[(o.matrix_world@v.co).z for o in sc.objects if o.type=='MESH' and o.name in ('head','body') for v in o.data.vertices]
scale=max(q)-min(q)
out={'source':'Quaternius, Universal Animation Library, Walk Loop (CC0), ActionForge in-place variant','fps':24,'frames':[]}
for frame in range(round(clip.frame_range[0]),round(clip.frame_range[1])+1):
 sc.frame_set(frame)
 cur={n:list((rot@arm.pose.bones[n].matrix.to_quaternion())@rest[n]) for n in bones}
 pelvis=arm.pose.bones['pelvis']
 disp=(arm.matrix_world.to_3x3()@(pelvis.head-pelvis.bone.head_local))/scale
 out['frames'].append({'frame':frame,'rotations':cur,'pelvis_displacement_by_height':list(disp)})
target.write_text(json.dumps(out,separators=(',',':'))+'\n')
