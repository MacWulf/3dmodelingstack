"""Blender-side geometry diagnostics. Welding only affects the analysis copy."""
import math
from collections import Counter
import bmesh
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def crossing_pairs(points, triangles):
    tree = BVHTree.FromPolygons(points, triangles, all_triangles=True)
    indices = [set(triangle) for triangle in triangles]
    return {(a, b) for a, b in tree.overlap(tree)
            if a < b and indices[a].isdisjoint(indices[b])}


def untangle_small_crossings(obj, passes):
    """Try bounded sub-millimeter-relative motion on a few persistent intersecting faces."""
    data = obj.data
    _, points, triangles, _ = diagnose(obj)
    if len(triangles) > 60000:
        return
    scale = max(obj.dimensions)
    crossings = crossing_pairs(points, triangles)
    if not crossings or len(crossings) > 12:
        return
    before = [point.copy() for point in points]
    for _ in range(passes):
        trial_result = None
        incident = sorted({face for pair in crossings for face in pair})
        for face in incident:
            ids = triangles[face]
            old = [points[index] for index in ids]
            normal = (old[1] - old[0]).cross(old[2] - old[0]).normalized()
            best_count = len(trial_result[0]) if trial_result else len(crossings)
            for step in (.0004, -.0004, .0008, -.0008, .0016, -.0016):
                proposed = [point + normal * scale * step for point in old]
                if max((new - before[index]).length for new, index in zip(proposed, ids)) > scale * .002:
                    continue
                for index, position in zip(ids, proposed):
                    points[index] = position
                trial = crossing_pairs(points, triangles)
                if len(trial) < best_count:
                    trial_result = (trial, ids, proposed)
                    best_count = len(trial)
                for index, position in zip(ids, old):
                    points[index] = position
                if not best_count:
                    break
            if not best_count:
                break
        if trial_result is None:
            break
        crossings, ids, proposed = trial_result
        for index, position in zip(ids, proposed):
            points[index] = position
        if not crossings:
            break
    matched = {tuple(round(v, 6) for v in old): new for old, new in zip(before, points)
               if (old - new).length > 1e-10}
    inverse = obj.matrix_world.inverted()
    for vertex in data.vertices:
        point = tuple(round(v, 6) for v in obj.matrix_world @ vertex.co)
        if point in matched:
            vertex.co = inverse @ matched[point]
    data.update()


def diagnose(obj, scan_limit=60000):
    mesh = bmesh.new()
    try:
        mesh.from_mesh(obj.data)
        if not mesh.faces or any(not all(math.isfinite(x) for x in v.co) for v in mesh.verts):
            raise ValueError("Geometry must contain finite faces")
        size = max(max(v.co[axis] for v in mesh.verts) - min(v.co[axis] for v in mesh.verts)
                   for axis in range(3))
        if not size:
            raise ValueError("Mesh extent is zero")
        bmesh.ops.remove_doubles(mesh, verts=list(mesh.verts), dist=size * 1e-6)
        bmesh.ops.triangulate(mesh, faces=list(mesh.faces))
        mesh.verts.index_update()
        mesh.faces.index_update()
        regions = {name: set() for name in (
            "boundary", "nonmanifold", "winding", "degenerate", "detached_small",
            "long_thin", "self_intersection")}
        edge_counts = Counter()
        for edge in mesh.edges:
            kind = None
            if edge.is_boundary:
                kind = "boundary"
            elif not edge.is_manifold:
                kind = "nonmanifold"
            elif not edge.is_contiguous:
                kind = "winding"
            if kind:
                edge_counts[kind] += 1
                regions[kind].update(f.index for f in edge.link_faces)
        points = [obj.matrix_world @ v.co for v in mesh.verts]
        triangles = [tuple(v.index for v in f.verts) for f in mesh.faces]
        face_sizes = []
        unseen = set(mesh.faces)
        while unseen:
            first = unseen.pop()
            stack = [first]
            component = {first.index}
            while stack:
                for edge in stack.pop().edges:
                    for face in edge.link_faces:
                        if face in unseen:
                            unseen.remove(face)
                            component.add(face.index)
                            stack.append(face)
            face_sizes.append(len(component))
            if len(component) <= max(3, len(triangles) // 2000):
                regions["detached_small"].update(component)
        for face in mesh.faces:
            area = face.calc_area()
            longest = max(e.calc_length() for e in face.edges)
            if area <= size ** 2 * 1e-12:
                regions["degenerate"].add(face.index)
            elif longest > size * .025 and longest ** 2 / area > 100:
                regions["long_thin"].add(face.index)
        crossings = None
        if len(triangles) <= scan_limit:
            pairs = crossing_pairs(points, triangles)
            crossings = len(pairs)
            for first, second in pairs:
                regions["self_intersection"].update((first, second))
        metrics = {
            "triangles": len(triangles),
            "boundary_edges": edge_counts["boundary"],
            "nonmanifold_edges": edge_counts["nonmanifold"],
            "winding_edges": edge_counts["winding"],
            "components": len(face_sizes),
            "component_triangle_counts": sorted(face_sizes, reverse=True)[:30],
            "degenerate_faces": len(regions["degenerate"]),
            "long_thin_faces": len(regions["long_thin"]),
            "detached_small_faces": len(regions["detached_small"]),
            "intersection_pairs": crossings,
        }
        return metrics, points, triangles, regions
    finally:
        mesh.free()


def diagnostic_image(path, points, triangles, regions):
    """Orthographic X/Z and Y/Z masks with issue locations at triangle centers."""
    coordinates = np.asarray(points, dtype=np.float32)
    centers = coordinates[np.asarray(triangles)].mean(axis=1)
    lo, hi = coordinates.min(axis=0), coordinates.max(axis=0)
    scale = 216 / max(hi - lo)
    size = 240
    colors = {
        "boundary": (.1, .6, 1, 1), "nonmanifold": (1, .3, .04, 1),
        "winding": (.83, .4, 1, 1), "degenerate": (1, 1, 0, 1),
        "detached_small": (.05, 1, .4, 1), "long_thin": (1, .6, .05, 1),
        "self_intersection": (1, .04, .1, 1),
    }
    canvas = np.zeros((size, size * 2, 4), dtype=np.float32)
    canvas[:, :, :] = (.025, .025, .025, 1)
    for panel, axis in enumerate((0, 1)):
        xs = np.rint((centers[:, axis] - (lo[axis] + hi[axis]) / 2) * scale + 120).astype(int)
        ys = np.rint((centers[:, 2] - lo[2]) * scale + 12).astype(int)
        xs += size * panel
        canvas[ys, xs] = (.22, .22, .22, 1)
        for name, ids in regions.items():
            ids = list(ids)
            for x, y in ((0, 0), (1, 0), (0, 1), (-1, 0), (0, -1)):
                canvas[ys[ids] + y, xs[ids] + x] = colors[name]
    image = bpy.data.images.new("Diagnostic mask", width=size * 2, height=size)
    image.pixels.foreach_set(canvas.ravel())
    image.filepath_raw = str(path)
    image.file_format = "PNG"
    image.save()
    bpy.data.images.remove(image)
    return {key: {"faces": len(value), "examples": sorted(value)[:100]}
            for key, value in regions.items()}


def silhouette(obj, bounds, resolution=48):
    """Ray-cast an occupancy mask in four directions on a shared world grid."""
    mesh = obj.data
    mesh.calc_loop_triangles()
    tree = BVHTree.FromPolygons([obj.matrix_world @ v.co for v in mesh.vertices],
                               [tuple(t.vertices) for t in mesh.loop_triangles], all_triangles=True)
    lo, hi = (Vector(x) for x in bounds)
    span = max(hi - lo)
    center = (hi + lo) / 2
    projections = []
    for dx, dy in ((0, -1), (1, 0), (1, -1), (1, 1)):
        camera = Vector((dx, dy, 0)).normalized()
        horizontal = Vector((-camera.y, camera.x, 0))
        hits = []
        for row in range(resolution):
            z = (row + .5 - resolution / 2) / resolution * span * 1.15
            for column in range(resolution):
                x = (column + .5 - resolution / 2) / resolution * span * 1.15
                origin = center + camera * span * 2 + horizontal * x + Vector((0, 0, z))
                hits.append(int(tree.ray_cast(origin, -camera, span * 4)[0] is not None))
        projections.append(hits)
    return projections


def silhouette_iou(first, second):
    return [sum(a and b for a, b in zip(left, right)) / max(1, sum(a or b for a, b in zip(left, right)))
            for left, right in zip(first, second)]


def silhouette_regions(reference, candidate, resolution=48):
    """Localize silhouette loss/gain in front projection regions relative to the source."""
    original = np.asarray(reference[0], dtype=bool).reshape(resolution, resolution)
    repaired = np.asarray(candidate[0], dtype=bool).reshape(resolution, resolution)
    rows = np.flatnonzero(original.any(axis=1))
    if not len(rows):
        return {}
    bottom, top = rows[0], rows[-1] + 1
    columns = np.flatnonzero(original.any(axis=0))
    middle = int(round((columns[0] + columns[-1] + 1) / 2))
    height = top - bottom
    head = bottom + round(height * .76)
    hip = bottom + round(height * .46)
    width = columns[-1] - columns[0] + 1
    shoulder = round(width * .18)
    regions = {
        "head": (slice(head, top), slice(None)),
        "torso": (slice(hip, head), slice(middle - shoulder, middle + shoulder)),
        "front_left_arm_side": (slice(hip, head), slice(None, middle - shoulder)),
        "front_right_arm_side": (slice(hip, head), slice(middle + shoulder, None)),
        "front_left_leg_side": (slice(bottom, hip), slice(None, middle)),
        "front_right_leg_side": (slice(bottom, hip), slice(middle, None)),
    }
    return {name: {"source_pixels": int(original[area].sum()),
                   "source_pixels_lost": int((original[area] & ~repaired[area]).sum()),
                   "candidate_pixels_added": int((~original[area] & repaired[area]).sum())}
            for name, area in regions.items()}
