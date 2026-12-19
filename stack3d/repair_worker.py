"""Static mesh repair in Blender: remesh, simplify, unwrap and rebake PBR.

This is a candidate generator, not a visual-quality acceptance gate.
Original source files are read-only; results are written to a new version.
"""
import json
from pathlib import Path
import sys
import bpy
import bmesh
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parent))
from blender_worker import report, previews, export_model
from mesh_quality import diagnose, diagnostic_image, untangle_small_crossings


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
    if mode in {"mr", "normal"}:
        image.colorspace_settings.name="Non-Color"
    node.image=image
    for n in nt.nodes:
        n.select=False
    node.select=True
    nt.nodes.active=node
    for tree,bsdf,emit in source_nodes:
        if mode=="color":
            connect(tree,bsdf.inputs["Base Color"],emit.inputs["Color"])
        elif mode=="mr":
            combine=tree.nodes.new("ShaderNodeCombineColor")
            combine.mode="RGB"
            combine.inputs[0].default_value=1
            connect(tree,bsdf.inputs["Roughness"],combine.inputs[1])
            connect(tree,bsdf.inputs["Metallic"],combine.inputs[2])
            tree.links.new(combine.outputs[0],emit.inputs["Color"])
    active(target);source.select_set(True)
    scene=bpy.context.scene
    scene.render.engine="CYCLES";scene.cycles.device="CPU";scene.cycles.samples=1
    scene.render.bake.use_selected_to_active=True
    scene.render.bake.cage_extrusion=extent*cage
    scene.render.bake.max_ray_distance=extent*max_ray
    scene.render.bake.margin=8
    print(f"Baking {name}",flush=True)
    bpy.ops.object.bake(type="NORMAL" if mode == "normal" else "EMIT")
    image.file_format="PNG";image.pack()
    return node


def fill_bake_holes(base, packed, loops, padding, despeckle):
    """Use the dedicated hit channel. Preserve valid black colors and existing samples."""
    width, height = packed.size
    colors = np.empty(width * height * 4, dtype=np.float32)
    material = colors.copy()
    base.pixels.foreach_get(colors)
    packed.pixels.foreach_get(material)
    colors = colors.reshape(height, width, 4)
    material = material.reshape(height, width, 4)
    covered = material[:, :, 0] > .5
    samples = np.clip((np.asarray(loops) * [width, height]).astype(int), 0, [width - 1, height - 1])
    initial = float(covered[samples[:, 1], samples[:, 0]].mean())
    changed = 0
    if despeckle:
        # A speckle is a center pixel surrounded by four valid, mutually similar colors.
        # Requiring agreement around the center preserves boundaries between materials.
        rgb = colors[:, :, :3]
        neighbors = np.stack((rgb[:-2, 1:-1], rgb[2:, 1:-1], rgb[1:-1, :-2], rgb[1:-1, 2:]))
        center = rgb[1:-1, 1:-1]
        median = np.median(neighbors, axis=0)
        spread = (neighbors.max(axis=0) - neighbors.min(axis=0)).max(axis=2)
        distance = np.abs(center - median).max(axis=2)
        valid = covered[1:-1, 1:-1] & covered[:-2, 1:-1] & covered[2:, 1:-1]
        valid &= covered[1:-1, :-2] & covered[1:-1, 2:]
        isolated = valid & (spread < .11) & (distance > .2)
        center[isolated] = median[isolated]
        changed = int(isolated.sum())
    for _ in range(padding):
        previous = covered.copy()
        for dst, src in ((np.s_[1:, :], np.s_[:-1, :]), (np.s_[:-1, :], np.s_[1:, :]),
                         (np.s_[:, 1:], np.s_[:, :-1]), (np.s_[:, :-1], np.s_[:, 1:])):
            missing = ~covered[dst] & previous[src]
            colors[dst][missing] = colors[src][missing]
            material[dst][missing] = material[src][missing]
            covered[dst][missing] = True
    if padding or changed:
        base.pixels.foreach_set(colors.ravel())
        packed.pixels.foreach_set(material.ravel())
        base.update()
        packed.update()
    return {"hit_fraction": initial,
            "filled_fraction": float(covered[samples[:, 1], samples[:, 0]].mean()),
            "samples": len(samples), "despeckled_pixels": changed}


def repair_regions(target, max_faces, fill_sides, local_smooth):
    vertex_ids = set()
    if local_smooth:
        # Diagnose welds a copy and its indices can differ at UV seams. Use world positions
        # to identify the corresponding vertices without editing unaffected regions.
        _, points, triangles, regions = diagnose(target)
        vertex_ids = {tuple(round(value, 6) for value in points[index])
                      for face in regions["self_intersection"] | regions["long_thin"]
                      for index in triangles[face]}
    mesh = bmesh.new()
    try:
        mesh.from_mesh(target.data)
        if max_faces:
            unvisited = set(mesh.faces)
            for first in tuple(mesh.faces):
                if first not in unvisited:
                    continue
                unvisited.remove(first)
                pending = [first]
                shell = []
                while pending:
                    face = pending.pop()
                    shell.append(face)
                    for edge in face.edges:
                        for neighbor in edge.link_faces:
                            if neighbor in unvisited:
                                unvisited.remove(neighbor)
                                pending.append(neighbor)
                if len(shell) <= max_faces:
                    bmesh.ops.delete(mesh, geom=shell, context="FACES")
        if vertex_ids:
            selected = [v for v in mesh.verts if tuple(round(value, 6) for value in
                        target.matrix_world @ v.co) in vertex_ids and v.is_manifold]
            for _ in range(local_smooth):
                bmesh.ops.smooth_vert(mesh, verts=selected, factor=.25, use_axis_x=True,
                                      use_axis_y=True, use_axis_z=True)
        if fill_sides:
            boundary = [edge for edge in mesh.edges if edge.is_boundary]
            bmesh.ops.holes_fill(mesh, edges=boundary, sides=fill_sides)
        bmesh.ops.recalc_face_normals(mesh, faces=list(mesh.faces))
        mesh.to_mesh(target.data)
    finally:
        mesh.free()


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
    if method in {"solid_remesh", "solid_voxel"}:
        mod=target.modifiers.new("Solid reconstruction","REMESH")
        mod.mode="SMOOTH";mod.octree_depth=req["depth"];mod.scale=0.9
        mod.use_remove_disconnected=False  # do not silently remove accessories
        mod.use_smooth_shade=False
        bpy.ops.object.modifier_apply(modifier=mod.name)
        target.data.validate()
    if method in {"voxel_remesh", "solid_voxel"}:
        target.data.remesh_voxel_size=extent*req["voxel_fraction"]
        target.data.remesh_voxel_adaptivity=req.get("adaptivity", 0)
        target.data.use_remesh_preserve_volume=True
        target.data.use_remesh_preserve_attributes=False
        bpy.ops.object.voxel_remesh()
        target.data.validate()
    elif method not in {"decimate", "solid_remesh", "rebake", "cleanup"}:
        raise ValueError("Unknown repair strategy")
    if req.get("smooth_iterations"):
        modifier = target.modifiers.new("Light reconstruction smoothing", "SMOOTH")
        modifier.factor = .55
        modifier.iterations = req["smooth_iterations"]
        bpy.ops.object.modifier_apply(modifier=modifier.name)
    reconstructed=report()
    target.data.calc_loop_triangles()
    original_count=len(target.data.loop_triangles)
    if not original_count:raise ValueError("Repair reconstruction is empty")
    if method != "rebake":
        if req.get("quadriflow"):
            previous_polygons = len(target.data.polygons)
            bpy.ops.object.quadriflow_remesh(target_faces=max(100, req["target_triangles"] // 2),
                                            use_preserve_sharp=True, use_preserve_boundary=True)
            if len(target.data.polygons) == previous_polygons:
                raise ValueError("QuadriFlow left the reconstructed mesh unchanged")
        elif method != "cleanup" and original_count > req["target_triangles"]:
            mod=target.modifiers.new("Simplify","DECIMATE")
            mod.ratio=min(1.,req["target_triangles"]/original_count)
            bpy.ops.object.modifier_apply(modifier=mod.name)
        mod=target.modifiers.new("Triangulate","TRIANGULATE")
        bpy.ops.object.modifier_apply(modifier=mod.name)
        target.data.validate()
        if req.get("trim_faces") or req.get("fill_sides") or req.get("local_smooth"):
            repair_regions(target, req["trim_faces"], req["fill_sides"], req.get("local_smooth", 0))
        if req.get("untangle"):
            untangle_small_crossings(target, req["untangle"])
        for f in target.data.polygons:
            f.use_smooth=True
    topo=topology(target)
    active(target)
    if method != "rebake":
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=1.15192,island_margin=0.012)
        bpy.ops.object.mode_set(mode="OBJECT")
    elif not target.data.uv_layers.active:
        raise ValueError("Texture-only repair requires existing UVs")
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
    coverage = None
    if req.get("capture_diagnostics"):
        uv = target.data.uv_layers.active.uv
        target.data.calc_loop_triangles()
        # One interior sample per triangle, so the bake margin cannot dominate the measurement.
        samples = [sum((uv[i].vector for i in tri.loops), uv[tri.loops[0]].vector * 0) / 3
                   for tri in target.data.loop_triangles]
        coverage = fill_bake_holes(base.image, packed.image, samples, req.get("texture_padding", 0),
                                   req.get("despeckle", False))
        for node, name in ((base, "base-color.png"), (packed, "metallic-roughness.png")):
            node.image.filepath_raw = str(out / name)
            node.image.save()
            node.image.pack()
    bsdf=next(n for n in nt.nodes if n.type=="BSDF_PRINCIPLED")
    nt.links.new(base.outputs["Color"],bsdf.inputs["Base Color"])
    separate=nt.nodes.new("ShaderNodeSeparateColor")
    nt.links.new(packed.outputs["Color"],separate.inputs["Color"])
    nt.links.new(separate.outputs["Green"],bsdf.inputs["Roughness"])
    nt.links.new(separate.outputs["Blue"],bsdf.inputs["Metallic"])
    if req.get("normal_map"):
        # Restore the source BSDFs so any existing normal inputs participate.
        for tree, shader, emission in source_nodes:
            tree.links.new(shader.outputs[0], next(n for n in tree.nodes
                           if n.type == "OUTPUT_MATERIAL" and n.is_active_output).inputs["Surface"])
        normal = bake_map(source, target, source_nodes, material, "Tangent normal", req["texture_size"],
                          "normal", extent, req["cage_fraction"], req["ray_fraction"])
        normal.image.filepath_raw = str(out / "normal.png")
        normal.image.save()
        normal.image.pack()
        normal_map = nt.nodes.new("ShaderNodeNormalMap")
        normal_map.inputs["Strength"].default_value = req.get("normal_strength", 1)
        nt.links.new(normal.outputs["Color"], normal_map.inputs["Color"])
        nt.links.new(normal_map.outputs[0], bsdf.inputs["Normal"])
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
    if req.get("capture_diagnostics"):
        obj = next(o for o in bpy.context.scene.objects if o.type == "MESH")
        diagnostics, points, triangles, regions = diagnose(obj)
        result["geometry_diagnostics"] = diagnostics
        result["regions"] = diagnostic_image(out / "geometry-mask.png", points, triangles, regions)
        result["texture_coverage"] = coverage
    (out/"technical.json").write_text(json.dumps(result,indent=2),encoding="utf-8")


if __name__=="__main__":
    run(json.loads(Path(sys.argv[sys.argv.index("--")+1]).read_text(encoding="utf-8")))
