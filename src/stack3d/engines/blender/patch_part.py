"""Blender-only localized editing and post-export checks, in world coordinates."""

import hashlib
import json
import shutil
import sys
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


def material_value(value):
    if isinstance(value, (bool, str, int)):
        return value
    if isinstance(value, float):
        return round(value, 6)
    try:
        return rounded(value)
    except TypeError:
        raise ValueError("Unsupported material property") from None


# The factory glTF importer uses a small known shader vocabulary. Refuse
# unfamiliar semantics rather than accidentally declaring them unchanged.
NODE_FIELDS = {
    "BSDF_PRINCIPLED": (), "OUTPUT_MATERIAL": (),
    "TEX_IMAGE": ("interpolation", "extension", "projection"),
    "UVMAP": ("uv_map",), "TEX_COORD": (), "MAPPING": ("vector_type",),
    "NORMAL_MAP": ("space", "uv_map"), "SEPARATE_COLOR": ("mode",),
    "COMBINE_COLOR": ("mode",), "SEPRGB": (), "COMBRGB": (),
    "MATH": ("operation", "use_clamp"), "VECT_MATH": ("operation",),
    "MIX": ("data_type", "blend_type", "clamp_factor", "clamp_result", "factor_mode"),
    "MIX_RGB": ("blend_type", "use_clamp", "use_alpha"),
    "RGB": (), "VALUE": (), "VERTEX_COLOR": ("layer_name",),
    "ATTRIBUTE": ("attribute_name", "attribute_type"), "GROUP": (),
}


def materials(mesh):
    def fingerprint(node, output=None, seen=()):
        if node.type not in NODE_FIELDS or node.as_pointer() in seen:
            raise ValueError("Unsupported or cyclic material graph: " + node.type)
        seen = (*seen, node.as_pointer())
        values = tuple((k, material_value(getattr(node, k))) for k in NODE_FIELDS[node.type])
        if node.type == "GROUP":
            if not node.node_tree or not node.node_tree.name.startswith("glTF Material Output"):
                raise ValueError("Unsupported material node group")
        if node.type == "TEX_IMAGE":
            if not node.image:
                raise ValueError("Missing material texture")
            import numpy as np
            im = node.image
            data = np.empty(len(im.pixels), dtype=np.float32)
            im.pixels.foreach_get(data)
            values += (tuple(im.size), im.colorspace_settings.name, im.alpha_mode,
                       hashlib.sha256(data.tobytes()).hexdigest())
        if node.type in ("RGB", "VALUE"):
            values += (material_value(node.outputs[0].default_value),)
        sockets = []
        for socket in node.inputs:
            if not socket.enabled:
                continue
            if socket.is_linked:
                if len(socket.links) != 1:
                    raise ValueError("Ambiguous material socket")
                link = socket.links[0]
                value = fingerprint(link.from_node, link.from_socket.identifier, seen)
            elif hasattr(socket, "default_value"):
                value = material_value(socket.default_value)
            else:
                value = None
            sockets.append((socket.identifier, value))
        return node.type, output, values, tuple(sockets)

    result = []
    for m in mesh.materials:
        if not m or not m.node_tree:
            raise ValueError("Expected PBR materials")
        nodes = m.node_tree.nodes
        active = [n for n in nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output]
        if len(active) != 1:
            raise ValueError("Expected one active material output")
        groups = [n for n in nodes if n.type == "GROUP"]
        result.append((m.use_backface_culling, getattr(m, "surface_render_method", None),
                       fingerprint(active[0]), tuple(sorted(fingerprint(n) for n in groups))))
    return result


def unaffected(mesh):
    mats = materials(mesh)
    mesh.calc_loop_triangles()
    faces = []
    colors = sorted(mesh.color_attributes, key=lambda a: a.name)
    if any(a.domain not in ("POINT", "CORNER") for a in colors):
        raise ValueError("Unsupported color attribute domain")
    for face in mesh.loop_triangles:
        verts = [mesh.vertices[v].co for v in face.vertices]
        if all(map(inside, verts)):
            continue
        material=mats[face.material_index] if mats else None
        faces.append(tuple(
            (tuple(p), tuple((str(k),tuple(layer.data[i].uv)) for k,layer in enumerate(mesh.uv_layers)),
             tuple(mesh.corner_normals[i].vector),
             tuple((attr.name, tuple(attr.data[v if attr.domain == "POINT" else i].color)) for attr in colors),
             material)
            for p, i, v in zip(verts, face.loops, face.vertices)
        ))
    if not faces:
        raise ValueError("Scope must leave unrelated faces for comparison")
    return faces


def verify_unaffected(before, after):
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from scope_match import pair_faces
    for a,b,_ in pair_faces(before,after,lambda c:c[:4],lambda row:row,
                              prefer=lambda a,b:a[0][4]==b[0][4]):
        if a[0][4]!=b[0][4]:
            raise ValueError("Unrelated material changed")


def welded(mesh):
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=1e-7)
    bm.normal_update()
    return bm


def untouched_corner_normals(mesh):
    """BMesh rebuilds custom normals; preserve the immutable outside corners."""
    normals = {}
    for face in mesh.polygons:
        coords = [mesh.vertices[v].co for v in face.vertices]
        if all(map(inside, coords)):
            continue
        keys = tuple(rounded(p) for p in coords)
        oriented = min(keys[i:] + keys[:i] for i in range(len(keys)))
        for p, loop in zip(keys, face.loop_indices):
            key = (oriented, p)
            if key in normals:
                raise ValueError("Ambiguous untouched face normals")
            normals[key] = tuple(mesh.corner_normals[loop].vector)
    return normals


def restore_corner_normals(mesh, before):
    result = [tuple(n.vector) for n in mesh.corner_normals]
    for face in mesh.polygons:
        coords = [mesh.vertices[v].co for v in face.vertices]
        if all(map(inside, coords)):
            continue
        keys = tuple(rounded(p) for p in coords)
        oriented = min(keys[i:] + keys[:i] for i in range(len(keys)))
        for p, loop in zip(keys, face.loop_indices):
            result[loop] = before[(oriented, p)]
    mesh.normals_split_custom_set(result)


def patch(obj):
    mesh = obj.data
    normals = untouched_corner_normals(mesh)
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
    restore_corner_normals(mesh, normals)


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


def main():
    global req, bounds
    request = Path(sys.argv[sys.argv.index("--") + 1])
    req = json.loads(request.read_text())
    bounds = req["bounds"]
    folder = request.parent
    out = folder / "piece.glb"
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from raw_scope import RawSurface, preserve_or_verify
    from scope_match import orientation
    raw_source = RawSurface(req["original"])
    # Refuse an unprovable outside source before spending work on a patch.
    for row in raw_source.outside(bounds):
        orientation(tuple(c[0] for c in row))
    original = load(req["original"])
    baseline = unaffected(original.data)
    before = anchors(original.data)
    if req["method"] == "import":
        shutil.copyfile(folder / "submitted.glb", out)
    else:
        patch(original)
        bpy.ops.export_scene.gltf(
            filepath=str(out), export_format="GLB", use_selection=True,
            export_tangents=raw_source.has_tangents,
        )
        # Blender discards imported tangent accessors. Restore the original
        # outside tangent basis into the actual exported BIN bytes, then audit.
        preserve_or_verify(raw_source, RawSurface(out), bounds, transfer=True)
    raw_final = RawSurface(out)
    tangent_corners = preserve_or_verify(raw_source, raw_final, bounds)
    candidate = load(out)
    triangles = validate(candidate.data)
    verify_unaffected(baseline, unaffected(candidate.data))
    after = anchors(candidate.data)
    report = dict(
        source_attempt=req["source_attempt"],
        source_digest=req["source_digest"],
        sha256=hashlib.sha256(out.read_bytes()).hexdigest(),
        triangles=triangles,
        budget=req["budget"],
        unchanged_triangles=len(baseline),
        unchanged_raw_tangent_corners=tangent_corners,
        zero_tangent_vertices=raw_final.zero_tangent_vertices,
        tangent_review="Zero tangent vectors are retained, not repaired automatically; inspect normal maps.",
        raw_scope="verified final GLB bytes for oriented geometry, UV, normal/color, tangent basis and texture sampler/binding; unsupported rendering extensions/attributes rejected",
        join_distances_before=before,
        join_distances_after=after,
        topology="closed, consistent, no nonadjacent BVH overlaps",
    )
    (folder / "patch_report.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
