"""Existing clothed test mesh: compare native LBS vs DQS vs local bend detail."""
import bpy
import sys
import math
import json
from pathlib import Path
from mathutils import Vector, Quaternion
src,out=map(Path,sys.argv[sys.argv.index("--")+1:])
out.mkdir(parents=True,exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=str(src),merge_vertices=True)
sc=bpy.context.scene
rig,=[o for o in sc.objects if o.type=="ARMATURE"]
rig.animation_data_clear()
for bone in rig.pose.bones: bone.matrix_basis.identity()
mesh=next(o for o in sc.objects if o.type=="MESH" and o.name=="Body")
mod=next(m for m in mesh.modifiers if m.type=="ARMATURE")
arm=rig.pose.bones["forearm.L"]
arm.rotation_mode="QUATERNION"
e=arm.bone.head_local.copy()
center=mesh.matrix_world.inverted() @ (rig.matrix_world @ e)
direction=(arm.bone.tail_local-e).normalized()
towards=Vector((0,-1,0))
rotation_axis=direction.cross(towards).normalized()
axis=arm.bone.matrix_local.to_quaternion().inverted() @ rotation_axis

def smooth(x):
 t=max(0,min(1,x));return t*t*(3-2*t)
names={g.index:g.name for g in mesh.vertex_groups}
attrs=[mesh.data.attributes.new(n,"FLOAT","POINT") for n in ("wrinkle_zone","wrinkle_axial")]
indices=set()
for v in mesh.data.vertices:
 w=sum(g.weight for g in v.groups if names[g.group] in ("upper_arm.L","forearm.L"))
 rel=v.co-center
 a=rel.dot(direction)
 side=rel-direction*a
 t=math.exp(-(a/.043)**4)
 inward=smooth((side.dot(towards)+.006)/.03)
 zone=smooth((w-.40)/.55)*t*inward
 attrs[0].data[v.index].value=zone
 attrs[1].data[v.index].value=a
 if w>.65 and abs(a)<.065 and side.length<.05:indices.add(v.index)
edges=[(i,j,(mesh.data.vertices[i].co-mesh.data.vertices[j].co).length) for x in mesh.data.edges
 for i,j in [x.vertices] if i in indices and j in indices and (mesh.data.vertices[i].co-mesh.data.vertices[j].co).length>.001]
assert len(edges)>10
zone=mesh.vertex_groups.new(name="local_elbow_correction")
for v in mesh.data.vertices:
    weights=sum(g.weight for g in v.groups if names.get(g.group) in ("upper_arm.L","forearm.L"))
    u=(v.co-center).dot(direction)
    w=smooth((weights-.40)/.55)*math.exp(-(u/.063)**4)
    if w>.0005:zone.add([v.index],w,"REPLACE")
correct=mesh.modifiers.new("Localized corrective smooth","CORRECTIVE_SMOOTH")
correct.factor=.55
correct.iterations=6
correct.smooth_type="LENGTH_WEIGHTED"
correct.vertex_group=zone.name
correct.use_pin_boundary=True

material=mesh.data.materials[0]
nodes=material.node_tree.nodes
links=material.node_tree.links
shader=next(q for q in nodes if q.type=="BSDF_PRINCIPLED")
old=shader.inputs["Normal"].links[0].from_socket if shader.inputs["Normal"].is_linked else None
bump=nodes.new("ShaderNodeBump");bump.inputs["Distance"].default_value=.0008
if old:links.new(old,bump.inputs["Normal"])
links.new(bump.outputs["Normal"],shader.inputs["Normal"])
def att(name):
 p=nodes.new("ShaderNodeAttribute");p.attribute_name=name
 return p.outputs["Fac"]
def op(name,a,b=None):
 p=nodes.new("ShaderNodeMath");p.operation=name
 for i,x in enumerate((a,b)):
  if x is None:continue
  if isinstance(x,(int,float)):p.inputs[i].default_value=x
  else:links.new(x,p.inputs[i])
 return p.outputs[0]
u=att("wrinkle_axial")
wave=op("ADD",op("MULTIPLY",op("SINE",op("MULTIPLY",u,math.tau/.011)),.58),
                 op("MULTIPLY",op("SINE",op("ADD",op("MULTIPLY",u,math.tau/.007),.63)),.30))
links.new(op("MULTIPLY",wave,att("wrinkle_zone")),bump.inputs["Height"])
sc.render.engine="CYCLES";sc.cycles.device="CPU";sc.cycles.samples=24
sc.cycles.use_denoising=False
sc.render.resolution_x=510;sc.render.resolution_y=480;sc.render.resolution_percentage=100
sc.world=bpy.data.worlds.new("Studio");sc.world.use_nodes=True
sc.world.node_tree.nodes["Background"].inputs["Color"].default_value=(.24,.265,.3,1)
sc.world.node_tree.nodes["Background"].inputs["Strength"].default_value=.45
sc.view_settings.view_transform="AgX"
target=rig.matrix_world@e+Vector((.008,-.020,.015))
bpy.ops.object.camera_add(location=target+Vector((.46,-.65,.18)))
cam=bpy.context.object;cam.data.ortho_scale=.43;cam.data.type="ORTHO"
cam.rotation_euler=(target-cam.location).to_track_quat("-Z","Y").to_euler();sc.camera=cam
for pos,w,size in [((.6,-.6,.6),35,.45),((.6,.1,.4),28,.30),((-.5,-.4,.15),9,.35)]:
 bpy.ops.object.light_add(type="AREA",location=target+Vector(pos))
 l=bpy.context.object;l.data.energy=w;l.data.size=size
 l.rotation_euler=(target-l.location).to_track_quat("-Z","Y").to_euler()
rows=[]
for deg in (0,45,90,120):
 sc.frame_set(0)
 arm.rotation_quaternion=Quaternion(axis,math.radians(deg))
 for name,flag,r,geo in (("lbs",False,False,False),("lbs_local",False,False,True),
            ("lbs_local_wrinkles",False,True,True),("dqs_local",True,False,True),
            ("dqs",True,False,False)):
  if deg==0 and name!="lbs": continue
  mod.use_deform_preserve_volume=flag
  correct.show_viewport=geo;correct.show_render=geo
  bump.inputs["Strength"].default_value=smooth((deg-17)/96) if r else 0
  bpy.context.view_layer.update()
  ev=mesh.evaluated_get(bpy.context.evaluated_depsgraph_get()); m=ev.to_mesh()
  try:dist=sorted(abs((m.vertices[i].co-m.vertices[j].co).length/base-1) for i,j,base in edges)
  finally:ev.to_mesh_clear()
  rows.append({"angle":deg,"mode":name,"region_edges":len(edges),"edge_change_p95":dist[round(.95*(len(dist)-1))]})
  sc.render.filepath=str(out/f"{deg:03}_{name}.png")
  bpy.ops.render.render(write_still=True)
(out/"measurements.json").write_text(json.dumps(rows,indent=2))
