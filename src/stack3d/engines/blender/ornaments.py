"""Fit trusted Three.js output to a static Blender host, leaving named parts editable."""

import json
import sys
from pathlib import Path

import bpy
from mathutils import Euler, Matrix, Vector
from mathutils.bvhtree import BVHTree

source, recipes, geometries, folder = map(Path, sys.argv[sys.argv.index("--") + 1 :])
rows = json.loads(recipes.read_text(encoding="utf-8"))
groups = json.loads(geometries.read_text(encoding="utf-8"))
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=str(source))
scene = bpy.context.scene
if any(o.type == "ARMATURE" or o.animation_data for o in scene.objects):
    raise ValueError("Fit only static hosts before rigging")
hosts = {o.name: o for o in scene.objects if o.type == "MESH"}
trees = {}
report = {"rigid": {}, "objects": {}, "warnings": [], "units": "Blender world space"}


def host_tree(name):
    if name not in hosts:
        raise ValueError(f"Unknown host {name}. Available meshes: {list(hosts)}")
    if name not in trees:
        obj = hosts[name]
        verts = [obj.matrix_world @ v.co for v in obj.data.vertices]
        faces = [list(f.vertices) for f in obj.data.polygons]
        trees[name] = (BVHTree.FromPolygons(verts, faces), min(v.y for v in verts))
    return trees[name]


def material(row, lens):
    m = bpy.data.materials.new(row["label"] + ("_lens" if lens else "_metal"))
    m.use_nodes = True
    shader = m.node_tree.nodes.get("Principled BSDF")
    rgb = [(int(row["color"][i : i + 2], 16) / 255) ** 2.2 for i in [1, 3, 5]]
    # Each PBR material must survive the existing textured-export gate.
    tex = m.node_tree.nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.new(m.name + "_albedo", width=4, height=4)
    tex.image.generated_color = (*([0.72, 0.88, 0.95] if lens else rgb), 1)
    tex.image.pack()
    m.node_tree.links.new(tex.outputs["Color"], shader.inputs["Base Color"])
    shader.inputs["Metallic"].default_value = 0 if lens else row["metallic"]
    shader.inputs["Roughness"].default_value = 0.08 if lens else 0.32
    if lens:
        shader.inputs["Alpha"].default_value = 0.035
        if hasattr(m, "blend_method"):
            m.blend_method = "BLEND"
    return m


def mesh_for(row, pieces):
    verts, faces, lenses, uvs = [], [], [], []
    for p in pieces:
        xyz = p["xyz"]
        base = len(verts)
        uvs.extend(zip(*[iter(p["uv"])] * 2))
        verts.extend((x, -z, y) for x, y, z in zip(*[iter(xyz)] * 3))
        indices = p["indices"] or range(len(xyz) // 3)
        for tri in zip(*[iter(indices)] * 3):
            faces.append([base + i for i in tri])
            lenses.append(int(p["lens"]))
    mesh = bpy.data.meshes.new(row["label"])
    mesh.from_pydata(verts, [], faces)
    layer = mesh.uv_layers.new(name="UVMap")
    for loop in mesh.loops:
        layer.data[loop.index].uv = uvs[loop.vertex_index]
    mesh.materials.append(material(row, False))
    if any(lenses):
        mesh.materials.append(material(row, True))
    for f, index in zip(mesh.polygons, lenses):
        f.material_index = index
        f.use_smooth = (
            row["generator"] in {"glasses", "ring", "ornament", "buckle"} and not index
        )
    mesh.update()
    return mesh


front = Vector((0, -1, 0))
for row, pieces in zip(rows, groups, strict=True):
    tree, near = host_tree(row["host"])
    width = row["width"]
    prototype = mesh_for(row, pieces)
    faces = [list(f.vertices) for f in prototype.polygons]
    for i in range(row["count"]):
        name = f"fit_{row['label']}_{i + 1:02}"
        if name in scene.objects:
            raise ValueError(f"Attachment already present: {name}")
        x, z = [a + i * b for a, b in zip(row["anchor"], row["step"])]
        hit, normal, _, _ = tree.ray_cast(Vector((x, near - width, z)), -front)
        if hit is None:
            raise ValueError(
                f"No surface under {name} at {(x, z)}. Recheck front landmarks."
            )
        if normal.dot(front) < 0:
            normal.negate()
        # Keep a frame level across the eyes. Other attachments follow the local surface.
        direction = front if row["generator"] == "glasses" else normal
        orient = (
            front.rotation_difference(direction).to_matrix()
            @ Euler(row["rotation"]).to_matrix()
        )
        local = [orient @ (v.co * width) for v in prototype.vertices]
        candidates = []
        # Permit a small lateral change in the frame and temples without
        # rescaling the head. Prefer original proportions and a close seat.
        scales = (1, 1.04, 1.08, 0.96) if row["generator"] == "glasses" else (1,)
        for scale in scales:
            scaled = [Vector((v.x * scale, v.y, v.z)) for v in local]
            for delta in (
                0,
                0.002,
                0.005,
                0.01,
                0.02,
                0.03,
                0.04,
                0.06,
                0.08,
                0.10,
                0.12,
            ):
                offset = width * (row["clearance"] + delta)
                origin = hit + direction * offset
                verts = [v + origin for v in scaled]
                collisions = len(
                    tree.overlap(BVHTree.FromPolygons(verts, faces, all_triangles=True))
                )
                candidates.append(
                    (
                        collisions,
                        delta + abs(scale - 1) * 0.5,
                        offset,
                        origin,
                        scale,
                        scaled,
                    )
                )
                if not collisions:
                    break
            if not collisions and delta <= 0.02:
                break
        collisions, _, offset, origin, scale, local = min(
            candidates, key=lambda c: c[:2]
        )
        obj = bpy.data.objects.new(name, prototype.copy())
        scene.collection.objects.link(obj)
        # Baking the chosen coordinates preserves shear from world-X scaling of a
        # rotated frame; Blender object TRS cannot represent that matrix exactly.
        for vertex, position in zip(obj.data.vertices, local, strict=True):
            vertex.co = position
        obj.data.update()
        obj.matrix_world = Matrix.Translation(origin)
        saved = [obj.matrix_world @ vertex.co for vertex in obj.data.vertices]
        collisions = len(tree.overlap(BVHTree.FromPolygons(saved, faces, all_triangles=True)))
        gap = min(tree.find_nearest(v)[3] for v in saved)
        report["rigid"][name] = row["bone"]
        report["objects"][name] = {
            "host": row["host"],
            "triangles": len(faces),
            "surface": list(hit),
            "origin": list(origin),
            "width_scale": scale,
            "offset": offset,
            "nearest_vertex_gap": gap,
            "triangle_pairs": collisions,
            "trials": len(candidates),
        }
        if collisions or gap > width * 0.025:
            report["warnings"].append(name + ": review penetration or gap")
bpy.context.view_layer.update()
(folder / "fit.json").write_text(
    json.dumps(report, indent=2, allow_nan=False), encoding="utf-8"
)
bpy.ops.file.pack_all()
bpy.ops.wm.save_as_mainfile(filepath=str(folder / "fitted.blend"))
bpy.ops.export_scene.gltf(
    filepath=str(folder / "fitted.glb"),
    export_format="GLB",
    export_animations=False,
    export_morph=True,
)
