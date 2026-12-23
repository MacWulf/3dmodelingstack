"""Reference-guided fitting for the freshly generated split GLBs. Blender only.

MCP config pairs local and target landmarks. Legacy placements use {scale: positive uniform scale,
angle_deg: rotation in the X/Z front view, translate: [x,y,z]}.
Body cuts are bounded in transformed body coordinates to keep a plane
from cutting the torso or the opposite limb. Supply measured values from
the source and Blender renders, not production defaults.
"""
import json, math, sys, os
from pathlib import Path
import bpy, bmesh
from mathutils import Matrix, Vector

out = Path(os.environ.get('CHARACTER_ASSEMBLY_DIR', './character-run/assembly')).resolve()

root = Path(os.environ.get('CHARACTER_RUN_DIR','character-run')).resolve()
label = os.environ.get('CHARACTER_LABEL', 'penguin')
args=sys.argv[sys.argv.index('--')+1:]
if len(args)==1:out.mkdir(parents=True,exist_ok=True)
sources=None
if len(args)==2:
    sources=json.loads(Path(args[1]).read_text(encoding="utf-8-sig"))
    out=Path(args[1]).parent
    label="asset"
config=json.loads(Path(args[0]).read_text(encoding='utf-8-sig'))
bpy.ops.wm.read_factory_settings(use_empty=True)
def load(part):
    before=set(bpy.data.objects)
    src=root/(label+'-08')/'output'/'3d'/f'{label}_{part}_final_00001.glb'
    if sources:src=Path(sources[part])
    bpy.ops.import_scene.gltf(filepath=str(src),merge_vertices=True)
    objs=set(bpy.data.objects)-before
    if any(o.type=='ARMATURE' for o in objs):raise ValueError('Assemble before skinning')
    meshes=sorted((o for o in objs if o.type=="MESH"),key=lambda o:o.name)
    if not meshes or any(o.data.shape_keys for o in meshes):
        raise ValueError("Fit static meshes before adding morph targets")
    bpy.ops.object.select_all(action="DESELECT")
    transforms=[o.matrix_world.copy() for o in meshes]
    for o,xf in zip(meshes,transforms):
        o.parent=None
        o.matrix_world=Matrix.Identity(4)
        o.data=o.data.copy()
        o.data.transform(xf)
        if xf.to_3x3().determinant()<0:o.data.flip_normals()
        o.select_set(True)
    for o in objs-set(meshes):
        bpy.data.objects.remove(o,do_unlink=True)
    mesh=meshes[0]
    bpy.context.view_layer.objects.active=mesh
    if len(meshes)>1:bpy.ops.object.join()
    mesh.name=part
    return mesh

def trim(mesh,cut):
    bm=bmesh.new()
    bm.from_mesh(mesh)
    point,n=Vector(cut['point']),Vector(cut['normal']).normalized()
    target=Vector(cut['seed'])
    eps=1e-5
    def dst(v): return (v.co-point).dot(n)
    if n.length<.99:raise ValueError('Specify a plane normal')
    bounds=cut.get('bounds')
    if bounds is not None and (len(bounds)!=2 or any(len(side)!=3 for side in bounds)
                               or any(lo>=hi for lo,hi in zip(*bounds))):
        raise ValueError(f"Invalid bounds: {cut['name']}")
    def local(co):
        return bounds is None or all(lo-eps<=x<=hi+eps for x,lo,hi in zip(co,*bounds))
    if not local(target):
        raise ValueError(f"Seed outside bounds: {cut['name']}")
    # Do not weld unrelated parts while preparing a local cut.
    bmesh.ops.remove_doubles(bm,verts=[v for v in bm.verts if local(v.co)],dist=1e-6)
    local_verts={v for v in bm.verts if local(v.co)}
    local_edges=[e for e in bm.edges if all(v in local_verts for v in e.verts)]
    local_faces=[f for f in bm.faces if all(v in local_verts for v in f.verts)]
    # Only split edges whose incident faces are also inside the box. If the
    # seeded component reaches a clipped face, fail instead of cutting it.
    if bounds is None:
        geom=[v for v in bm.verts if v in local_verts]+local_edges+local_faces
    else:
        faces=set(local_faces)
        interior_edges=[e for e in local_edges if all(f in faces for f in e.link_faces)]
        edges=set(interior_edges)
        geom=[v for v in bm.verts if v in local_verts]+interior_edges+[f for f in local_faces if all(e in edges for e in f.edges)]
    bmesh.ops.bisect_plane(bm,geom=geom,dist=eps,plane_co=point,plane_no=n)
    candidates={v for v in bm.verts if local(v.co) and dst(v)>eps}
    if not candidates:
        raise ValueError(f"No cut candidates: {cut['name']}")
    seed=min(candidates,key=lambda v:(v.co-target).length_squared)
    remove={seed}; todo=[seed]; end=set()
    while todo:
        v=todo.pop()
        for e in v.link_edges:
            o=e.other_vert(v)
            if o in candidates and o not in remove:
                remove.add(o);todo.append(o)
            elif o not in candidates:
                if not local(o.co) or abs(dst(o))>2*eps:
                    raise ValueError(f"Cut exceeds local boundary: {cut['name']}")
                end.add(o)
    if len(remove)>len(bm.verts)*.24:
        raise ValueError(f"Oversized component: {cut['name']} {len(remove)}/{len(bm.verts)}")
    bmesh.ops.delete(bm,geom=list(remove),context='VERTS')
    border=[e for e in bm.edges if e.is_boundary and all(v in end for v in e.verts)]
    if not border: raise ValueError(f"No plane boundary: {cut['name']}")
    filled=bmesh.ops.holes_fill(bm,edges=border,sides=0)['faces']
    if not filled: filled=bmesh.ops.triangle_fill(bm,edges=border,use_beauty=True)['geom']
    if not filled: raise ValueError(f"Unclosed trim: {cut['name']} border={len(border)}")
    bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    return dict(caps=len(filled),removed=len(remove))
def align(spec):
    """Least squares similarity from corresponding Blender world landmarks."""
    import numpy as np
    a,b=(np.asarray(spec[k],dtype=float) for k in ('local','target'))
    if a.shape!=b.shape or a.ndim!=2 or a.shape[1]!=3 or len(a)<3 or not np.isfinite([a,b]).all():
        raise ValueError('Need matching finite landmark triples')
    x,y=a-a.mean(0),b-b.mean(0)
    if min(np.linalg.matrix_rank(x),np.linalg.matrix_rank(y))<2:raise ValueError('Collinear landmarks')
    u,_,vt=np.linalg.svd(x.T@y)
    r=vt.T@u.T
    if np.linalg.det(r)<0:
        vt[-1]*=-1
        r=vt.T@u.T
    scale=((x@r.T)*y).sum()/(x*x).sum()
    delta=b.mean(0)-scale*r@a.mean(0)
    error=float(np.linalg.norm(scale*a@r.T+delta-b,axis=1).max())
    limit=float(spec["tolerance"])
    if not math.isfinite(limit) or limit<=0 or error>limit or scale<=0:raise ValueError(f'Landmark mismatch: {error}')
    return Matrix.Translation(Vector(delta))@Matrix((scale*r).tolist()).to_4x4(),error

alignment={}
body=load('body')
if sources:
    cuts=config.get("body_cuts",[])
    if any(not c.get("bounds") or c.get("part") not in config["placements"] for c in cuts):
        raise ValueError("Bound and name each local cut")
    if len({c["name"] for c in cuts})!=len(cuts):raise ValueError("Give each cut a unique name")
    for name,p in config["placements"].items():
        n=sum(c["part"]==name for c in cuts)
        if p.get("mode") not in ("replace","overlay") or n!=(1+bool(p.get("mirror")) if p["mode"]=="replace" else 0):
            raise ValueError("One bounded cut per replacement side, none for overlays")
        if not p.get("join","").strip():raise ValueError("Describe coverage or attachment")
        if p["mode"]=="replace" and p.get("host","body")!="body":
            raise ValueError("Replacement cuts must target body")
        seen=set()
        parent=name
        while parent!="body":
            if parent in seen or parent not in config["placements"]:raise ValueError("Attachment must lead to the body")
            seen.add(parent)
            parent=config["placements"][parent].get("host","body")
for part,p in config['placements'].items():
    o=body if part=='body' else load(part)
    if not sources and part=='arm' and config.get('trim_arm_shoulder',False):
        bm=bmesh.new()
        bm.from_mesh(o.data)
        bmesh.ops.remove_doubles(bm,verts=list(bm.verts),dist=1e-6)
        c=bmesh.ops.bisect_plane(bm,geom=list(bm.verts)+list(bm.edges)+list(bm.faces),dist=1e-5,plane_co=(0,0,.305),plane_no=(0,-.69,1),clear_outer=True)
        border=[e for e in c['geom_cut'] if isinstance(e,bmesh.types.BMEdge) and e.is_valid and e.is_boundary]
        if border: bmesh.ops.triangle_fill(bm,edges=border,use_beauty=True)
        bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
        bm.to_mesh(o.data)
        bm.free()
    if not sources and part=='head' and p.get('neck_fit'):
        for v in o.data.vertices:
            t=max(0.0,min(1.0,(-v.co.z-.22)/.213))
            v.co.x *= 1-.09*t
            v.co.y *= .91-.05*t
            v.co.z -= .04*t - .10*t*v.co.y
        o.data.update()
    if sources:
        xf,error=align(p)
        alignment[part]=dict(max_error=error,transform=[list(row) for row in xf])
    else:
        s=p['scale']
        if s<=0: raise ValueError('Scale must be positive')
        xf=Matrix.Translation(Vector(p['translate'])) @ Matrix.Rotation(-math.radians(p['angle_deg']),4,'Y') @ Matrix.Scale(s,4)
    o.data.transform(xf)
    if p.get('mirror'):
        other=o.copy()
        other.data=o.data.copy()
        bpy.context.collection.objects.link(other)
        other.name=part+'_mirrored'
        x=float(config['midline_x'])
        other.data.transform(Matrix.Translation((2*x,0,0)) @ Matrix.Diagonal((-1,1,1,1)))
        bm=bmesh.new()
        bm.from_mesh(other.data)
        bmesh.ops.reverse_faces(bm,faces=list(bm.faces))
        bm.to_mesh(other.data)
        bm.free()
        other.data.update()
trim_stats={}
for cut in config.get('body_cuts',[]):
    trim_stats[cut['name']]=trim(body.data,cut)
if sources:
    from mathutils.bvhtree import BVHTree
    def tree(o):
        return BVHTree.FromPolygons([v.co for v in o.data.vertices],[tuple(f.vertices) for f in o.data.polygons])
    bpy.context.view_layer.update()
    for part,p in config["placements"].items():
        host=p.get("host","body")
        if host not in sources or host==part:raise ValueError("Invalid host")
        surface=tree(bpy.data.objects[host])
        limit=float(p["tolerance"])
        for name in [part]+([part+"_mirrored"] if p.get("mirror") else []):
            child=bpy.data.objects[name]
            intersects=bool(surface.overlap(tree(child)))
            gap=0 if intersects else min(surface.find_nearest(v.co)[3] for v in child.data.vertices)
            if gap>limit:raise ValueError(f"Floating attachment {name}: {gap}")
            alignment[part][name]={"nearest":gap,"intersects":intersects}
    (out/"alignment.json").write_text(json.dumps(dict(parts=alignment,cuts=trim_stats),indent=2))
    bpy.ops.file.pack_all()
bpy.ops.wm.save_as_mainfile(filepath=str(out/(label+'-fitted'+config.get('suffix','')+'.blend')))
bpy.ops.export_scene.gltf(filepath=str(out/(label+'-fitted'+config.get('suffix','')+'.glb')),export_format='GLB')
print('CUT_CAPS',json.dumps(trim_stats))
