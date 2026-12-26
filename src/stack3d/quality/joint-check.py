"""Measure bend deformation on one reviewed GLB clip; never overwrite input."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys
import bpy
from mathutils.bvhtree import BVHTree
sys.path.insert(0,str(Path(__file__).parent))
from joint_policy import decide


def read(asset,cfg):
    from export_quality import glb_document
    d=glb_document(asset)
    selected=[n for n in d.get('nodes',[]) if n.get('name')==cfg['mesh'] and 'mesh' in n]
    if len(selected)!=1:
        raise ValueError('Reviewed GLB mesh node is missing or ambiguous')
    mesh_name=d['meshes'][selected[0]['mesh']].get('name')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(asset), merge_vertices=True)
    scene=bpy.context.scene
    rigs=[o for o in scene.objects if o.type=='ARMATURE']
    if len(rigs)!=1:
        raise ValueError('Expected exactly one armature')
    rig=rigs[0]
    anim=rig.animation_data
    act=anim.action if anim else None
    if not act or not (act.name==cfg['clip'] or act.name.startswith(cfg['clip']+'_')):
        raise ValueError('Expected exactly one reviewed active clip (bone and morph tracks in the same clip)')
    bone=rig.data.bones.get(cfg['bone'])
    if bone is None:
        raise ValueError('Reviewed joint not found')
    meshes=sorted((o for o in scene.objects if o.type=='MESH'),key=lambda o:o.name)
    matches=[o for o in meshes if o.name==cfg['mesh'] or (mesh_name and o.data.name==mesh_name)]
    if len(matches)!=1:
        raise ValueError('Reviewed mesh name is missing or ambiguous')
    mesh=matches[0]
    if not any(m.type=='ARMATURE' and m.object==rig for m in mesh.modifiers):
        raise ValueError('Reviewed mesh is not skinned by the reviewed rig')
    pivot=rig.matrix_world @ bone.head_local
    radius=cfg['radius']
    rest=[mesh.matrix_world@v.co for v in mesh.data.vertices]
    region={i for i,p in enumerate(rest) if (p-pivot).length<=radius}
    mesh.data.calc_loop_triangles()
    triangles=[tuple(p.vertices) for p in mesh.data.loop_triangles]
    local=[i for i,t in enumerate(triangles) if all(v in region for v in t)]
    bordering=[i for i,t in enumerate(triangles) if any(v in region for v in t)]
    neighbors=[set(t) for t in triangles]
    edges=[tuple(e.vertices) for e in mesh.data.edges if all(v in region for v in e.vertices)]
    edge_lengths=[(i,j,(rest[i]-rest[j]).length) for i,j in edges if (rest[i]-rest[j]).length>radius*.002]
    topology=[]
    for o in meshes:
        m=o.data
        topology.append((o.name,tuple(tuple(v.co) for v in m.vertices),
            tuple(tuple((g.group,g.weight) for g in v.groups) for v in m.vertices),
            tuple(g.name for g in o.vertex_groups),
            tuple((tuple(p.vertices),p.material_index) for p in m.polygons),
            tuple((u.name,tuple(tuple(v.uv) for v in u.data)) for u in m.uv_layers)))
    rig_rest=tuple((b.name,b.parent.name if b.parent else None,tuple(map(tuple,b.matrix_local))) for b in rig.data.bones)
    f0,f1=act.frame_range
    if f1<=f0:
        raise ValueError('Clip has no motion span')
    statistics=[]
    guards=[]
    for fraction in cfg['samples']:
        frame=f0+fraction*(f1-f0)
        scene.frame_set(math.floor(frame),subframe=frame%1)
        dep=bpy.context.evaluated_depsgraph_get()
        all_pts=[]
        for o in meshes:
            ev=o.evaluated_get(dep)
            data=ev.to_mesh()
            try:
                all_pts.append([ev.matrix_world@v.co for v in data.vertices])
            finally:
                ev.to_mesh_clear()
        pts=all_pts[meshes.index(mesh)]
        length_diff=sorted(abs((pts[i]-pts[j]).length/base-1) for i,j,base in edge_lengths)
        local_tris=[triangles[i] for i in local]
        tree=BVHTree.FromPolygons(pts,local_tris,all_triangles=True,epsilon=0.)
        overlaps={(min(local[i],local[j]),max(local[i],local[j])) for i,j in tree.overlap(tree)
                  if i<j and not neighbors[local[i]] & neighbors[local[j]]}
        local_ids=set(local)
        whole=BVHTree.FromPolygons(pts,triangles,all_triangles=True,epsilon=0.)
        rim=BVHTree.FromPolygons(pts,[triangles[i] for i in bordering],all_triangles=True,epsilon=0.)
        cross={(min(bordering[i],j),max(bordering[i],j)) for i,j in rim.overlap(whole)
               if not neighbors[bordering[i]] & neighbors[j] and not (bordering[i] in local_ids and j in local_ids)}
        statistics.append(dict(pairs=len(overlaps),faces=len(local),affected=len({i for pair in overlaps for i in pair}),
            strain=length_diff[math.ceil(.95*len(length_diff))-1] if length_diff else 0))
        guards.append((all_pts,cross))
    return statistics,guards,topology,rig_rest,region,meshes.index(mesh), (f1-f0)*scene.render.fps_base/scene.render.fps


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path)
    p.add_argument('spec',type=Path)
    p.add_argument('report',type=Path)
    p.add_argument('--candidate',type=Path)
    p.add_argument('--auto-candidate',type=Path)
    a=p.parse_args(sys.argv[sys.argv.index('--')+1:])
    if a.candidate and a.auto_candidate:
        p.error('Choose an authored candidate or an automatic morph trial')
    if a.report.exists() or (a.auto_candidate and a.auto_candidate.exists()):
        p.error('Choose a new report path')
    cfg=json.loads(a.spec.read_text(encoding='utf-8-sig'))
    if type(cfg['radius']) not in (int,float) or not math.isfinite(cfg['radius']) or cfg['radius']<=0:
        p.error('radius must be positive finite Blender world units')
    # 17 evenly spaced real clip samples, including held-out poses; no custom
    # sample filtering that could hide neighboring regressions.
    cfg['samples']=[i/16 for i in range(17)]
    doc={'schema':1,'status':'review','samples':cfg['samples']}
    try:
        from export_quality import glb_document
        for asset in (a.source,a.candidate):
            if asset and [x.get('name') for x in glb_document(asset).get('animations',[])] != [cfg['clip']]:
                raise ValueError('Exactly one named reviewed GLB animation is required')
        ref=read(a.source,cfg)
        doc['source']=ref[0]
        doc['source_sha256']=hashlib.sha256(a.source.read_bytes()).hexdigest()
        doc['status'],doc['reason']=decide(ref[0])
        if a.auto_candidate and doc['status']=='review' and doc['reason'].startswith('severe intersection'):
            from joint_morph import mute_trial
            mute_trial(a.source,a.auto_candidate,cfg)
            a.candidate=a.auto_candidate
            doc['automatic_trial']='mute one pre-existing corrective morph'
        if a.candidate:
            cand=read(a.candidate,cfg)
            doc['candidate']=cand[0]
            doc['candidate_sha256']=hashlib.sha256(a.candidate.read_bytes()).hexdigest()
            doc['status'],doc['reason']=decide(ref[0],cand[0])
            if doc['status']=='eligible':
                g,h=(glb_document(x) for x in (a.source,a.candidate))
                # v1 only permits structurally identical shading declarations
                # and byte-identical embedded images.
                def shading(asset,d):
                    data=asset.read_bytes()
                    from glb_data import parse_glb_header
                    _, json_length = parse_glb_header(data[:20])
                    base = 28 + json_length
                    def image_bytes(im):
                        v=d['bufferViews'][im['bufferView']]
                        s=base+v.get('byteOffset',0)
                        return im.get('mimeType'),data[s:s+v['byteLength']]
                    return ([d.get(k,[]) for k in ('materials','textures','samplers')], [image_bytes(im) for im in d.get('images',[])])
                if ref[2:6]!=cand[2:6] or abs(ref[6]-cand[6])>.001 or shading(a.source,g)!=shading(a.candidate,h):
                    raise ValueError('candidate changes rest geometry, skin, UVs, shading, rig or clip length')
                region,idx=ref[4:6]
                limit=cfg['radius']*.0001
                for j,((av,ac),(bv,bc)) in enumerate(zip(ref[1],cand[1])):
                    if bc-ac:
                        raise ValueError('candidate adds intersections between the joint and adjacent surfaces')
                    for k,(u,v) in enumerate(zip(av,bv)):
                        if len(u)!=len(v) or any((x-y).length>limit for i,(x,y) in enumerate(zip(u,v))
                            if j==0 or k!=idx or i not in region):
                            raise ValueError('candidate moves neutral or out-of-region vertices')
    except (ValueError, KeyError, TypeError, IndexError, OSError, StopIteration, RuntimeError, AssertionError) as err:
        doc.update(status='review',reason=str(err) or type(err).__name__)
    a.report.write_text(json.dumps(doc,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(doc['status'],doc['reason'])


if __name__=='__main__':
    main()
