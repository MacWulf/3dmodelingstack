"""Static mesh repair in Blender: remesh, simplify, unwrap and rebake PBR.

This is a candidate generator, not a visual-quality acceptance gate.
Original source files are read-only; results are written to a new version.
"""
import json
from pathlib import Path
import sys
import bpy
import bmesh

sys.path.insert(0,str(Path(__file__).resolve().parent))
from blender_worker import report, previews, export_model


def active(obj):
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active=obj


def load_static(path):
    before=set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(path),merge_vertices=True)
    created=set(bpy.data.objects)-before
    meshes=[o for o in created if o.type=="MESH"]
    if len(meshes)!=1 or any(o.type=="ARMATURE" for o in created) or meshes[0].data.shape_keys:
        raise ValueError("Repair currently requires one static mesh without a rig or morph targets")
    return meshes[0]


def topology(obj):
    bm=bmesh.new()
    try:
        bm.from_mesh(obj.data)
        seen=set()
        sizes=[]
        for v in bm.verts:
            if v in seen:
                continue
            stack=[v];seen.add(v);count=0
            while stack:
                x=stack.pop();count+=1
                for e in x.link_edges:
                    y=e.other_vert(x)
                    if y not in seen:
                        seen.add(y);stack.append(y)
            sizes.append(count)
        return {"boundary_edges":sum(e.is_boundary for e in bm.edges),
                "nonmanifold_edges":sum(not e.is_manifold and not e.is_boundary for e in bm.edges),
                "vertex_components":len(sizes),"largest_component_vertices":max(sizes,default=0)}
    finally:
        bm.free()


def connect(nt, src, dst):
    for link in list(dst.links):
        nt.links.remove(link)
    if src.is_linked:
        nt.links.new(src.links[0].from_socket,dst)
    else:
        dst.default_value=src.default_value


def prepare_source_bake(source):
    result=[]
    for mat in source.data.materials:
        if not mat or not mat.use_nodes:
            raise ValueError("Source must have Principled PBR materials")
        nt=mat.node_tree
        bsdfs=[n for n in nt.nodes if n.type=="BSDF_PRINCIPLED"]
        output=next((n for n in nt.nodes if n.type=="OUTPUT_MATERIAL" and n.is_active_output),None)
        if len(bsdfs)!=1 or output is None:
            raise ValueError("Source material must have one Principled BSDF and active output")
        bsdf=bsdfs[0]
        emission=nt.nodes.new("ShaderNodeEmission")
        nt.links.new(emission.outputs[0],output.inputs["Surface"])
        result.append((nt,bsdf,emission))
    if not result:
        raise ValueError("No source materials")
    return result


def bake_map(source, target, source_nodes, material, name, size, mode, extent, cage, max_ray):
    nt=material.node_tree
    node=nt.nodes.new("ShaderNodeTexImage")
    image=bpy.data.images.new(name,width=size,height=size,alpha=False)
    if mode=="mr":
        image.colorspace_settings.name="Non-Color"
    node.image=image
    for n in nt.nodes:
        n.select=False
    node.select=True
    nt.nodes.active=node
    for tree,bsdf,emit in source_nodes:
        if mode=="color":
            connect(tree,bsdf.inputs["Base Color"],emit.inputs["Color"])
        else:
            combine=tree.nodes.new("ShaderNodeCombineColor")
            combine.inputs["Red"].default_value=1
            connect(tree,bsdf.inputs["Roughness"],combine.inputs["Green"])
            connect(tree,bsdf.inputs["Metallic"],combine.inputs["Blue"])
            tree.links.new(combine.outputs[0],emit.inputs["Color"])
    active(target);source.select_set(True)
    scene=bpy.context.scene
    scene.render.engine="CYCLES";scene.cycles.device="CPU";scene.cycles.samples=1
    scene.render.bake.use_selected_to_active=True
    scene.render.bake.cage_extrusion=extent*cage
    scene.render.bake.max_ray_distance=extent*max_ray
    scene.render.bake.margin=8
    print(f"Baking {name}",flush=True)
    bpy.ops.object.bake(type="EMIT")
    image.file_format="PNG";image.pack()
    return node


def run(req):
    out=Path(req["output"]);out.mkdir(parents=True,exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    target=load_static(req.get("geometry") or req["input"]);target.name="Repair candidate"
    before=report()
    active(target)
    bpy.ops.object.transform_apply(location=False,rotation=True,scale=True)
    extent=max(target.dimensions)
    if extent<=0:raise ValueError("Empty geometry")
    method=req["method"]
    if method=="solid_voxel":
        # Weld split UV vertices on the reconstruction copy only.
        bm=bmesh.new()
        try:
            bm.from_mesh(target.data)
            bmesh.ops.remove_doubles(bm,verts=list(bm.verts),dist=extent*1e-6)
            bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
            bm.to_mesh(target.data)
        finally:
            bm.free()
        target.data.update()
    if method in ("solid_remesh","solid_voxel"):
        mod=target.modifiers.new("Solid reconstruction","REMESH")
        mod.mode="SMOOTH";mod.octree_depth=req["depth"];mod.scale=0.9
        mod.use_remove_disconnected=False  # do not silently remove accessories
        mod.use_smooth_shade=False
        bpy.ops.object.modifier_apply(modifier=mod.name)
        target.data.validate()
    if method in ("voxel_remesh","solid_voxel"):
        target.data.remesh_voxel_size=max(target.dimensions)*req["voxel_fraction"]
        target.data.use_remesh_preserve_volume=method=="voxel_remesh"
        target.data.use_remesh_preserve_attributes=False
        bpy.ops.object.voxel_remesh()
        target.data.validate()
    elif method not in ("decimate","solid_remesh"):
        raise ValueError("Unknown repair strategy")
    reconstructed=report()
    target.data.calc_loop_triangles()
    original_count=len(target.data.loop_triangles)
    if not original_count:raise ValueError("Repair reconstruction is empty")
    mod=target.modifiers.new("Simplify","DECIMATE")
    mod.ratio=min(1.,req["target_triangles"]/original_count)
    bpy.ops.object.modifier_apply(modifier=mod.name)
    mod=target.modifiers.new("Triangulate","TRIANGULATE")
    bpy.ops.object.modifier_apply(modifier=mod.name)
    target.data.validate()
    for f in target.data.polygons:
        f.use_smooth=True
    topo=topology(target)
    active(target)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=1.15192,island_margin=0.012)
    bpy.ops.object.mode_set(mode="OBJECT")
    # Keep an intermediate candidate for failure inspection.
    bpy.ops.export_scene.gltf(filepath=str(out/"repair-geometry.glb"),export_format="GLB",use_selection=True)
    source=load_static(req["input"])
    source_nodes=prepare_source_bake(source)
    target.data.materials.clear()
    material=bpy.data.materials.new("Rebaked PBR")
    material.use_nodes=True;target.data.materials.append(material)
    nt=material.node_tree
    base=bake_map(source,target,source_nodes,material,"Base color",req["texture_size"],"color",
                  extent,req["cage_fraction"],req["ray_fraction"])
    packed=bake_map(source,target,source_nodes,material,"Metallic roughness",req["texture_size"],"mr",
                    extent,req["cage_fraction"],req["ray_fraction"])
    bsdf=next(n for n in nt.nodes if n.type=="BSDF_PRINCIPLED")
    nt.links.new(base.outputs["Color"],bsdf.inputs["Base Color"])
    separate=nt.nodes.new("ShaderNodeSeparateColor")
    nt.links.new(packed.outputs["Color"],separate.inputs["Color"])
    nt.links.new(separate.outputs["Green"],bsdf.inputs["Roughness"])
    nt.links.new(separate.outputs["Blue"],bsdf.inputs["Metallic"])
    bpy.data.objects.remove(source,do_unlink=True)
    bpy.data.orphans_purge(do_recursive=True)
    active(target)
    final=report()
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=str(out/"asset.blend"))
    export_model(out/"asset.glb")
    previews(out)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(out/"asset.glb"))
    after=report()
    result={"source":before,"reconstructed":reconstructed,"repaired":final,"roundtrip":after,
            "repair_topology":topo,"repair_method":method,"target_triangles":req["target_triangles"],
            "render_views":["front.png","back.png","side.png","threequarter.png"],
            "lods":[],"lod_metrics":{}}
    (out/"technical.json").write_text(json.dumps(result,indent=2),encoding="utf-8")


if __name__=="__main__":
    run(json.loads(Path(sys.argv[sys.argv.index("--")+1]).read_text(encoding="utf-8")))
