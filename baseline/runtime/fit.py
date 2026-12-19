"""Reference-guided fitting for the freshly generated split GLBs. Blender only.

Config: placements map each split part to {scale: positive uniform scale,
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
out.mkdir(parents=True,exist_ok=True)
root = Path(os.environ.get('CHARACTER_RUN_DIR','character-run')).resolve()
label = os.environ.get('CHARACTER_LABEL', 'penguin')
args=sys.argv[sys.argv.index('--')+1:]
config=json.loads(Path(args[0]).read_text(encoding='utf-8-sig'))
bpy.ops.wm.read_factory_settings(use_empty=True)
def load(part):
    before=set(bpy.data.objects)
    src=root/(label+'-08')/'output'/'3d'/f'{label}_{part}_final_00001.glb'
    bpy.ops.import_scene.gltf(filepath=str(src),merge_vertices=True)
    objs=set(bpy.data.objects)-before
    mesh,=[o for o in objs if o.type=='MESH']
    xf=mesh.matrix_world.copy()
    mesh.parent=None
    mesh.matrix_world=Matrix.Identity(4)
    mesh.data.transform(xf)
    mesh.name=part
    for o in objs-{mesh}:
        bpy.data.objects.remove(o,do_unlink=True)
    return mesh

def trim(mesh,cut):
    bm=bmesh.new()
    bm.from_mesh(mesh)
    point,n=Vector(cut['point']),Vector(cut['normal']).normalized()
    target=Vector(cut['seed'])
    eps=1e-5
    def dst(v): return (v.co-point).dot(n)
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
body=load('body')
for part,p in config['placements'].items():
    o=body if part=='body' else load(part)
    if part=='arm' and config.get('trim_arm_shoulder',False):
        bm=bmesh.new()
        bm.from_mesh(o.data)
        bmesh.ops.remove_doubles(bm,verts=list(bm.verts),dist=1e-6)
        c=bmesh.ops.bisect_plane(bm,geom=list(bm.verts)+list(bm.edges)+list(bm.faces),dist=1e-5,plane_co=(0,0,.305),plane_no=(0,-.69,1),clear_outer=True)
        border=[e for e in c['geom_cut'] if isinstance(e,bmesh.types.BMEdge) and e.is_valid and e.is_boundary]
        if border: bmesh.ops.triangle_fill(bm,edges=border,use_beauty=True)
        bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
        bm.to_mesh(o.data)
        bm.free()
    if part=='head' and p.get('neck_fit'):
        for v in o.data.vertices:
            t=max(0.0,min(1.0,(-v.co.z-.22)/.213))
            v.co.x *= 1-.09*t
            v.co.y *= .91-.05*t
            v.co.z -= .04*t - .10*t*v.co.y
        o.data.update()
    s=p['scale']
    if s<=0: raise ValueError('Scale must be positive')
    # Positive rotation moves +X toward +Z in the front plane.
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
for cut in config['body_cuts']:
    trim_stats[cut['name']]=trim(body.data,cut)
bpy.ops.wm.save_as_mainfile(filepath=str(out/(label+'-fitted'+config.get('suffix','')+'.blend')))
bpy.ops.export_scene.gltf(filepath=str(out/(label+'-fitted'+config.get('suffix','')+'.glb')),export_format='GLB')
print('CUT_CAPS',json.dumps(trim_stats))
