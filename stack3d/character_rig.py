"""Blender humanoid template fitting, skinning, test poses and deformation evidence."""
import math
import bpy
import numpy as np
from mathutils import Vector

CLIPS = {"Idle": (48, 3, 5), "Walk": (32, 24, 28), "Run": (24, 44, 58)}


def fit(obj, overrides, pose):
    points = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    lo = Vector(tuple(min(p[i] for p in points) for i in range(3)))
    hi = Vector(tuple(max(p[i] for p in points) for i in range(3)))
    span = hi - lo
    if min(span) <= 0:
        raise ValueError("Rig fitting requires a volumetric, upright humanoid")
    wrist, elbow = (.72, .76) if pose == "T" else (.46, .62)
    defaults = {
        "pelvis": (0, .50, .47), "abdomen": (0, .51, .57), "chest": (0, .52, .69),
        "neck": (0, .51, .75), "head": (0, .48, .82), "crown": (0, .50, .97),
        "shoulder": (.20, .52, .71), "elbow": (.34, .51, elbow),
        "wrist": (.45, .49, wrist), "hand": (.49, .47, wrist - .035),
        "hip": (.115, .51, .46), "knee": (.12, .48, .24),
        "ankle": (.13, .52, .046), "toe": (.13, .22, .022),
    }
    unknown = set(overrides) - defaults.keys()
    if unknown:
        raise ValueError("Unknown landmarks: " + ", ".join(sorted(unknown)))
    defaults.update(overrides)

    def point(name, side=1):
        x, y, z = defaults[name]
        return lo + Vector(((.5 + x * side) * span.x, y * span.y, z * span.z))

    armature = bpy.data.armatures.new("Humanoid")
    rig = bpy.data.objects.new("Humanoid", armature)
    bpy.context.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")

    def bone(name, start, end, parent=None, side=1):
        item = armature.edit_bones.new(name)
        item.head, item.tail = point(start, side), point(end, side)
        if parent:
            item.parent = armature.edit_bones[parent]
            item.use_connect = (item.head - item.parent.tail).length < 1e-6

    bone("pelvis", "pelvis", "abdomen")
    bone("spine", "abdomen", "chest", "pelvis")
    bone("chest", "chest", "neck", "spine")
    bone("neck", "neck", "head", "chest")
    bone("head", "head", "crown", "neck")
    for suffix, side in ((".L", 1), (".R", -1)):
        for name, start, end, parent in (
            ("clavicle", "chest", "shoulder", "chest"),
            ("upper_arm", "shoulder", "elbow", "clavicle" + suffix),
            ("forearm", "elbow", "wrist", "upper_arm" + suffix),
            ("hand", "wrist", "hand", "forearm" + suffix),
            ("thigh", "hip", "knee", "pelvis"),
            ("shin", "knee", "ankle", "thigh" + suffix),
            ("foot", "ankle", "toe", "shin" + suffix),
        ):
            bone(name + suffix, start, end, parent, side)
    bpy.ops.object.mode_set(mode="OBJECT")
    return rig, span.z


def skin(obj, rig, height, method):
    """Use Blender heat weights or bounded regional distance weights."""
    if method in {"heat", "hybrid"}:
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        rig.select_set(True)
        bpy.context.view_layer.objects.active = rig
        bpy.ops.object.parent_set(type="ARMATURE_AUTO")
        missing = []
        for vertex in obj.data.vertices:
            groups = sorted(vertex.groups, key=lambda group: group.weight, reverse=True)
            total = sum(group.weight for group in groups[:4])
            if not total:
                missing.append(vertex.index)
                continue
            weights = [(group.group, group.weight / total) for group in groups[:4]]
            removable = [group.group for group in groups[4:]]
            for group in removable:
                obj.vertex_groups[group].remove([vertex.index])
            for group, weight in weights:
                obj.vertex_groups[group].add([vertex.index], weight, "REPLACE")
        if method == "heat" or not missing:
            return
        indices = missing
    else:
        obj.parent = rig
        modifier = obj.modifiers.new("Humanoid skin", "ARMATURE")
        modifier.object = rig
        indices = range(len(obj.data.vertices))
    bones = list(rig.data.bones)
    groups = [obj.vertex_groups.get(bone.name) or obj.vertex_groups.new(name=bone.name) for bone in bones]
    coords = np.array([obj.matrix_world @ obj.data.vertices[index].co for index in indices])
    center_x = rig.data.bones["pelvis"].head_local.x
    distances = []
    for bone in bones:
        head, tail = np.array(bone.head_local), np.array(bone.tail_local)
        line = tail - head
        delta = coords - head
        along = np.clip(delta @ line / (line @ line), 0, 1)
        distance = np.linalg.norm(delta - along[:, None] * line, axis=1)
        if bone.name.endswith((".L", ".R")):
            side = 1 if bone.name.endswith(".L") else -1
            distance += np.maximum(0, -side * (coords[:, 0] - center_x)) * 2
        distances.append(distance)
    distances = np.stack(distances, axis=1)
    closest = np.argsort(distances, axis=1)[:, :4]
    for row, (index, choices) in enumerate(zip(indices, closest)):
        nearest = distances[row, choices]
        weights = (nearest + height * .012) ** -5
        weights[nearest > nearest[0] + height * .055] = 0
        weights /= weights.sum()
        for choice, weight in zip(choices, weights):
            if weight > 0:
                groups[choice].add([index], float(weight), "REPLACE")


def animate(rig):
    scene = bpy.context.scene
    scene.render.fps = 24
    scene.frame_start = 1
    scene.frame_end = max(value[0] for value in CLIPS.values()) + 1
    animations = rig.animation_data_create()
    actions = {}
    for name, (duration, leg, arm) in CLIPS.items():
        action = bpy.data.actions.new(name)
        animations.action = action
        for offset in range(0, duration + 1, duration // 8):
            phase = offset / duration * math.tau
            for bone in rig.pose.bones:
                family = bone.name.split(".")[0]
                side = -1 if bone.name.endswith(".R") else 1
                stride = math.sin(phase) * side
                rotation = {
                    "spine": math.sin(phase) * (2 if name == "Idle" else 4),
                    "chest": math.cos(phase) * 2,
                    "head": math.sin(phase) * 3,
                    "upper_arm": stride * arm,
                    "forearm": -5 - max(0, -stride) * arm * .45,
                    "thigh": stride * leg,
                    "shin": max(0, -stride) * leg,
                    "foot": -max(0, -stride) * leg * .35,
                }.get(family, 0)
                bone.rotation_mode = "XYZ"
                axis = bone.bone.matrix_local.to_3x3().inverted() @ Vector((1, 0, 0))
                bone.rotation_euler = axis * math.radians(rotation)
                bone.keyframe_insert(data_path="rotation_euler", frame=1 + offset, group=bone.name)
        actions[name] = action
    animations.action = None
    return actions


def skin_report(obj, rig, height, actions):
    group_names = {group.index: group.name for group in obj.vertex_groups}
    bone_names = set(rig.data.bones.keys())
    weights = [[group.weight for group in v.groups if group_names[group.group] in bone_names
                and group.weight > 1e-6] for v in obj.data.vertices]
    scene = bpy.context.scene
    graph = bpy.context.evaluated_depsgraph_get()
    rest = np.array([v.co for v in obj.data.vertices])
    edges = np.array([tuple(edge.vertices) for edge in obj.data.edges])
    lengths = np.linalg.norm(rest[edges[:, 0]] - rest[edges[:, 1]], axis=1)
    valid = lengths > height * .0015
    results = {}
    affected = set()
    for name, action in actions.items():
        rig.animation_data.action = action
        duration = CLIPS[name][0]
        worst_stretch, worst_edges, movement = 0, 0, 0
        finite = True
        for offset in range(0, duration + 1, duration // 8):
            scene.frame_set(1 + offset)
            mesh = obj.evaluated_get(graph).data
            pose = np.array([v.co for v in mesh.vertices])
            finite = finite and bool(np.isfinite(pose).all())
            if not finite:
                break
            posed = np.linalg.norm(pose[edges[:, 0]] - pose[edges[:, 1]], axis=1)
            strain = np.abs(posed[valid] / lengths[valid] - 1)
            if len(strain):
                worst_stretch = max(worst_stretch, float(np.quantile(strain, .95)))
                worst_edges = max(worst_edges, int(np.count_nonzero(strain > .75)))
                affected.update(edges[valid][strain > .45].ravel().tolist())
            movement = max(movement, float(np.linalg.norm(pose - rest, axis=1).max() / height))
        results[name] = {"finite": finite, "max_strain_p95": worst_stretch,
                         "severely_strained_edges": worst_edges, "max_displacement_height": movement}
    animation = rig.animation_data
    animation.action = None
    for bone in rig.pose.bones:
        bone.rotation_euler = (0, 0, 0)
    scene.frame_set(1)
    return {
        "unweighted_vertices": sum(not row for row in weights),
        "unnormalized_vertices": sum(abs(sum(row) - 1) > .001 for row in weights),
        "over_four_influences": sum(len(row) > 4 for row in weights),
        "clips": results,
        "strain_vertices": sorted(affected),
    }


def refine_weights(obj, rig, affected):
    """Smooth weights at strained vertices and their seam-matched immediate neighbors."""
    groups = {bone.name: index for index, bone in enumerate(rig.data.bones)}
    by_name = {group.name: group for group in obj.vertex_groups}
    coordinates = np.array([vertex.co for vertex in obj.data.vertices])
    extent = max(np.ptp(coordinates, axis=0))
    _, same_position = np.unique(np.rint(coordinates / extent * 1e6).astype(int), axis=0, return_inverse=True)
    count = int(same_position.max()) + 1
    weights = np.zeros((count, len(groups)), dtype=float)
    for vertex, position in zip(obj.data.vertices, same_position):
        for weight in vertex.groups:
            name = obj.vertex_groups[weight.group].name
            if name in groups:
                weights[position, groups[name]] += weight.weight
    weights /= np.maximum(weights.sum(axis=1, keepdims=True), 1e-12)
    neighborhood = [set() for _ in range(count)]
    for edge in obj.data.edges:
        a, b = same_position[list(edge.vertices)]
        if a != b:
            neighborhood[a].add(b)
            neighborhood[b].add(a)
    changed = set(same_position[affected])
    changed.update(n for index in tuple(changed) for n in neighborhood[index])
    for _ in range(6):
        updated = weights.copy()
        for index in changed:
            neighbors = list(neighborhood[index])
            if neighbors:
                updated[index] = .45 * weights[index] + .55 * weights[neighbors].mean(axis=0)
        weights = updated
    for vertex, position in zip(obj.data.vertices, same_position):
        if position not in changed:
            continue
        top = set(np.argsort(weights[position])[-4:])
        total = sum(weights[position, index] for index in top)
        if total <= 1e-12:
            continue
        for name, index in groups.items():
            if index in top and weights[position, index] > 1e-6:
                by_name[name].add([vertex.index], weights[position, index] / total, "REPLACE")
            elif any(x.group == by_name[name].index for x in vertex.groups):
                by_name[name].remove([vertex.index])


def pack_actions(rig, actions):
    animation = rig.animation_data
    for name, action in actions.items():
        track = animation.nla_tracks.new()
        track.name = name
        track.strips.new(name, 1, action)
        track.mute = True
