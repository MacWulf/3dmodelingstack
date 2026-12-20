"""Apply a motion-only clip to the independently generated UniRig rig in Blender."""
import bpy,sys,json
from pathlib import Path
from mathutils import Quaternion, Vector
src,clip_file,map_file,out=map(Path,sys.argv[sys.argv.index('--')+1:])
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=str(src),merge_vertices=True)
sc=bpy.context.scene
target,=[o for o in sc.objects if o.type=='ARMATURE']
clip=json.loads(clip_file.read_text(encoding='utf-8-sig'))
mapping=json.loads(map_file.read_text(encoding='utf-8-sig'))['map']
missing=set(mapping)-set(target.pose.bones.keys())
if missing:raise ValueError(f'Bone map must be reviewed for this asset; missing: {sorted(missing)}')
if not mapping or set(mapping.values())-clip['frames'][0]['rotations'].keys():raise ValueError('Invalid motion map')
mesh=[o for o in sc.objects if o.type=='MESH' and any(m.type=='ARMATURE' and m.object==target for m in o.modifiers)]
if not mesh:raise ValueError('Rig has no skinned mesh')
coords=[(o.matrix_world@v.co).z for o in mesh for v in o.data.vertices]
scale=max(coords)-min(coords)
qT=target.matrix_world.to_quaternion()
sc.render.fps=clip['fps']
tad=target.animation_data_create()
# The deliverable is this one requested motion. Imported clips must not silently win
# channel conflicts on export. Do this only in the newly loaded isolated test scene.
tad.action=None
for old_track in list(tad.nla_tracks):
    tad.nla_tracks.remove(old_track)
for action in list(bpy.data.actions):
    bpy.data.actions.remove(action, do_unlink=True)
clip_name=clip.get('name') or ('Quaternius_Walk_In_Place' if clip_file.name=='quaternius-walk-in-place.json' else 'Custom_Motion')
walk=bpy.data.actions.new(clip_name)
tad.action=walk
bones=sorted((target.pose.bones[n] for n in mapping),key=lambda b:len(b.parent_recursive))
previous = {}
for entry in clip['frames']:
    frame=entry['frame']; sc.frame_set(frame)
    for bone in target.pose.bones:
        bone.rotation_mode='QUATERNION'
        bone.rotation_quaternion=(1,0,0,0)
        bone.location=(0,0,0)
        bone.scale=(1,1,1)
    pelvises=[b for b in bones if mapping[b.name]=='pelvis']
    if pelvises:
        b=pelvises[0]
        rmat=(target.matrix_world@b.bone.matrix_local).to_3x3()
        b.location=rmat.inverted()@(Vector(entry['pelvis_displacement_by_height'])*scale)
        b.keyframe_insert('location',frame=frame,group=b.name)
    bpy.context.view_layer.update()
    for b in bones:
        c=b.parent
        carrier=c.matrix.to_quaternion()@c.bone.matrix_local.to_quaternion().inverted() if c else Quaternion()
        need=qT.inverted()@Quaternion(entry['rotations'][mapping[b.name]])@qT
        rest=b.bone.matrix_local.to_quaternion()
        rotation=(rest.inverted()@carrier.inverted()@need@rest).normalized()
        if b.name in previous and rotation.dot(previous[b.name])<0:
            rotation.negate()
        previous[b.name]=rotation.copy()
        b.rotation_quaternion=rotation
        bpy.context.view_layer.update()
        b.keyframe_insert('rotation_quaternion',frame=frame,group=b.name)
sc.frame_start=clip['frames'][0]['frame'];sc.frame_end=clip['frames'][-1]['frame']
expressions={}
for row in clip.get("expressions",[]):
    ob=next(o for o in mesh if o.name==row["object"])
    keys=ob.data.shape_keys
    key=keys.key_blocks[row["name"]]
    if key==keys.reference_key or not row["keys"]:raise ValueError("Expected a non-empty morph track")
    prev=sc.frame_start-1
    for frame,value in row["keys"]:
        if not (prev<frame<=sc.frame_end and sc.frame_start<=frame and 0<=value<=1):
            raise ValueError("Use increasing clip frames and morph weights in [0,1]")
        key.value=value
        key.keyframe_insert(data_path="value",frame=frame)
        prev=frame
    expressions[ob.name]=keys.animation_data
sc.frame_set(sc.frame_start)
out.parent.mkdir(parents=True,exist_ok=True)
bpy.ops.object.select_all(action='DESELECT')
for ob in mesh+[target]:ob.select_set(True)
bpy.context.view_layer.objects.active=target
bpy.ops.wm.save_as_mainfile(filepath=str(out.with_suffix('.blend')))
# Save the requested editable action active above; put the export on one named
# track explicitly, avoiding exporter merging of any prior actions.
tad.action=None
track=tad.nla_tracks.new()
track.name=clip_name
track.strips.new(clip_name,sc.frame_start,walk)
for anim in expressions.values():
    action=anim.action
    anim.action=None
    facial=anim.nla_tracks.new()
    facial.name=clip_name
    facial.strips.new(clip_name,int(action.frame_range[0]),action)
bpy.ops.export_scene.gltf(filepath=str(out),export_format='GLB',use_selection=True,
    export_animations=True,export_animation_mode='NLA_TRACKS',export_force_sampling=True)
