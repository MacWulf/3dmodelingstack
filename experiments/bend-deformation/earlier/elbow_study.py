"""Controlled CPU study: synthetic bent sleeve, measured geometry + rendered detail.
Run: blender -b -t 6 --python-exit-code 1 --python elbow_study.py -- output_dir
"""
import bpy
import math
from mathutils import Vector
from pathlib import Path
import json
import sys

out = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
out.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
radius, d, rings, sides = .145, .54, 91, 56
ss = [-.91 + 1.82 * i / (rings - 1) for i in range(rings)]
aa = [math.tau * j / sides for j in range(sides)]
def clamp(x): return min(1., max(0., x))
def smooth(x):
    t = clamp(x)
    return t * t * (3 - 2 * t)
def rot(x, z, t): return x * math.cos(t) + z * math.sin(t), z * math.cos(t) - x * math.sin(t)
def base(s, x, y, theta):
    w = smooth((s + .22) / .44)
    X, Z = rot(x, s, theta)
    return Vector((x * (1 - w) + X * w, y, s * (1 - w) + Z * w))
def round_pose(s, x, y, theta):
    if s <= -d: return Vector((x, y, s))
    if s >= d:
        X,Z=rot(x,s,theta);return Vector((X, y, Z))
    t=(s+d)/(2*d)
    p0=Vector((0,0,-d));p2=Vector((d*math.sin(theta),0,d*math.cos(theta)))
    center=p0*(1-t)**2+p2*t**2
    tangent=(p2*t-p0*(1-t)).normalized()
    across=Vector((tangent.z,0,-tangent.x))
    return center+across*x+Vector((0,y,0))
def pose_corr(s,x,y,t):
    # Three authored/example shapes; simple linear pose-space interpolation.
    # This analytic sleeve supplies the reference shapes, not a scan of real cloth.
    lo, hi = next((p for p in zip((0,45,90),(45,90,120)) if p[0]<=t<=p[1]),(90,120))
    w=(t-lo)/(hi-lo)
    theta=math.radians(t)
    def delta(deg):
        a=math.radians(deg);return round_pose(s,x,y,a)-base(s,x,y,a)
    return base(s,x,y,theta)+(1-w)*delta(lo)+w*delta(hi)
def geo(deg, corrected):
    return [pose_corr(s,radius*math.cos(a),radius*math.sin(a),deg) if corrected
            else base(s,radius*math.cos(a),radius*math.sin(a),math.radians(deg)) for s in ss for a in aa]
def pct(v,q): return sorted(v)[round((len(v)-1)*q)]
def metrics(verts):
    mid=rings//2*sides
    across=(verts[mid]-verts[mid+sides//2]).length
    lateral=(verts[mid+sides//4]-verts[mid+3*sides//4]).length
    inner=[]
    for i,(a,b) in enumerate(zip(ss,ss[1:])):
        if abs(a)<.14 and abs(b)<.14:
            inner.extend((verts[(i+1)*sides+j]-verts[i*sides+j]).length/(b-a)
              for j in [0,1,2,sides-1,sides-2])
    return {"mid_ring_bend_axis_diameter_pct":100*across/(2*radius),
            "mid_ring_cross_axis_diameter_pct":100*lateral/(2*radius),
            "mean_inner_surface_shortening_pct":100*(1-sum(inner)/len(inner)),
            "inner_longitudinal_length_ratio_p05":pct(inner,.05)}
sc.render.engine="CYCLES"
sc.cycles.device="CPU"
sc.cycles.samples=24
sc.cycles.use_denoising=False
sc.render.resolution_x=340
sc.render.resolution_y=395
sc.render.resolution_percentage=100
sc.world=bpy.data.worlds.new("Laboratory")
sc.world.use_nodes=True
sc.world.node_tree.nodes["Background"].inputs["Color"].default_value=(.235,.253,.3,1)
sc.world.node_tree.nodes["Background"].inputs["Strength"].default_value=.55
sc.view_settings.view_transform="AgX"
bpy.ops.object.camera_add(location=(2.7,-5,.93))
cam=bpy.context.object
cam.data.type="ORTHO";cam.data.ortho_scale=2.15
cam.rotation_euler=(Vector((.22,0,-.08))-cam.location).to_track_quat("-Z","Y").to_euler()
sc.camera=cam
for pos,w,size in [((1,-3,2),150,1.3),((2,2,.4),70,1.4),((-2,-1,.3),60,2.4)]:
    bpy.ops.object.light_add(type="AREA",location=pos)
    o=bpy.context.object;o.data.energy=w;o.data.shape="DISK";o.data.size=size
    o.rotation_euler=(-o.location).to_track_quat("-Z","Y").to_euler()
def mesh_object(verts):
    faces=[]
    for i in range(rings-1):
        for j in range(sides):
            k=(j+1)%sides
            faces.append((i*sides+j,i*sides+k,(i+1)*sides+k,(i+1)*sides+j))
    faces.extend([tuple(reversed(range(sides))),tuple(range((rings-1)*sides,rings*sides))])
    data=bpy.data.meshes.new("Sleeve")
    data.from_pydata(verts,[],faces)
    data.update()
    uv=data.uv_layers.new(name="Sleeve UV")
    for p in data.polygons:
        p.use_smooth=len(p.vertices)==4
        if not p.use_smooth: continue
        j=p.index%sides
        for li,i in zip(p.loop_indices,p.vertices):
            k=i%sides
            if j==sides-1 and k==0:k=sides
            uv.data[li].uv=(k/sides,(i//sides)/(rings-1))
    o=bpy.data.objects.new("Sleeve",data);sc.collection.objects.link(o)
    return o

# Analytic tension-band texture authored once in UV space. Its strength is
# driven by bend or by the measured (averaged) inner-surface compression.
def wrinkle_image():
    size=384
    img=bpy.data.images.new("Masked wrinkle height",width=size,height=size,alpha=True)
    img.colorspace_settings.name="Non-Color"
    pixels=[]
    for j in range(size):
        v=(j+.5)/size
        z=-.91+1.82*v
        for i in range(size):
            u=(i+.5)/size
            a=math.tau*u
            inner=smooth((math.cos(a)-.05)/.72)
            long=math.exp(-(z/.234)**4)
            phase=math.tau*(z/.058+.21*math.cos(a*2)+.18*math.sin(z*12))
            wave=.71*math.sin(phase)+.29*math.sin(phase*1.76+.4)
            h=.5+.36*inner*long*wave
            pixels.extend((h,h,h,1.))
    img.pixels.foreach_set(pixels)
    img.pack()
    return img
img=wrinkle_image()
mat=bpy.data.materials.new("Woven muted blue")
mat.use_nodes=True
nr=mat.node_tree
sh=nr.nodes.get("Principled BSDF")
sh.inputs["Base Color"].default_value=(.066,.148,.202,1.)
sh.inputs["Roughness"].default_value=.62
tex=nr.nodes.new("ShaderNodeTexImage");tex.image=img
tex.interpolation="Linear";tex.extension="REPEAT"
bump=nr.nodes.new("ShaderNodeBump");bump.inputs["Distance"].default_value=.008
nr.links.new(tex.outputs["Color"],bump.inputs["Height"])
nr.links.new(bump.outputs["Normal"],sh.inputs["Normal"])
rows=[]
modes=[("baseline",False,"off"),("corrective",True,"off"),
       ("wrinkles_only",False,"angle"),("combined",True,"angle"),
       ("combined_strain",True,"strain")]
for deg in (0,45,90,120,67):
    for name,c,drv in modes:
        verts=geo(deg,c)
        met=metrics(verts)
        if drv=="off":strength=0.
        elif drv=="angle":strength=smooth((deg-14)/105)
        else:strength=smooth((met["mean_inner_surface_shortening_pct"]-8)/49)
        rows.append({"angle_degrees":deg,"mode":name,"wrinkle_strength":strength,**met})
        if deg not in (0,45,90,120) or name not in ("baseline","corrective","wrinkles_only","combined","combined_strain"):continue
        if deg==0 and name!="baseline":continue
        obj=mesh_object(verts)
        obj.data.materials.append(mat)
        bump.inputs["Strength"].default_value=strength
        sc.render.filepath=str(out/f"{deg:03}_{name}.png")
        bpy.ops.render.render(write_still=True)
        data=obj.data
        bpy.data.objects.remove(obj,do_unlink=True)
        bpy.data.meshes.remove(data)
(out/"measurements.json").write_text(json.dumps(rows,indent=2)+"\n")
print("ELBOW_STUDY_COMPLETE",len(rows),flush=True)
