"""Non-destructive pre-rig edits and a template fallback for upright A-pose bipeds."""

import json
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix

source, dest, mode = sys.argv[sys.argv.index("--") + 1 :]
out = Path(dest)
options = json.loads((out / "controls.json").read_text(encoding="utf-8-sig"))
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=source, merge_vertices=True)
scene = bpy.context.scene
if any(o.type == "ARMATURE" for o in scene.objects):
    raise ValueError("Use an unrigged source")
objects = {o.name: o for o in scene.objects if o.type == "MESH"}
if not objects:
    raise ValueError("No mesh")
for o in objects.values():
    world = o.matrix_world.copy()
    o.parent = None
    o.data = o.data.copy()
    o.data.name = "Stack3D__" + o.name
    o.data.transform(world, shape_keys=True)
    o.matrix_world = Matrix.Identity(4)
    o.data.update()
for o in list(scene.objects):
    if o.type != "MESH":
        bpy.data.objects.remove(o, do_unlink=True)
bpy.context.view_layer.update()
metrics = {"objects": {}}


def coords(o):
    return np.array([list(v.co) for v in o.data.vertices])


def vector(a):
    x = np.asarray(a, float)
    if x.shape != (3,) or not np.isfinite(x).all():
        raise ValueError("Expected finite xyz")
    return x


def region(row):
    lo, hi = map(vector, row["bounds"])
    if any(lo >= hi):
        raise ValueError("Empty region")

    def inside(p):
        return bool(((lo <= p) & (p <= hi)).all())

    return inside


def finish():
    if not any(options.get(k) for k in ("materials", "subdivide", "morphs")):
        raise ValueError("Specify a targeted edit")
    metrics["edits"] = []
    for row in options.get("subdivide", []):
        mesh = objects[row["object"]].data
        if mesh.shape_keys:
            raise ValueError("Refine geometry before morphs")
        mask = region(row)
        bm = bmesh.new()
        bm.from_mesh(mesh)
        edges = [e for e in bm.edges if all(mask(np.array(v.co)) for v in e.verts)]
        if not edges:
            raise ValueError("No edges in bend region")
        bmesh.ops.subdivide_edges(
            bm, edges=edges, cuts=1, use_grid_fill=True, smooth=0.25
        )
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        bm.to_mesh(mesh)
        bm.free()
        mesh.update()
        metrics["edits"].append({"subdivided": len(edges)})
    for row in options.get("materials", []):
        mesh = objects[row["object"]].data
        mask = region(row)
        replace = {}
        count = 0
        for f in mesh.polygons:
            if not mask(np.array(f.center)):
                continue
            i = f.material_index
            if i not in replace:
                mat = mesh.materials[i].copy()
                mat.name = row["name"]
                node = next(
                    n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"
                )
                for key in ("Metallic", "Roughness"):
                    val = float(row[key.lower()])
                    if not 0 <= val <= 1:
                        raise ValueError("PBR values must be in [0,1]")
                    socket = node.inputs[key]
                    for link in list(socket.links):
                        mat.node_tree.links.remove(link)
                    socket.default_value = val
                replace[i] = len(mesh.materials)
                mesh.materials.append(mat)
            f.material_index = replace[i]
            count += 1
        if not count:
            raise ValueError("Material region missed")
        metrics["edits"].append({"material": row["name"], "faces": count})
    for row in options.get("morphs", []):
        o = objects[row["object"]]
        if not o.data.shape_keys:
            o.shape_key_add(name="Basis")
        if row["name"] in o.data.shape_keys.key_blocks:
            raise ValueError("Duplicate morph")
        key = o.shape_key_add(name=row["name"], from_mix=False)
        points = coords(o)
        delta = np.zeros_like(points)
        for field in row["fields"]:
            radius = vector(field["radius"])
            if any(radius <= 0):
                raise ValueError("Positive radii required")
            t = np.sum(((points - vector(field["center"])) / radius) ** 2, axis=1)
            delta += np.maximum(0, 1 - t[:, None]) ** 2 * vector(field["offset"])
        count = int(np.any(delta != 0, axis=1).sum())
        if not count:
            raise ValueError("Morph missed")
        for vertex, p in zip(key.data, points + delta):
            vertex.co = p
        metrics["edits"].append({"morph": key.name, "vertices": count})


def rig():
    # Coordinates are fractions of body height, centered on the stance midline.
    body = (
        objects[options["body"]]
        if "body" in options
        else objects.get("body")
        or max(objects.values(), key=lambda o: np.ptp(coords(o)[:, 2]))
    )
    cloud = coords(body)
    low, high = cloud.min(0), cloud.max(0)
    h = float(options.get("height", high[2] - low[2]))
    if not np.isfinite(h) or h <= 0:
        raise ValueError("Invalid reference height")
    center = (high + low) * 0.5
    center[2] = low[2]
    base = vector(options.get("origin", center))
    joints = {}

    def add(name, a, b, parent=None):
        if name in joints or parent and parent not in joints or len(name.encode()) > 60:
            raise ValueError("Invalid chain " + name)
        joints[name] = (vector(a), vector(b), parent)

    def z(level):
        return (0, 0, level)

    add("pelvis", z(0.51), z(0.56))
    add("spine_01", z(0.56), z(0.63), "pelvis")
    add("spine_02", z(0.63), z(0.70), "spine_01")
    add("spine_03", z(0.70), z(0.79), "spine_02")
    add("neck_01", z(0.79), z(0.86), "spine_03")
    add("Head", z(0.86), z(0.99), "neck_01")
    for sign, side in [(1, "_l"), (-1, "_r")]:

        def chain(parent, names, points, side=side, sign=sign):
            for name, start, end in zip(names, points, points[1:]):
                add(
                    name + side,
                    (sign * start[0], *start[1:]),
                    (sign * end[0], *end[1:]),
                    parent,
                )
                parent = name + side

        chain(
            "spine_03",
            ["clavicle", "upperarm", "lowerarm", "hand"],
            [
                z(0.785),
                (0.11, 0, 0.785),
                (0.19, 0, 0.63),
                (0.25, -0.01, 0.50),
                (0.28, -0.015, 0.42),
            ],
        )
        chain(
            "pelvis",
            ["thigh", "calf", "foot", "ball"],
            [
                (0.057, 0, 0.51),
                (0.065, -0.015, 0.28),
                (0.07, 0, 0.05),
                (0.07, -0.075, 0.016),
                (0.07, -0.115, 0.016),
            ],
        )
    mapping = {k: k for k in joints}
    for entry in options.get("chains", []):
        add(entry["name"], entry["start"], entry["end"], entry["parent"])
    for k, row in options.get("bones", {}).items():
        joints[k] = (vector(row[0]), vector(row[1]), joints[k][2])
    arm = bpy.data.armatures.new("Humanoid")
    obj = bpy.data.objects.new("Rig", arm)
    scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode="EDIT")
    for name, (a, b, parent) in joints.items():
        bone = arm.edit_bones.new(name)
        if np.linalg.norm(b - a) < 1e-5:
            raise ValueError("Zero length bone")
        bone.head = base + a * h
        bone.tail = base + b * h
        if parent:
            bone.parent = arm.edit_bones[parent]
    bpy.ops.object.mode_set(mode="OBJECT")
    rigid = {"glasses": "Head", "hair": "Head"}
    if options.get("rigid", {}).keys() - objects.keys():
        raise ValueError("Missing rigid object")
    rigid.update(options.get("rigid", {}))
    names = list(joints)
    for name, o in objects.items():
        o.vertex_groups.clear()
        if name in rigid:
            bone = rigid[name]
            if bone not in joints:
                raise ValueError("Unknown carrier " + bone)
            o.vertex_groups.new(name=bone).add(
                list(range(len(o.data.vertices))), 1, "REPLACE"
            )
        else:
            groups = [o.vertex_groups.new(name=k) for k in names]
            points = (coords(o) - base) / h
            # Keep disconnected hands from picking up the nearby thigh. Named
            # garment panels must not catch the swinging wrist on either side.
            family = name.removesuffix("_mirrored")
            side = "_l" if np.median(points[:, 0]) >= 0 else "_r"
            scope = {
                "hand": ["lowerarm" + side, "hand" + side],
                "arm": ["upperarm" + side, "lowerarm" + side, "hand" + side],
                "foot": ["calf" + side, "foot" + side, "ball" + side],
                "leg": ["thigh" + side, "calf" + side, "foot" + side, "ball" + side],
                "head": ["Head", "neck_01"],
                "garment": [
                    "pelvis",
                    "spine_01",
                    "spine_02",
                    "spine_03",
                    "thigh_l",
                    "thigh_r",
                ],
                "loincloth": ["pelvis", "thigh_l", "thigh_r"],
            }.get(family, [])
            allowed = set(options.get("influences", {}).get(name, scope))
            if allowed - joints.keys():
                raise ValueError("Unknown weighted joint")
            for key, (_, _, parent) in joints.items():
                if key not in mapping and parent in allowed:
                    allowed.add(key)
            smooth = len(points) * len(names) <= 8000000
            matrix = (
                np.zeros((len(points), len(names)), dtype=np.float32)
                if smooth
                else None
            )
            for start in range(0, len(points), 8192):
                v = points[start : start + 8192]
                dist = []
                for k, (a, b, _) in joints.items():
                    axis = b - a
                    t = np.clip((v - a) @ axis / (axis @ axis), 0, 1)
                    d = np.linalg.norm(v - a - t[:, None] * axis, axis=1)
                    if k.endswith(("_l", "_r")):
                        x = v[:, 0] * (1 if k.endswith("_l") else -1)
                        d += np.clip(-x, 0, 0.1) * 2
                    if allowed and k not in allowed:
                        d[:] = np.inf
                    dist.append(d)
                d = np.stack(dist, axis=1)
                nearest = np.argpartition(d, 3, axis=1)[:, :4]
                weights = (np.take_along_axis(d, nearest, axis=1) + 0.012) ** -5
                weights /= weights.sum(axis=1, keepdims=True)
                if smooth:
                    np.put_along_axis(
                        matrix[start : start + len(v)], nearest, weights, axis=1
                    )
                else:
                    for i, (ix, w) in enumerate(zip(nearest, weights)):
                        for j, val in zip(ix, w):
                            if val:
                                groups[j].add([start + i], float(val), "REPLACE")
            if smooth:
                # Diffuse on the surface, then reduce to four influences for GLB.
                edges = np.array(
                    [list(e.vertices) for e in o.data.edges], dtype=int
                ).reshape(-1, 2)
                src, dst = np.vstack((edges, edges[:, ::-1])).T
                degree = np.maximum(1, np.bincount(src, minlength=len(points)))[:, None]
                for _ in range(4):
                    total = np.zeros_like(matrix)
                    for i in range(0, len(src), 16384):
                        np.add.at(total, src[i : i + 16384], matrix[dst[i : i + 16384]])
                    matrix[:] = 0.5 * matrix + 0.5 * total / degree
                for i, row in enumerate(matrix):
                    ix = np.argpartition(-row, 3)[:4]
                    total = row[ix].sum()
                    for j in ix:
                        if row[j] > 0:
                            groups[j].add([i], float(row[j] / total), "REPLACE")
        o.parent = obj
        o.modifiers.new("Skin", "ARMATURE").object = obj
    metrics.update(
        origin=list(base),
        height=h,
        bones={k: [list(a), list(b), p] for k, (a, b, p) in joints.items()},
        rig="A-pose template; inspect joints before accepting",
    )
    (out / "mapping.json").write_text(json.dumps({"map": mapping}))


if mode == "finish":
    finish()
elif mode == "rig":
    rig()
else:
    raise ValueError("Unknown mode")
for name, o in objects.items():
    p = coords(o)
    metrics["objects"][name] = {
        "vertices": len(p),
        "bounds": [p.min(0).tolist(), p.max(0).tolist()],
    }
(out / "metrics.json").write_text(json.dumps(metrics, indent=2, allow_nan=False))
bpy.ops.file.pack_all()
bpy.ops.wm.save_as_mainfile(filepath=str(out / "result.blend"))
bpy.ops.export_scene.gltf(
    filepath=str(out / "result.glb"),
    export_format="GLB",
    export_animations=False,
    export_morph=True,
)
