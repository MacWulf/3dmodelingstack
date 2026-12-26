"""Bake reviewed local rotations, armature-space IK offsets and shape keys."""
import json
from pathlib import Path
import sys

import bpy
from mathutils import Euler, Quaternion, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from export_action import export_action


def bake(rig, scene, layers):
    rotations, goals, constraints = {}, {}, {}
    driven = set()
    for row in layers:
        t = row["target"]
        name = t["name"]
        bone = rig.pose.bones[name]
        if t["kind"] == "rotation":
            rotations.setdefault(name, {})[t["axis"]] = row["values"]
            continue
        if name not in goals:
            chain = [bone, *bone.parent_recursive][:t["chain"]]
            if len(chain) != t["chain"] or driven.intersection(chain):
                raise ValueError(f"Short or overlapping IK chain at {name}")
            driven.update(chain)
            empty = bpy.data.objects.new("Goal " + name, None)
            scene.collection.objects.link(empty)
            constraint = bone.constraints.new("IK")
            constraint.chain_count = len(chain)
            constraint.use_stretch = False
            constraint.target = empty
            constraints[name] = constraint
            goals[name] = {}
        goals[name][t["axis"]] = row["values"]
    if any(b.name in rotations for b in driven):
        raise ValueError("An IK chain cannot also receive direct rotations")

    def vector(axes, i):
        return [axes[k][i] if k in axes else 0. for k in "xyz"]

    previous = {}
    for i in range(scene.frame_end + 1):
        scene.frame_set(i)
        poses = {name: Euler(vector(axes, i), "XYZ").to_quaternion()
                 for name, axes in rotations.items()}
        for name, q in poses.items():
            rig.pose.bones[name].rotation_quaternion = q
        if constraints:
            for bone in driven:
                bone.rotation_quaternion = Quaternion()
            for name, c in constraints.items():
                rest = rig.data.bones[name].tail_local
                c.target.location = rig.matrix_world @ (rest + Vector(vector(goals[name], i)))
                c.mute = False
            bpy.context.view_layer.update()
            # Sample evaluated IK into local FK before removing solver objects.
            for bone in driven:
                local = rig.convert_space(pose_bone=bone, matrix=bone.matrix,
                                          from_space="POSE", to_space="LOCAL")
                poses[bone.name] = local.to_quaternion()
            for c in constraints.values():
                c.mute = True
        for name, q in poses.items():
            if name in previous and previous[name].dot(q) < 0:
                q.negate()
            previous[name] = q
            bone = rig.pose.bones[name]
            bone.rotation_quaternion = q
            bone.keyframe_insert("rotation_quaternion", frame=i, group=name)
    for name, c in constraints.items():
        empty = c.target
        rig.pose.bones[name].constraints.remove(c)
        bpy.data.objects.remove(empty, do_unlink=True)
    return rig.animation_data


def main(src, plan, out):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(src))
    scene = bpy.context.scene
    scene.render.fps = round(plan["fps"])
    scene.render.fps_base = scene.render.fps / plan["fps"]
    scene.frame_start, scene.frame_end = 0, plan["count"] - 1
    if bpy.data.actions:
        raise ValueError("Expected static GLB")
    bones, shapes = [], {}
    for row in plan["layers"]:
        t = row["target"]
        if t["kind"] != "morph":
            bones.append(row)
            continue
        mesh = scene.objects[t["mesh"]]
        keys = mesh.data.shape_keys
        if not keys or keys.key_blocks.get(t["name"]) in (None, keys.reference_key):
            raise ValueError(f"Unknown morph on {mesh.name}: {t['name']}")
        key = keys.key_blocks[t["name"]]
        for frame, value in enumerate(row["values"]):
            key.value = value
            key.keyframe_insert("value", frame=frame)
        shapes[keys.name] = keys.animation_data
    actions = list(shapes.values())
    if bones:
        rig, = [obj for obj in scene.objects if obj.type == "ARMATURE"]
        for bone in rig.pose.bones:
            bone.rotation_mode = "QUATERNION"
        actions.append(bake(rig, scene, bones))
    scene.frame_set(0)
    bpy.ops.object.select_all(action="SELECT")
    export_action(out, "Capture", actions)


if __name__ == "__main__":
    src, plan_path, out = map(Path, sys.argv[sys.argv.index("--") + 1:])
    main(src, json.loads(plan_path.read_text(encoding="utf-8")), out)
