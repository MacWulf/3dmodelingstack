"""Convert the verified ARDY SOMA30 raw motion to Stack3D's retarget clip.

Requires a static target rig and an explicitly reviewed target-to-SOMA bone map.
No automatic anatomy recognition or model download.
"""

import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector


def main():
    source, raw, mapping, output = map(Path, sys.argv[sys.argv.index("--") + 1 :])
    companion = output.with_suffix(".bone-map.json")
    if output.exists() or companion.exists():
        raise ValueError("Use a new motion output")
    cfg = json.loads(mapping.read_text(encoding="utf-8-sig"))
    with np.load(raw, allow_pickle=False) as data:
        names = list(data["names"])
        g = data["global_rot_mats"]
        joints = data["posed_joints"]
        neutral = data["neutral_joints"]
        fps = int(data["fps"])
    if (
        len(names) != 30
        or len(set(names)) != 30
        or names[0] != "Hips"
        or g.ndim != 4
        or g.shape[1:] != (30, 3, 3)
        or joints.shape != (len(g), 30, 3)
        or neutral.shape != (30, 3)
        or fps != 30
        or not 1 < len(g) <= 600
        or not all(np.isfinite(v).all() for v in (g, joints, neutral))
    ):
        raise ValueError("Expected finite SOMA30 output from the pinned adapter")
    if (
        np.max(abs(np.linalg.det(g) - 1)) > 0.01
        or np.max(abs(g @ np.swapaxes(g, -1, -2) - np.eye(3))) > 0.01
    ):
        raise ValueError("Source rotations are not proper orthonormal matrices")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(source.resolve()))
    (rig,) = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]
    mesh = [
        o
        for o in bpy.context.scene.objects
        if o.type == "MESH"
        and any(m.type == "ARMATURE" and m.object == rig for m in o.modifiers)
    ]
    b = rig.data.bones
    mapping = cfg["map"]
    if (
        not mesh
        or set(mapping) - set(b.keys())
        or set(mapping.values()) - set(names)
        or len(set(mapping.values())) != len(mapping)
    ):
        raise ValueError("Review target bone names and unique SOMA mapping")
    (pelvis,) = [name for name, soma in mapping.items() if soma == "Hips"]
    # Blender coordinates are Z-up. The agent must review forward direction.
    C = Matrix(((1, 0, 0), (0, 0, -1), (0, 1, 0)))
    if cfg.get("facing_degrees", 0):
        C = Matrix.Rotation(float(cfg["facing_degrees"]) * np.pi / 180, 3, "Z") @ C
    n = neutral @ np.array(C).T
    # Match the target's actual rest segment to the source rest segment.
    align = {}
    for parent, target_child in cfg.get("segment_alignment", {}).items():
        if (
            parent not in mapping
            or target_child not in mapping
            or b[target_child].parent != b[parent]
        ):
            raise ValueError("Alignment requires mapped adjacent target joints")
        dest = rig.matrix_world.to_3x3() @ (
            b[target_child].head_local - b[parent].head_local
        )
        src = Vector(
            n[names.index(mapping[target_child])] - n[names.index(mapping[parent])]
        )
        if min(dest.length, src.length) < 1e-7:
            raise ValueError("Degenerate alignment segment")
        align[parent] = dest.rotation_difference(src)
    zs = [(o.matrix_world @ v.co).z for o in mesh for v in o.data.vertices]
    h = max(zs) - min(zs)
    root_z = (rig.matrix_world @ b[pelvis].head_local).z
    feet = [names.index("LeftToeBase"), names.index("RightToeBase")]
    source_hip_height = float(n[0, 2] - min(n[feet, 2]))
    if min(h, source_hip_height, root_z - min(zs)) <= 0:
        raise ValueError("Invalid source/target hip scale")
    scale = (root_z - min(zs)) / source_hip_height
    # Retarget tool expects world deltas, and displacement normalized by target height.
    channel = {name: ("pelvis" if name == pelvis else name) for name in mapping}
    if len(set(channel.values())) != len(channel):
        raise ValueError("Reserved pelvis channel collides with another target bone")
    frames = []
    roots = joints[:, 0] @ np.array(C).T
    for i, (G, P) in enumerate(zip(g, roots)):
        rotations = {}
        for name, soma in mapping.items():
            R = (
                C @ Matrix(G[names.index(soma)].tolist()) @ C.transposed()
            ).to_quaternion()
            rotations[channel[name]] = list(R @ align.get(name, Quaternion()))
        delta = (P - roots[0]) * scale
        delta[2] = (P[2] - float(cfg.get("source_floor_z", 0.0))) * scale - (
            root_z - min(zs)
        )
        if not cfg.get("root_travel", False):
            delta[:2] = 0
        frames.append(
            {
                "frame": i,
                "rotations": rotations,
                "pelvis_displacement_by_height": [float(x) for x in delta / h],
            }
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(
            {"name": "ARDY_SOMA30", "fps": fps, "frames": frames}, allow_nan=False
        ),
        encoding="utf-8",
    )
    companion.write_text(
        json.dumps({"map": channel}), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
