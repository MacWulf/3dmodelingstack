"""Separate a head from one coherent mesh with shared seam positions and weights."""
import argparse
import json
import math
from pathlib import Path
import sys

import bmesh
import bpy
from mathutils import Vector


def load(source):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(source), merge_vertices=True)
    helpers = {bone.custom_shape for arm in bpy.context.scene.objects if arm.type == "ARMATURE"
               for bone in arm.pose.bones if bone.custom_shape is not None}
    meshes = [obj for obj in bpy.context.scene.objects if obj.type == "MESH" and obj not in helpers]
    if len(meshes) != 1:
        raise ValueError("The coherent split requires one reviewed source mesh")
    if meshes[0].data.shape_keys:
        raise ValueError("Shape keys require a separate transfer before plane splitting")
    return meshes[0]


def face_side(face, distance, tolerance):
    ds = [distance(vertex) for vertex in face.verts]
    if min(ds) < -tolerance and max(ds) > tolerance:
        raise RuntimeError("The cut left a face straddling the review plane")
    return "head" if max(ds) > tolerance else "body"


def split(obj, point, normal, tolerance, radius=None):
    transform = obj.matrix_world.copy()
    local_point = transform.inverted() @ point
    local_normal = (transform.to_3x3().transposed() @ normal).normalized()
    def inside(vertex):
        offset = transform @ vertex.co - point
        return radius is None or (offset - normal * normal.dot(offset)).length < radius

    def distance(vertex):
        return normal.dot(transform @ vertex.co - point) if inside(vertex) else -1.0
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    # One cut gives both sides the same intersection coordinates and interpolation.
    local_tolerance = tolerance / max(transform.to_scale())
    # Raised hands can cross the same plane as the neck. Require a clear
    # radial boundary above the cut so no face is torn or silently discarded.
    geometry = [*bm.verts, *bm.edges, *bm.faces]
    if radius is not None:
        selected = {v for v in bm.verts if inside(v)}
        for face in bm.faces:
            count = sum(v in selected for v in face.verts)
            if 0 < count < len(face.verts) and any(
                normal.dot(transform @ v.co - point) >= -4 * tolerance for v in face.verts
            ):
                raise ValueError("Cut radius crosses the upper surface")
        geometry = [*selected, *(e for e in bm.edges if all(v in selected for v in e.verts)),
                    *(f for f in bm.faces if all(v in selected for v in f.verts))]
    bmesh.ops.bisect_plane(bm, geom=geometry,
                          dist=local_tolerance, plane_co=local_point, plane_no=local_normal)
    side_flags = {face: face_side(face, distance, tolerance * 4) for face in bm.faces}
    seam = bm.verts.layers.int.new("split_seam_id")
    shared = [vertex for vertex in bm.verts
              if abs(distance(vertex)) <= tolerance * 4
              and {side_flags[face] for face in vertex.link_faces} == {"head", "body"}]
    if len(shared) < 3 or len(set(side_flags.values())) != 2:
        raise ValueError("Plane did not split the intended connected surface")
    rigged = any(m.type == "ARMATURE" and m.object for m in obj.modifiers)
    weights = bm.verts.layers.deform.active
    if rigged and (weights is None or any(sum(v[weights].values()) <= 0 for v in shared)):
        raise ValueError("The split produced unweighted seam vertices")
    for index, vertex in enumerate(shared, 1):
        vertex[seam] = index
    objects = {}
    indices = {}
    for part in ("body", "head"):
        copy = bm.copy()
        discard = [face for face in copy.faces if face_side(face, distance, tolerance * 4) != part]
        bmesh.ops.delete(copy, geom=discard, context="FACES")
        mesh = obj.data.copy()
        copy.to_mesh(mesh)
        copy.free()
        mesh.update()
        if not mesh.polygons:
            raise ValueError(f"{part}: empty split output")
        attr = mesh.attributes.get("split_seam_id")
        if not attr:
            raise RuntimeError("Seam identity was not preserved")
        indices[part] = {value.value: i for i, value in enumerate(attr.data) if value.value}
        if len(indices[part]) != len(shared):
            raise RuntimeError(f"{part}: seam points were lost during split")
        meshes_obj = obj.copy()
        meshes_obj.data = mesh
        meshes_obj.name = part
        bpy.context.collection.objects.link(meshes_obj)
        objects[part] = meshes_obj
    bm.free()
    bpy.data.objects.remove(obj, do_unlink=True)
    bpy.context.view_layer.update()
    return objects, indices


def seam_report(objects, pairs):
    rig = [obj for obj in bpy.context.scene.objects if obj.type == "ARMATURE"]
    scene = bpy.context.scene
    action = rig[0].animation_data.action if len(rig)==1 and rig[0].animation_data else None
    if action:
        start, end = action.frame_range
        times = [start + (end - start) * i / 32 for i in range(33)]
    else:
        times = [scene.frame_current]
    max_gap = 0.0
    for sample in times:
        frame = math.floor(sample)
        scene.frame_set(frame, subframe=sample-frame)
        depsgraph = bpy.context.evaluated_depsgraph_get()
        points = {}
        for part, obj in objects.items():
            evaluated = obj.evaluated_get(depsgraph)
            mesh = evaluated.to_mesh()
            try:
                points[part] = {i: evaluated.matrix_world @ mesh.vertices[v].co for i,v in pairs[part].items()}
            finally:
                evaluated.to_mesh_clear()
        max_gap = max(max_gap, max((p - points["head"][i]).length for i, p in points["body"].items()))
    scene.frame_set(round(times[0]))
    return {"paired_seam_vertices": len(pairs["head"]), "poses_measured": len(times),
            "max_gap_asset_units": max_gap, "coverage": "sampled_action" if action else "rest_pose_only"}


def export(path, objects):
    bpy.ops.object.select_all(action="DESELECT")
    for obj in objects:
        obj.select_set(True)
        for mod in obj.modifiers:
            if mod.type == "ARMATURE" and mod.object:
                mod.object.select_set(True)
    bpy.context.view_layer.objects.active = objects[0]
    # Imported GLB animation keys can be fractional at Blender's scene FPS.
    # A geometry-only split must not resample them onto integer scene frames.
    bpy.ops.export_scene.gltf(filepath=str(path), use_selection=True, export_format="GLB",
                              export_animations=True, export_tangents=True, export_force_sampling=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("spec", type=Path, help="Reviewed point and normal in Blender world coordinates")
    parser.add_argument("output_directory", type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    spec = json.loads(args.spec.read_text(encoding="utf-8-sig"))
    point, normal = Vector(spec["point"]), Vector(spec["normal"])
    if len(point) != 3 or len(normal) != 3 or normal.length == 0:
        raise ValueError("A three-dimensional point and nonzero normal are required")
    tolerance = float(spec.get("tolerance", 0.00001))
    if not math.isfinite(tolerance) or tolerance <= 0 or not all(map(math.isfinite, (*point, *normal))):
        raise ValueError("Finite plane and positive tolerance are required")
    obj = load(args.source)
    radius = spec.get("radius")
    if radius is not None and (type(radius) not in (int, float)
                               or not math.isfinite(radius) or radius <= tolerance):
        raise ValueError("Expected a finite positive cut radius larger than tolerance")
    parts, pairs = split(obj, point, normal.normalized(), tolerance, radius)
    report = seam_report(parts, pairs)
    if report["max_gap_asset_units"] > tolerance:
        raise ValueError(f"Seam opened beyond tolerance: {report}")
    args.output_directory.mkdir(parents=True, exist_ok=True)
    (args.output_directory / "seam.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    export(args.output_directory / "character.glb", list(parts.values()))
    export(args.output_directory / "head.glb", [parts["head"]])
    print("SEAM",json.dumps(report))


if __name__ == "__main__":
    main()
