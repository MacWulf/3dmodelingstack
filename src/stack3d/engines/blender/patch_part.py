"""Blender-only localized editing and post-export checks, in world coordinates."""

import hashlib
import json
import shutil
import sys
from collections import Counter
from pathlib import Path

import bmesh
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def load(file):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(file), merge_vertices=True)
    objects = list(bpy.context.scene.objects)
    meshes = [o for o in objects if o.type == "MESH"]
    if (
        len(meshes) != 1
        or any(o.type == "ARMATURE" or o.animation_data for o in objects)
        or meshes[0].data.shape_keys
    ):
        raise ValueError("Repair one static part at a time")
    obj = meshes[0]
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    world = obj.matrix_world.copy()
    obj.parent = None
    obj.data.transform(world)
    obj.matrix_world.identity()
    obj.data.update()
    return obj


def inside(p):
    return all(lo <= v <= hi for lo, v, hi in zip(bounds[0], p, bounds[1]))


def rounded(values):
    return tuple(round(x, 5) for x in values)


def materials(mesh):
    result = []
    for m in mesh.materials:
        if not m or not m.node_tree:
            raise ValueError("Expected PBR materials")
        nodes = m.node_tree.nodes
        p = next(x for x in nodes if x.type == "BSDF_PRINCIPLED")
        textures = []
        for node in nodes:
            if node.type == "TEX_IMAGE" and node.image:
                import numpy as np

                data = np.empty(len(node.image.pixels), dtype=np.float32)
                node.image.pixels.foreach_get(data)
                textures.append(hashlib.sha256(data.tobytes()).hexdigest())
        result.append(
            (
                rounded(p.inputs["Base Color"].default_value),
                round(p.inputs["Metallic"].default_value, 5),
                round(p.inputs["Roughness"].default_value, 5),
                tuple(sorted(textures)),
            )
        )
    return result


def unaffected(mesh):
    mats = materials(mesh)
    mesh.calc_loop_triangles()
    faces = Counter()
    for face in mesh.loop_triangles:
        verts = [mesh.vertices[v].co for v in face.vertices]
        if all(map(inside, verts)):
            continue
        uv = tuple(mesh.uv_layers)
        corners = tuple(
            sorted(
                (rounded(p), tuple(rounded(layer.data[i].uv) for layer in uv))
                for p, i in zip(verts, face.loops)
            )
        )
        faces[corners, mats[face.material_index] if mats else None] += 1
    if not faces:
        raise ValueError("Scope must leave unrelated faces for comparison")
    return faces


def welded(mesh):
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=1e-7)
    bm.normal_update()
    return bm


def patch(obj):
    mesh = obj.data
    bm = welded(mesh)
    selected = {f for f in bm.faces if all(inside(v.co) for v in f.verts)}
    if not selected:
        raise ValueError("Repair scope does not contain a complete face")
    if req["remove"]:
        rim = {
            e
            for f in selected
            for e in f.edges
            if any(g not in selected for g in e.link_faces)
        }
        if not rim:
            raise ValueError(
                "No cut boundary. Do not remove isolated components silently"
            )
        bmesh.ops.delete(bm, geom=list(selected), context="FACES")
        selected = set(bmesh.ops.holes_fill(bm, edges=list(rim), sides=0)["faces"])
        if not selected:
            raise ValueError("Cannot close local cut")
        selected = set(bmesh.ops.triangulate(bm, faces=list(selected))["faces"]) | {
            f for f in selected if f.is_valid
        }
        for layer in bm.loops.layers.uv.values():
            for f in selected:
                for loop in f.loops:
                    adjacent = next(
                        (x for x in loop.vert.link_loops if x.face not in selected),
                        None,
                    )
                    if adjacent:
                        loop[layer].uv = adjacent[layer].uv
    if req["smooth"]:
        interior = {
            v
            for f in selected
            for v in f.verts
            if all(g in selected for g in v.link_faces)
        }
        if not interior and not req["remove"]:
            raise ValueError("No interior vertices for smoothing")
        for _ in range(req["smooth"]):
            bmesh.ops.smooth_vert(
                bm,
                verts=list(interior),
                factor=0.35,
                use_axis_x=True,
                use_axis_y=True,
                use_axis_z=True,
            )
    if req["color"]:
        m = bpy.data.materials.new("Local repair")
        m.use_nodes = True
        tex=m.node_tree.nodes.new("ShaderNodeTexImage")
        tex.image=bpy.data.images.new("Repair swatch", width=8, height=8)
        tex.image.generated_color=(*req["color"],1)
        tex.image.pack()
        bsdf=m.node_tree.nodes.get("Principled BSDF")
        m.node_tree.links.new(tex.outputs["Color"],bsdf.inputs["Base Color"])
        mesh.materials.append(m)
        for f in selected:
            f.material_index = len(mesh.materials) - 1
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()


def validate(mesh):
    mesh.calc_loop_triangles()
    count = len(mesh.loop_triangles)
    if not 0 < count <= req["budget"]:
        raise ValueError(f"Part budget exceeded: {count} / {req['budget']}")
    if any(f.area <= 1e-14 for f in mesh.loop_triangles):
        raise ValueError("Degenerate triangles")
    bm = welded(mesh)
    try:
        if (
            not bm.faces
            or any(not e.is_manifold or not e.is_contiguous for e in bm.edges)
            or any(not v.is_manifold for v in bm.verts)
        ):
            raise ValueError("Non-manifold, open or inconsistent part")
        bm.faces.ensure_lookup_table()
        tree = BVHTree.FromBMesh(bm)
        if any(
            i < j and not set(bm.faces[i].verts).intersection(bm.faces[j].verts)
            for i, j in tree.overlap(tree)
        ):
            raise ValueError("Self-intersecting part")
        return count
    finally:
        bm.free()


def anchors(mesh):
    tree = BVHTree.FromPolygons(
        [v.co for v in mesh.vertices], [list(f.vertices) for f in mesh.polygons]
    )
    distances = [tree.find_nearest(Vector(p))[3] for p in req["joins"]]
    if any(inside(p) for p in req["joins"]) or max(distances) > req["tolerance"]:
        raise ValueError("Attachment landmark inside scope or away from surface")
    return distances


request = Path(sys.argv[sys.argv.index("--") + 1])
req = json.loads(request.read_text())
bounds = req["bounds"]
folder = request.parent
out = folder / "piece.glb"
original = load(req["original"])
baseline = unaffected(original.data)
before = anchors(original.data)
if req["method"] == "import":
    shutil.copyfile(folder / "submitted.glb", out)
else:
    patch(original)
    bpy.ops.export_scene.gltf(
        filepath=str(out), export_format="GLB", use_selection=True
    )
candidate = load(out)
triangles = validate(candidate.data)
if baseline != unaffected(candidate.data):
    raise ValueError("Unrelated geometry, UV or material changed")
after = anchors(candidate.data)
report = dict(
    source_attempt=req["source_attempt"],
    source_digest=req["source_digest"],
    sha256=hashlib.sha256(out.read_bytes()).hexdigest(),
    triangles=triangles,
    budget=req["budget"],
    unchanged_triangles=sum(baseline.values()),
    join_distances_before=before,
    join_distances_after=after,
    topology="closed, consistent, no nonadjacent BVH overlaps",
)
(folder / "patch_report.json").write_text(json.dumps(report, indent=2))
