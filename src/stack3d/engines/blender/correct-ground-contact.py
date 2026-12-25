"""Native Blender ground-contact candidate for one reviewed skinned GLB.

No mesh editing or root travel reconstruction. Explicit anatomy; export and
reimport checks are required. The source remains untouched.
"""

import argparse
import itertools
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector


def load(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(Path(path).resolve()))
    sc = bpy.context.scene
    rigs = [o for o in sc.objects if o.type == "ARMATURE"]
    if len(rigs) != 1 or len(bpy.data.actions) != 1:
        raise ValueError("Expected one armature and one animation")
    arm = rigs[0]
    shapes = {b.custom_shape for b in arm.pose.bones if b.custom_shape is not None}
    meshes = [o for o in sc.objects if o.type == "MESH" and o not in shapes]
    if (
        len(meshes) != 1
        or meshes[0].data.shape_keys
        or not any(
            m.type == "ARMATURE" and m.object == arm for m in meshes[0].modifiers
        )
    ):
        raise ValueError(
            "Ground correction currently requires one skinned mesh without morphs"
        )
    if not arm.animation_data or not arm.animation_data.action:
        raise ValueError("Expected an active imported action")
    if any(o.animation_data for o in sc.objects if o != arm):
        raise ValueError("Non-armature animation is not supported")
    # This bake records pose channels only. Dropping object motion would
    # silently freeze horizontal travel even if the height audit passed.
    if any(not curve.data_path.startswith("pose.bones[")
           for curve in action_curves(arm.animation_data.action)):
        raise ValueError("Bake armature object animation into the root bone before correction")
    return sc, arm, meshes


def positions(mesh, eval_=False):
    if eval_:
        mesh = mesh.evaluated_get(bpy.context.evaluated_depsgraph_get())
    data = mesh.data.vertices
    v = np.empty(len(data) * 3, dtype=np.float32)
    data.foreach_get("co", v)
    v = v.reshape(-1, 3)
    mw = np.array(mesh.matrix_world)
    return v @ mw[:3, :3].T + mw[:3, 3]


def update():
    bpy.context.view_layer.update()


def world(a, b):
    return a.matrix_world @ b.matrix


def pos(a, b):
    return world(a, b).translation


def set_world_rot(a, b, q):
    # Assign orientation through pose-space transform without changing own head/scale.
    m = world(a, b)
    p = m.translation
    scale = m.to_scale()
    b.matrix = a.matrix_world.inverted() @ Matrix.LocRotScale(p, q, scale)
    update()


class NativeChain:
    def __init__(self, a, foot, chain):
        self.a = a
        self.foot = a.pose.bones[foot]
        self.bs = [a.pose.bones[n] for n in chain]
        self.rest = [a.matrix_world @ b.bone.head_local for b in self.bs + [self.foot]]
        self.o = bpy.data.objects.new(
            "ContactIK_" + foot, bpy.data.armatures.new("ContactIK_" + foot)
        )
        bpy.context.scene.collection.objects.link(self.o)
        bpy.context.view_layer.objects.active = self.o
        self.o.select_set(True)
        bpy.ops.object.mode_set(mode="EDIT")
        prev = None
        for i, (p, q) in enumerate(zip(self.rest[:-1], self.rest[1:])):
            b = self.o.data.edit_bones.new(str(i))
            b.head = p
            b.tail = q
            if prev:
                b.parent = prev
                b.use_connect = True
            prev = b
        bpy.ops.object.mode_set(mode="OBJECT")
        self.o.select_set(False)
        self.hb = list(self.o.pose.bones)
        self.t = bpy.data.objects.new("ContactTarget_" + foot, None)
        bpy.context.scene.collection.objects.link(self.t)
        self.c = self.hb[-1].constraints.new("IK")
        self.c.target = self.t
        self.c.chain_count = len(self.hb)
        self.c.use_stretch = False
        self.c.iterations = 96
        self.c.influence = 0
        self.dirs = [
            (q - p).normalized() for p, q in zip(self.rest[:-1], self.rest[1:])
        ]

    def solve(self, goal):
        orig = [pos(self.a, b) for b in self.bs + [self.foot]]
        orient = [world(self.a, b).to_quaternion() for b in self.bs + [self.foot]]
        # Align the independent helper chain to the original posed head-to-head segments.
        self.c.influence = 0
        update()
        for i, b in enumerate(self.hb):
            d = (orig[i + 1] - orig[i]).normalized()
            q = (
                self.dirs[i].rotation_difference(d)
                @ b.bone.matrix_local.to_quaternion()
            )
            b.matrix = Matrix.LocRotScale(orig[i], q, Vector((1, 1, 1)))
            update()
        self.t.location = goal
        self.c.influence = 1
        update()
        solved = [b.head.copy() for b in self.hb] + [self.hb[-1].tail.copy()]
        self.c.influence = 0
        update()
        for i, b in enumerate(self.bs):
            d = (orig[i + 1] - orig[i]).normalized()
            e = (solved[i + 1] - solved[i]).normalized()
            set_world_rot(self.a, b, d.rotation_difference(e) @ orient[i])
        set_world_rot(self.a, self.foot, orient[-1])
        return (pos(self.a, self.foot) - goal).length

    def remove(self):
        bpy.data.objects.remove(self.t, do_unlink=True)
        bpy.data.objects.remove(self.o, do_unlink=True)


def pose_save(a):
    return {
        b.name: (b.location.copy(), b.rotation_quaternion.copy(), b.scale.copy())
        for b in a.pose.bones
    }


def pose_set(a, d):
    for b in a.pose.bones:
        b.rotation_mode = "QUATERNION"
        b.location, b.rotation_quaternion, b.scale = d[b.name]
    update()


def contact_regions(a, m, chains, h):
    rest = positions(m)
    names = {g.index: g.name for g in m.vertex_groups}
    out = {}
    for foot, chain in chains.items():
        bs = {foot, *[b.name for b in a.data.bones[foot].children_recursive], chain[-1]}
        idx = np.array(
            [
                v.index
                for v in m.data.vertices
                if sum(g.weight for g in v.groups if names[g.group] in bs) > 0.30
            ],
            dtype=int,
        )
        if not len(idx):
            raise ValueError((foot, "missing weighted region"))
        low = np.min(rest[idx, 2])
        idx = idx[rest[idx, 2] < low + 0.13 * h]
        if not len(idx):
            raise ValueError(foot)
        out[foot] = idx
    return out


def metrics(a, m, regions, chains, floor, h):
    vs = positions(m, True)
    minz = float(vs[:, 2].min())
    heights = np.array([vs[ids, 2].min() for ids in regions.values()])
    # Capture real leg joint head-to-head lengths, not Blender's visual tail convention.
    lens = []
    angles = []
    for ft, ch in chains.items():
        pts = np.array([pos(a, a.pose.bones[n]) for n in ch + [ft]])
        d = np.diff(pts, axis=0)
        lens.extend(np.linalg.norm(d, axis=1))
        for x, y in itertools.pairwise(d):
            angles.append(
                float(
                    np.degrees(
                        np.arccos(
                            np.clip(
                                x @ y / (np.linalg.norm(x) * np.linalg.norm(y)), -1, 1
                            )
                        )
                    )
                )
            )
    return minz, heights, np.array(lens), np.array(angles)


def validate_chains(a, chains):
    if not isinstance(chains, dict) or not chains or len(chains) > 16:
        raise ValueError("Provide 1 to 16 reviewed contact chains")
    used = set()
    for foot, chain in chains.items():
        if (
            not isinstance(chain, list)
            or not 2 <= len(chain) <= 8
            or len(set(chain + [foot])) != len(chain) + 1
        ):
            raise ValueError("Every contact needs 2-8 unique ancestral joints")
        for parent, child in zip(chain, chain[1:] + [foot]):
            p = a.data.bones.get(parent)
            c = a.data.bones.get(child)
            if (
                p is None
                or c is None
                or c.parent != p
                or (c.head_local - p.head_local).length < 1e-7
            ):
                raise ValueError(
                    "Contact chain must follow nonzero direct head-to-head segments"
                )
        if used.intersection(chain + [foot]):
            raise ValueError("Contact chains must not share joints")
        used.update(chain + [foot])
    roots = [b for b in a.pose.bones if b.parent is None]
    if len(roots) != 1 or roots[0].name in used:
        raise ValueError("Expected one separate body root")
    return roots[0]


def action_curves(action):
    if hasattr(action, "fcurves"):
        return list(action.fcurves)
    return [
        fc
        for layer in action.layers
        for strip in layer.strips
        for bag in strip.channelbags
        for fc in bag.fcurves
    ]


class UnsampledSupport(ValueError):
    """Retry at a higher sample density before solving IK."""


def explicit_support(cfg, seconds):
    keys = list(cfg["chains"])
    contact = np.zeros((len(seconds), len(keys)), dtype=bool)
    windows = cfg.get("support_windows")
    if not isinstance(windows, dict) or not any(windows.values()):
        raise ValueError("Provide landing/support intervals or leave flight unmodified")
    for foot, ranges in windows.items():
        if foot not in keys:
            raise ValueError("Invalid support foot")
        for start, end in ranges:
            if not 0 <= start <= end <= seconds[-1] + 1e-6:
                raise ValueError("Invalid support window")
            mask = (seconds >= start - 1e-6) & (seconds <= end + 1e-6)
            if not mask.any():
                raise UnsampledSupport(f"No key in {foot} support window [{start}, {end}]")
            contact[:, keys.index(foot)] |= mask
    return contact


def solve(src, cfg, dst, factor):
    sc, a, meshes = load(src)
    m = meshes[0]
    chains = cfg["chains"]
    mode = cfg["mode"]
    root = validate_chains(a, chains)
    m.data.calc_loop_triangles()
    source_triangles = len(m.data.loop_triangles)
    source_materials = len(m.data.materials)
    rest = positions(m)
    floor = float(cfg.get("floor_z", rest[:, 2].min()))
    h = float(np.ptp(rest[:, 2]))
    if not np.isfinite(rest).all() or not math.isfinite(floor) or h <= 0:
        raise ValueError("Invalid reference scale/floor")
    if mode not in ("walk", "stand", "explicit"):
        raise ValueError("Choose walk, stand or explicit support windows")
    b0, b1 = map(float, a.animation_data.action.frame_range)
    source_fps = sc.render.fps / sc.render.fps_base
    if b1 <= b0:
        raise ValueError("Empty clip")
    # glTF stores seconds. Blender imports into its scene FPS, which can
    # differ from the actual source cadence and miss stance transitions.
    cadence = cfg.get("source_fps")
    if cadence is None:
        intervals = math.ceil((b1 - b0) * factor)
    else:
        if type(cadence) is not int or not 1 <= cadence <= 120:
            raise ValueError("source_fps must be an integer in [1,120]")
        frames = (b1 - b0) * cadence / source_fps
        if abs(frames - round(frames)) > 1e-3 or round(frames) < 1:
            raise ValueError("Source duration is not aligned with source_fps")
        intervals = round(frames) * factor
    if intervals > 4000:
        raise ValueError("Clip exceeds correction sample budget; split the motion")
    fs = np.linspace(b0, b1, intervals + 1)
    if mode == "explicit":
        contact = explicit_support(cfg, (fs - b0) / source_fps)
    outframes = np.arange(len(fs))
    target_fps = cadence * factor if cadence else intervals * source_fps / (b1 - b0)
    for b in a.pose.bones:
        b.rotation_mode = "QUATERNION"
    regions = contact_regions(a, m, chains, h)
    helpers = [NativeChain(a, ft, ch) for ft, ch in chains.items()]
    bases = []
    before = []
    for f in fs:
        sc.frame_set(math.floor(f), subframe=f % 1)
        update()
        bases.append(pose_save(a))
        before.append(metrics(a, m, regions, chains, floor, h))
    raw = np.array([x[1] for x in before])
    speed = np.abs(np.gradient(raw, axis=0))
    depth = raw - floor
    # Contact classification is independent of root travel. Preserve swing; for walk at least lowest foot is a support, for stand all feet are intended support.
    if mode == "stand":
        contact = np.ones(raw.shape, bool)
    elif mode == "walk":
        contact = (depth < 0.018 * h) & (speed < 0.014 * h / factor)
        contact[np.arange(len(fs)), np.argmin(depth, axis=1)] = True
    a.animation_data_clear()
    for action in list(bpy.data.actions):
        bpy.data.actions.remove(action)
    outposes = []
    after = []
    max_shift = []
    goal_errors = []
    root_changes = []
    # Preserve original root translation; only allow small vertical support correction for residual body penetration.

    for i, f in enumerate(fs):
        sc.frame_set(int(i))
        pose_set(a, bases[i])
        target_pos = [pos(a, hh.foot).copy() for hh in helpers]
        # Recompute actual skinned mesh and refine end targets. No forced horizontal travel.
        root0 = pos(a, root).copy()
        err = 0.0

        def move_root(z):
            w = world(a, root)
            w.translation += Vector((0, 0, float(z)))
            root.matrix = a.matrix_world.inverted() @ w
            update()

        # Body Mover: remove a common float without altering joint poses. Only when genuine support exists.
        if contact[i].any() and depth[i].min() > 0.0007 * h:
            move_root(-min(float(depth[i].min() - 0.0007 * h), 0.035 * h))
        for it in range(9):
            vs = positions(m, True)
            heights = np.array([vs[ids, 2].min() for ids in regions.values()])
            corrections = np.where(
                contact[i],
                floor + 0.0007 * h - heights,
                np.maximum(0, floor + 0.0007 * h - heights),
            )
            if max(abs(corrections)) < 0.0005 * h:
                break
            # If a support is unreachable after trying limb IK, lower pelvis a bounded amount.
            # All other legs are subsequently solved relative to the same body pose.
            if it >= 3 and contact[i].any():
                float_residual = float(np.max(heights[contact[i]] - floor - 0.0007 * h))
                remaining = 0.04 * h - (root0.z - pos(a, root).z)
                if float_residual > 0.002 * h and remaining > 0.0005 * h:
                    move_root(-min(float_residual, 0.012 * h, remaining))
                    vs = positions(m, True)
                    heights = np.array([vs[ids, 2].min() for ids in regions.values()])
                    corrections = np.where(
                        contact[i],
                        floor + 0.0007 * h - heights,
                        np.maximum(0, floor + 0.0007 * h - heights),
                    )
            for j, hh in enumerate(helpers):
                if abs(corrections[j]) < 0.0004 * h:
                    continue
                goal = pos(a, hh.foot).copy()
                goal.z += float(np.clip(corrections[j], -0.08 * h, 0.08 * h))
                err = max(err, hh.solve(goal))
        # Minimal upward correction only if a residual non-foot surface still cuts the floor.
        # Then re-seat intended contacts with IK, as long as they remain reachable.
        for it in range(2):
            vs = positions(m, True)
            below = floor + 0.00035 * h - float(vs[:, 2].min())
            if below <= 0.0005 * h:
                break
            # Only permit residual correction up to 2% body height per frame. Larger collision fails QA.
            dz = float(np.clip(below, 0, 0.02 * h))
            w = world(a, root)
            w.translation += Vector((0, 0, dz))
            root.matrix = a.matrix_world.inverted() @ w
            update()
            vs = positions(m, True)
            heights = np.array([vs[ids, 2].min() for ids in regions.values()])
            for j, hh in enumerate(helpers):
                if not contact[i, j]:
                    continue
                z = floor + 0.0007 * h - heights[j]
                goal = pos(a, hh.foot).copy()
                goal.z += float(z)
                err = max(err, hh.solve(goal))
        after.append(metrics(a, m, regions, chains, floor, h))
        outposes.append(pose_save(a))
        max_shift.append(
            max((pos(a, hh.foot) - p).length for hh, p in zip(helpers, target_pos))
        )
        goal_errors.append(err)
        root_changes.append((pos(a, root) - root0).length)
        if i % 30 == 0:
            print("SOLVED", i, len(fs), flush=True)
    for hh in helpers:
        hh.remove()
    # Bake corrected transforms into a new action without modifying rest skeleton/weights.
    for i, f in enumerate(outframes):
        if i:
            for n, (loc, q, scale) in outposes[i].items():
                if q.dot(outposes[i - 1][n][1]) < 0:
                    q.negate()
        sc.frame_set(int(f))
        pose_set(a, outposes[i])
        for b in a.pose.bones:
            for prop in ["location", "rotation_quaternion", "scale"]:
                b.keyframe_insert(data_path=prop, frame=int(f), group=b.name)
    for c in action_curves(a.animation_data.action):
        for k in c.keyframe_points:
            k.interpolation = "LINEAR"
    a.animation_data.action.name = "Ground contact corrected"
    sc.render.fps = round(target_fps)
    sc.render.fps_base = sc.render.fps / target_fps
    sc.frame_start = 0
    sc.frame_end = int(outframes[-1])
    sc.frame_set(0)
    update()
    dst.mkdir(parents=True, exist_ok=True)

    def report(seq):
        z = np.array([x[0] for x in seq])
        feet = np.array([x[1] for x in seq])
        return {
            "whole_mesh_worst_penetration_pct": 100 * max(0, floor - z.min()) / h,
            "frames_below_0p3pct": int(np.sum(z < floor - 0.003 * h)),
            "max_contact_error_pct": 100
            * float(np.max(np.abs(feet[contact] - floor)))
            / h,
            "mean_contact_error_pct": 100
            * float(np.mean(np.abs(feet[contact] - floor)))
            / h,
            "contact_within_0p3pct": int(
                np.sum(np.abs(feet[contact] - floor) < 0.003 * h)
            ),
            "contact_samples": int(contact.sum()),
            "swing_max_height_pct": 100 * float(np.max(feet[~contact] - floor)) / h
            if (~contact).any()
            else 0,
        }

    ang0 = np.array([x[3] for x in before])
    ang1 = np.array([x[3] for x in after])
    l0 = np.array([x[2] for x in before])
    l1 = np.array([x[2] for x in after])
    r = {
        "src": Path(src).name,
        "ground": floor,
        "height": h,
        "frames": len(fs),
        "sample_rate": target_fps,
        "source_duration_s": (b1 - b0) / source_fps,
        "source_frame_duration_s": 1 / source_fps,
        "source_triangles": source_triangles,
        "source_materials": source_materials,
        "mode": mode,
        "foot_count": len(helpers),
        "before": report(before),
        "after": report(after),
        "max_leg_length_delta_pct": 100 * float(np.max(abs(l1 - l0))) / h,
        "joint_bend_change_p95_deg": float(np.percentile(abs(ang1 - ang0), 95)),
        "joint_bend_change_max_deg": float(np.max(abs(ang1 - ang0))),
        "max_root_shift_pct": 100 * max(root_changes) / h,
        "max_ik_residual_pct": 100 * max(goal_errors) / h,
        "max_tip_change_pct": 100 * max(max_shift) / h,
    }
    print("RESULT", json.dumps(r), flush=True)
    (dst / "metrics.json").write_text(json.dumps(r, indent=2))
    np.savez(
        dst / "measurements.npz",
        frames=outframes,
        source_frames=fs,
        fps=target_fps,
        contact=contact,
        raw_heights=raw,
        corrected_heights=np.array([x[1] for x in after]),
        raw_mesh_min=np.array([x[0] for x in before]),
        corrected_mesh_min=np.array([x[0] for x in after]),
        floor=floor,
        scale=h,
    )
    bpy.ops.export_scene.gltf(
        filepath=str((dst / "corrected.glb").resolve()),
        export_format="GLB",
        export_animations=True,
        export_force_sampling=True,
    )
    return r, contact, floor, h


def audit_export(path, cfg, expected, floor, h, source_duration):
    sc, a, meshes = load(path)
    m = meshes[0]
    chains = cfg["chains"]
    validate_chains(a, chains)
    regions = contact_regions(a, m, chains, h)
    f0, f1 = a.animation_data.action.frame_range
    m.data.calc_loop_triangles()
    n = len(expected)
    worst = 0.0
    error = 0.0
    total = 0
    passed = 0
    windows = None
    if cfg["mode"] == "explicit":
        # Windows describe the source timeline. Export rounding must not
        # invalidate the last window or move a stance boundary by one key.
        windows = explicit_support(cfg, np.linspace(0, source_duration, 4 * (n - 1) + 1))
    for i in range(n):
        for fraction in (0, 0.25, 0.5, 0.75) if i < n - 1 else (0,):
            f = f0 + (f1 - f0) * (i + fraction) / (n - 1)
            sc.frame_set(math.floor(f), subframe=f % 1)
            update()
            z, feet, _, _ = metrics(a, m, regions, chains, floor, h)
            if not math.isfinite(z) or not np.isfinite(feet).all():
                raise ValueError("Nonfinite exported pose")
            if windows is not None:
                active = windows[4 * i + int(4 * fraction)]
            else:
                active = expected[i] if fraction == 0 else expected[i] & expected[i + 1]
            delta = np.abs(feet[active] - floor) / h
            worst = max(worst, (floor - z) / h)
            error = max(error, float(np.max(delta)) if len(delta) else 0)
            total += len(delta)
            passed += int((delta <= 0.003).sum())
    return {
        "samples": 4 * (n - 1) + 1,
        "duration_s": (f1 - f0) / (sc.render.fps / sc.render.fps_base),
        "triangles": len(m.data.loop_triangles),
        "materials": len(m.data.materials),
        "support_samples": total,
        "passed_support_samples": passed,
        "max_mesh_penetration_fraction": max(0, worst),
        "max_support_error_fraction": error,
        "pass": worst <= 0.003 and total > 0 and passed == total,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", type=Path)
    parser.add_argument("annotations", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1 :])
    if args.output.exists():
        raise ValueError("Use a new candidate directory")
    cfg = json.loads(args.annotations.read_text(encoding="utf-8-sig"))
    factors = cfg.get("sample_factors", [1, 2, 4, 8])
    if (
        not isinstance(factors, list)
        or not factors
        or any(type(i) is not int or i not in (1, 2, 4, 8) for i in factors)
        or factors != sorted(set(factors))
    ):
        raise ValueError("sample_factors must be increasing unique values from 1,2,4,8")
    args.output.mkdir(parents=True)
    reports = []
    for factor in factors:
        dst = args.output / f"rate-{factor}"
        try:
            result, contact, floor, h = solve(str(args.asset), cfg, dst, factor)
        except UnsampledSupport as exc:
            reports.append({"factor": factor, "skipped": str(exc)})
            (args.output / "report.json").write_text(json.dumps(
                {"status": "failed", "attempts": reports, "candidate": None}, indent=2
            ), encoding="utf-8")
            if factor == factors[-1]:
                raise
            continue
        qa = audit_export(
            dst / "corrected.glb", cfg, contact, floor, h, result["source_duration_s"]
        )
        qa["duration_delta_s"] = abs(qa["duration_s"] - result["source_duration_s"])
        # Large corrections are never an automatic acceptance; preserve candidate for inspection.
        qa["pass"] = bool(
            qa["pass"]
            and qa["triangles"] == result["source_triangles"]
            and qa["materials"] == result["source_materials"]
            and qa["duration_delta_s"] <= result["source_frame_duration_s"] / 2
            and result["max_leg_length_delta_pct"] < 0.01
            and result["max_root_shift_pct"] <= 8
            and result["joint_bend_change_p95_deg"] <= 15
        )
        reports.append({"factor": factor, "metrics": result, "reimport": qa})
        report = {
            "status": "review" if qa["pass"] else "failed",
            "attempts": reports,
            "candidate": str(dst / "corrected.glb") if qa["pass"] else None,
        }
        (args.output / "report.json").write_text(
            json.dumps(report, indent=2, allow_nan=False), encoding="utf-8"
        )
        if qa["pass"]:
            break
    print("CONTACT_RESULT", report["status"], flush=True)


if __name__ == "__main__":
    main()
