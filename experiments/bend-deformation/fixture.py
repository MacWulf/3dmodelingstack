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
def mesh_object(verts):
    faces=[]
    for i in range(rings-1):
        for j in range(sides):
            k=(j+1)%sides
            faces.append((i*sides+j,i*sides+k,(i+1)*sides+k,(i+1)*sides+j))
    cap=(rings-1)*sides
    faces.extend((0,i+1,i) for i in range(1,sides-1))
    faces.extend((cap,cap+i,cap+i+1) for i in range(1,sides-1))
    data=bpy.data.meshes.new("Sleeve")
    data.from_pydata(verts,[],faces)
    data.update()
    uv=data.uv_layers.new(name="Sleeve UV")
    for p in data.polygons:
        p.use_smooth=len(p.vertices)==4
        if not p.use_smooth:
            for li,i in zip(p.loop_indices,p.vertices):
                a=aa[i%sides]
                uv.data[li].uv=(.5+.45*math.cos(a),.5+.45*math.sin(a))
            continue
        j=p.index%sides
        for li,i in zip(p.loop_indices,p.vertices):
            k=i%sides
            if j==sides-1 and k==0:k=sides
            uv.data[li].uv=(k/sides,(i//sides)/(rings-1))
    o=bpy.data.objects.new("Sleeve",data);sc.collection.objects.link(o)
    return o

