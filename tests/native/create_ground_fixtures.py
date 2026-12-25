"""Small controlled stress rigs (not animal realism examples). 6 legs/tripod gait and 2 legs + wing chains/landing."""

import bpy, math, json, sys
from mathutils import Vector, Quaternion, Matrix
from pathlib import Path
import numpy as np


def create(kind):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.fps = 24
    data = bpy.data.armatures.new(kind)
    arm = bpy.data.objects.new(kind, data)
    sc.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    arm.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    specs = {}
    chain = {}

    def bone(name, p, q, parent=None):
        b = data.edit_bones.new(name)
        b.head = p
        b.tail = q
        if parent:
            b.parent = data.edit_bones[parent]
        specs[name] = (Vector(p), Vector(q))

    bone("Root", (0, 0, 0.62), (0, 0, 0.82))
    if kind == "insect":
        for sign, side in [(-1, "R"), (1, "L")]:
            for i, y in enumerate([-0.35, 0, 0.35]):
                n = f"{side}{i}"
                pts = [
                    (sign * 0.20, y, 0.58),
                    (sign * 0.43, y + 0.08, 0.65),
                    (sign * 0.57, y + 0.12, 0.29),
                    (sign * 0.73, y + 0.20, 0.06),
                ]
                names = [n + "Coxa", n + "Femur", n + "Tibia", n + "Tarsus"]
                par = "Root"
                for k in range(3):
                    bone(names[k], pts[k], pts[k + 1], par)
                    par = names[k]
                bone(names[-1], pts[-1], (sign * 0.76, y + 0.22, 0.06), par)
                chain[names[-1]] = names[:-1]
    else:
        for sign, side in [(-1, "R"), (1, "L")]:
            pts = [
                (sign * 0.14, 0.06, 0.55),
                (sign * 0.17, -0.04, 0.32),
                (sign * 0.18, 0.12, 0.17),
                (sign * 0.20, -0.02, 0.06),
            ]
            names = [side + "Hip", side + "Knee", side + "Ankle", side + "Toe"]
            par = "Root"
            for k in range(3):
                bone(names[k], pts[k], pts[k + 1], par)
                par = names[k]
            bone(names[-1], pts[-1], (sign * 0.20, -0.15, 0.06), par)
            chain[names[-1]] = names[:-1]
            pts = [
                (sign * 0.2, 0, 0.70),
                (sign * 0.75, 0.04, 0.68),
                (sign * 1.25, 0.25, 0.58),
            ]
            bone(side + "Wing1", pts[0], pts[1], "Root")
            bone(side + "Wing2", pts[1], pts[2], side + "Wing1")
    bpy.ops.object.mode_set(mode="OBJECT")
    arm.select_set(False)
    objs = []

    def ellipsoid(name, loc, scale, rot=None):
        bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=8, location=loc)
        o = bpy.context.object
        o.scale = scale
        if rot:
            o.rotation_mode = "QUATERNION"
            o.rotation_quaternion = rot
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        vg = o.vertex_groups.new(name=name)
        vg.add(list(range(len(o.data.vertices))), 1, "REPLACE")
        mat = bpy.data.materials.new(name)
        mat.diffuse_color = (
            (0.17, 0.40, 0.48, 1)
            if name == "Root"
            else ((0.7, 0.38, 0.16, 1) if "Wing" in name else (0.24, 0.35, 0.45, 1))
        )
        o.data.materials.append(mat)
        objs.append(o)

    ellipsoid(
        "Root",
        (0, 0, 0.65),
        (0.26, 0.55, 0.23) if kind == "insect" else (0.26, 0.37, 0.28),
    )
    for n, (p, q) in specs.items():
        if n == "Root":
            continue
        if n.endswith(("Tarsus", "Toe")):
            ellipsoid(n, p, (0.085, 0.10, 0.06))
            continue
        d = q - p
        scale = (
            (0.075, 0.075, d.length / 2 + 0.03)
            if "Wing" not in n
            else (0.08, 0.23, d.length / 2 + 0.03)
        )
        ellipsoid(
            n, (p + q) / 2, scale, Vector((0, 0, 1)).rotation_difference(d.normalized())
        )
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.object.join()
    mesh = bpy.context.object
    mesh.name = kind + "_mesh"
    mod = mesh.modifiers.new("Armature", "ARMATURE")
    mod.object = arm
    mesh.parent = arm

    def rotate_world(b, q):
        b.rotation_quaternion = (
            b.bone.matrix_local.to_quaternion().inverted()
            @ q
            @ b.bone.matrix_local.to_quaternion()
        )

    for f in range(61):
        for pb in arm.pose.bones:
            pb.rotation_mode = "QUATERNION"
            pb.rotation_quaternion = Quaternion()
            pb.location = (0, 0, 0)
        t = f / 60
        if kind == "insect":
            z = -0.035 - 0.015 * math.cos(4 * math.pi * t)
            for i, (foot, names) in enumerate(chain.items()):
                # Alternating deliberately noisy support/swing. Real six chains, not a realistic animation.
                swing = max(
                    0, math.sin(4 * math.pi * t + ((i % 3 + (i // 3)) % 2) * math.pi)
                )
                sign = 1 if foot.startswith("L") else -1
                rotate_world(
                    arm.pose.bones[names[0]],
                    Quaternion(Vector((0, 1, 0)), -sign * 0.20 * swing),
                )
                rotate_world(
                    arm.pose.bones[names[1]],
                    Quaternion(
                        Vector((1, 0, 0)),
                        0.18 * math.cos(4 * math.pi * t + i * math.pi),
                    ),
                )
            mode = "walk"
        else:
            # Airborne until 65%, then settle deliberately slightly below floor. Wings continue independently.
            z = 0.45 * (1 - min(1, t / 0.65)) - 0.035 * max(0, (t - 0.65) / 0.35)
            for sign, side in [(-1, "R"), (1, "L")]:
                rotate_world(
                    arm.pose.bones[side + "Wing1"],
                    Quaternion(
                        Vector((0, 1, 0)),
                        sign * 0.65 * math.sin(10 * math.pi * t) * max(0, 1 - t),
                    ),
                )
                rotate_world(
                    arm.pose.bones[side + "Wing2"],
                    Quaternion(
                        Vector((0, 1, 0)),
                        sign * 0.35 * math.sin(10 * math.pi * t - 0.5) * max(0, 1 - t),
                    ),
                )
                rotate_world(
                    arm.pose.bones[side + "Knee"],
                    Quaternion(Vector((1, 0, 0)), 0.20 * max(0, 1 - t / 0.65)),
                )
            mode = "explicit"
        b = arm.pose.bones["Root"]
        b.location = b.bone.matrix_local.to_quaternion().inverted() @ Vector((0, 0, z))
        for pb in arm.pose.bones:
            pb.keyframe_insert(data_path="rotation_quaternion", frame=f, group=pb.name)
            pb.keyframe_insert(data_path="location", frame=f, group=pb.name)
    sc.frame_start = 0
    sc.frame_end = 60
    sc.frame_set(0)
    path = Path(sys.argv[sys.argv.index("--") + 1]) / ("fixture-" + kind + ".glb")
    path.with_suffix(".json").write_text(
        json.dumps(
            {
                "chains": chain,
                "mode": mode,
                "support_windows": {foot: [[1.625, 2.5]] for foot in chain}
                if mode == "explicit"
                else {},
                "sample_factors": [1, 2, 4, 8],
            },
            indent=2,
        )
    )
    bpy.ops.export_scene.gltf(
        filepath=str(path.resolve()),
        export_format="GLB",
        export_animations=True,
        export_force_sampling=True,
    )


for k in ["insect", "bird"]:
    create(k)
