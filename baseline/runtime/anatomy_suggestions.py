"""Conservative suggestions for a symmetric, upright biped. No geometry is modified."""
from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path
import sys


def review(reason):
    return {"status": "review", "confidence": 0.0, "reason": reason, "value": None}


def candidate(value, reason, confidence):
    return {"status": "candidate", "confidence": confidence, "reason": reason, "value": value}


def sub(a, b):
    return tuple(x-y for x, y in zip(a, b))


def dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def morphology(bones, height):
    """Recognize the full Quaternius-compatible biped topology; names are identifiers only."""
    if not math.isfinite(height) or height <= 0 or not bones or len(bones) > 256:
        raise ValueError("Expected bounded, finite biped data")
    points = {}
    children = defaultdict(list)
    for name, parent, p in bones:
        if not isinstance(name, str) or not name or name in points or len(p) != 3 or not all(map(math.isfinite, p)):
            raise ValueError("Ambiguous joint names or invalid coordinates")
        points[name] = p
        children[parent].append(name)
    if len(children[None]) != 1 or any(parent is not None and parent not in points for _, parent, _ in bones):
        raise ValueError("Expected a single, connected armature")
    pelvis = children[None][0]
    visited = set()
    stack = [pelvis]
    while stack:
        name = stack.pop()
        if name in visited:
            raise ValueError("Anatomical hierarchy is cyclic")
        visited.add(name)
        stack.extend(children[name])
    if len(visited) != len(points):
        raise ValueError("Expected a single, connected armature")
    if len(children[pelvis]) == 1:  # Optional short centered scene/motion-root bone.
        possible = children[pelvis][0]
        if len(children[possible]) == 3 and math.dist(points[possible],points[pelvis]) < height * .12:
            pelvis = possible
    hip = points[pelvis]

    def only(parent):
        if len(children[parent]) != 1:
            raise ValueError("Expected one unbranched link in the biped chain")
        return children[parent][0]

    def upper(child, parent):
        return points[child][2] > points[parent][2] + height * .018

    forks = children[pelvis]
    asc = [b for b in forks if upper(b, pelvis)]
    if len(forks) != 3 or len(asc) != 1:
        raise ValueError("No unambiguous pelvis with one spine and two legs")
    spine1 = asc[0]
    spine2 = only(spine1)
    chest = only(spine2)
    if not (upper(spine2, spine1) and upper(chest, spine2)):
        raise ValueError("Spine is not upright")
    if len(children[chest]) != 3:
        raise ValueError("Expected a centered neck and two arm branches")
    legs = []
    for thigh in forks:
        if thigh == spine1:
            continue
        calf = only(thigh)
        foot = only(calf)
        toe = only(foot)
        if children[toe] or not (upper(thigh, calf) and upper(calf, foot)):
            raise ValueError("Each leg must yield a clear hip, knee, ankle and toe")
        if min(points[thigh][2] - points[calf][2], points[calf][2] - points[foot][2]) < .08 * height:
            raise ValueError("Legs are not clearly extended")
        legs.append((thigh, calf, foot, toe))
    # Hip-to-hip provides a lateral axis; the toes must agree independently
    # on the forward direction. Character-left = up cross forward.
    h0,h1 = [points[leg[0]] for leg in legs]
    lateral = sub(h0,h1)[:2]
    width = math.hypot(*lateral)
    if width < .04 * height or abs(h0[2]-h1[2]) > .05 * height:
        raise ValueError("Hip positions do not form a plausible mirrored pair")
    side = (lateral[0]/width, lateral[1]/width, 0)
    forward = (side[1], -side[0], 0)
    toe_votes = [dot(sub(points[leg[3]],points[leg[2]]),forward) for leg in legs]
    if min(map(abs,toe_votes)) < .018 * height or toe_votes[0] * toe_votes[1] <= 0:
        raise ValueError("The feet do not resolve left/right")
    if toe_votes[0] < 0:
        forward = tuple(-x for x in forward)
    left = (-forward[1],forward[0],0)
    necks = [b for b in children[chest] if abs(dot(sub(points[b],hip),left)) <= .019*height and upper(b,chest)]
    if len(necks) != 1:
        raise ValueError("Neck is not an unambiguous centered branch")
    neck = necks[0]
    head = only(neck)
    if children[head] or not upper(head,neck):
        raise ValueError("Head needs one upright, terminal joint")
    if any(abs(dot(sub(points[b],hip),left)) > .025*height for b in (spine1,spine2,chest,neck,head)):
        raise ValueError("Spine or head deviates from the symmetry axis")
    arms = []
    for clavicle in children[chest]:
        if clavicle == neck:
            continue
        shoulder = only(clavicle)
        elbow = only(shoulder)
        wrist = only(elbow)
        if len(children[wrist]) not in (0, 3, 4, 5):
            raise ValueError("Hand is not clearly the end of an arm")
        if len(children[wrist]) and any(len(children[root]) != 1 for root in children[wrist]):
            raise ValueError("Finger roots do not resolve a plausible hand")
        offsets = [dot(sub(points[b],hip),left) for b in (clavicle,shoulder,elbow,wrist)]
        direction = 1 if offsets[-1] > 0 else -1
        offsets = [direction * x for x in offsets]
        if offsets[0] < .012 * height or any(b-a < .018*height for a,b in zip(offsets,offsets[1:])):
            raise ValueError("Arm joints do not extend consistently from the center")
        if offsets[-1] < .12 * height or max(points[b][2] for b in (shoulder,elbow,wrist)) > points[neck][2] + .02*height:
            raise ValueError("Arm spread or up axis does not match an upright biped")
        arms.append((clavicle,shoulder,elbow,wrist))

    def pair(chains):
        def sign(chain):
            return 1 if dot(sub(points[chain[0]],hip),left)>0 else -1
        if sign(chains[0]) == sign(chains[1]):
            raise ValueError("Limbs are not on opposite sides")
        pos,neg=sorted(chains,key=sign,reverse=True)
        for a,b in zip(pos,neg):
            d0,d1 = sub(points[a],hip),sub(points[b],hip)
            if (abs(dot(d0,left)+dot(d1,left)) > .05*height or
                abs(dot(d0,forward)-dot(d1,forward)) > .055*height or
                abs(d0[2]-d1[2]) > .05*height):
                raise ValueError("Anatomical chains are not mirrored")
        return pos,neg

    mapping = dict(zip((pelvis,spine1,spine2,chest,neck,head),
                       ("pelvis","spine_01","spine_02","spine_03","neck_01","Head")))
    for limbs,names in ((legs,("thigh","calf","foot","ball")),
                        (arms,("clavicle","upperarm","lowerarm","hand"))):
        for chain, label in zip(pair(limbs), ("l","r")):
            mapping.update(zip(chain,(name+"_"+label for name in names)))
    return mapping, points[neck], points[head]


def cross_section(vertices, triangles, z, eps):
    """Return a single simple closed section, or refuse a disconnected/degenerate cut."""
    adj=defaultdict(set)
    coords={}
    for tri in triangles:
        pts=[vertices[i] for i in tri]
        signed=[p[2]-z for p in pts]
        if min(signed)>eps or max(signed)<-eps:
            continue
        if min(map(abs,signed)) <= eps:
            return None
        if min(signed)*max(signed)>=0:
            continue
        hits=[]
        for i,j in ((0,1),(1,2),(2,0)):
            if signed[i]*signed[j]<0:
                t=signed[i]/(signed[i]-signed[j])
                xy=tuple(pts[i][k]+t*(pts[j][k]-pts[i][k]) for k in range(2))
                key=tuple(round(x/eps) for x in xy)
                coords[key]=xy
                hits.append(key)
        if len(hits)!=2 or hits[0]==hits[1]:
            return None
        a,b=hits
        if b in adj[a]:
            return None
        adj[a].add(b); adj[b].add(a)
    if len(adj)<6 or any(len(neighbors)!=2 for neighbors in adj.values()):
        return None
    root=next(iter(adj))
    loop=[root]
    prev=root
    here=next(iter(adj[root]))
    while here!=root and len(loop)<=len(adj):
        loop.append(here)
        (nxt,)=adj[here]-{prev}
        prev,here=here,nxt
    if here!=root or len(loop)!=len(adj):
        return None
    xy=[coords[key] for key in loop]
    def intersects(a,b,c,d):
        def orient(p,q,r):
            return (q[0]-p[0])*(r[1]-p[1])-(q[1]-p[1])*(r[0]-p[0])
        return (orient(a,b,c)*orient(a,b,d)<0 and orient(c,d,a)*orient(c,d,b)<0)
    # Keep runtime bounded on unexpectedly dense/degenerate necklace regions.
    if len(xy)>1500:
        return None
    edges=list(zip(xy,xy[1:]+xy[:1]))
    for i,(a,b) in enumerate(edges):
        for j in range(i+2,len(edges)):
            if i==0 and j==len(edges)-1:
                continue
            c,d=edges[j]
            if intersects(a,b,c,d):
                return None
    area=.5*abs(sum(a[0]*b[1]-a[1]*b[0] for a,b in edges))
    if area<=eps**2:
        return None
    span=max(max(p[k] for p in xy)-min(p[k] for p in xy) for k in (0,1))
    center=[(max(p[k] for p in xy)+min(p[k] for p in xy))/2 for k in (0,1)]
    return area,span,center


def suggest(bones, vertices, triangles, *, mesh_reason=None):
    """Output candidates and independent reasons; manual input remains possible."""
    answer={"schema_version":1}
    try:
        if not vertices or not all(len(p)==3 and all(map(math.isfinite,p)) for p in vertices):
            raise ValueError("Need finite character mesh bounds")
        low=min(p[2] for p in vertices)
        high=max(p[2] for p in vertices)
        height=high-low
        mapping,neck,head=morphology(bones,height)
        if not (.67 <= (neck[2]-low)/height <= .88 and
                .73 <= (head[2]-low)/height <= .95):
            raise ValueError("Head is not positioned in the expected upper part of the mesh")
    except ValueError as exc:
        answer.update(bone_map=review(str(exc)),plane=review("Anatomical neck is not established"))
        return answer
    answer["bone_map"]=candidate({"map":mapping},
        "Mirrored biped chains, central spine and agreeing toe directions",.94)
    if mesh_reason or not triangles:
        answer["plane"]=review(mesh_reason or "Need a triangular surface for a closed section")
        return answer
    eps=max(height*2e-6,1e-9)
    options=[]
    for f in (.30,.43,.57,.70):
        z=neck[2]+f*(head[2]-neck[2])
        result=cross_section(vertices,triangles,z,eps)
        if not result:
            continue
        area,span,center=result
        anchor=tuple(neck[i]+f*(head[i]-neck[i]) for i in (0,1))
        if span < .22*height and span > .025*height and math.dist(anchor,center)<.075*height:
            options.append((area,f,z,span))
    if len(options)<2 or max(x[0] for x in options)>2.0*min(x[0] for x in options):
        answer["plane"]=review("Could not verify at least two comparable closed, centered neck sections")
        return answer
    base=min(o[0] for o in options)
    _,_,z,_=min(options,key=lambda o:(o[0]/base + abs(.5-o[1])*.60, o[1]))
    answer["plane"]=candidate({"point":[neck[0],neck[1],z],"normal":[0.0,0.0,1.0],
                               "tolerance":max(height*1e-5,1e-9)},
        "Several closed and centered neck cross-sections below the head joint",.92)
    return answer


def inspect_glb(source):
    import bpy
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(source),merge_vertices=True)
    bpy.context.view_layer.update()
    objects=list(bpy.context.scene.objects)
    arms=[o for o in objects if o.type=="ARMATURE"]
    if len(arms)!=1:
        return {"schema_version":1,"bone_map":review("Expected exactly one armature"),
                "plane":review("Expected exactly one armature")}
    rig=arms[0]
    helpers={b.custom_shape for b in rig.pose.bones if b.custom_shape}
    meshes=[o for o in objects if o.type=="MESH" and o not in helpers and
            any(m.type=="ARMATURE" and m.object==rig for m in o.modifiers)]
    assets=[o for o in objects if o.type=="MESH" and o not in helpers]
    bones=[(b.name,b.parent.name if b.parent else None,tuple(rig.matrix_world@b.head_local)) for b in rig.data.bones]
    verts=[]; tris=[]; blocker=None
    for o in meshes:
        off=len(verts)
        verts.extend(tuple(o.matrix_world@v.co) for v in o.data.vertices)
        o.data.calc_loop_triangles()
        tris.extend(tuple(off+i for i in t.vertices) for t in o.data.loop_triangles)
    if len(meshes)!=1 or len(assets)!=1:
        blocker="Neck split requires one reviewed character surface (no separate props or meshes)"
    elif meshes[0].data.shape_keys:
        blocker="Neck split does not automatically transfer shape keys"
    if len(tris)>300000:
        blocker="Neck geometry exceeds the bounded cross-section budget"
    return suggest(bones,verts,tris,mesh_reason=blocker)


def main():
    source,out=map(Path,sys.argv[sys.argv.index("--")+1:])
    report=inspect_glb(source)
    out.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n",encoding="utf-8")


if __name__=="__main__":
    main()

