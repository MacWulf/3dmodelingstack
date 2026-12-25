"""Opt-in Blender heat weighting on a disposable voxel proxy.

Input: one static mesh and its armature. No template skeleton, no network,
no change to the original file. Output is a candidate for visual review.
"""

import math
import sys
from pathlib import Path

import bpy
import numpy as np


def main():
    source, candidate, value = sys.argv[sys.argv.index("--") + 1:]
    source, candidate = Path(source).resolve(strict=True), Path(candidate).resolve()
    fraction = float(value)
    if (
        source.suffix.lower() != ".glb"
        or candidate.suffix.lower() != ".glb"
        or candidate.exists()
        or candidate == source
        or not math.isfinite(fraction)
        or not 0.003 <= fraction <= 0.02
    ):
        raise ValueError("Use a new GLB path and voxel fraction in [0.003, 0.02]")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(source))
    arms = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]
    # Blender glTF import can create a custom bone-shape display mesh.
    helpers = {bone.custom_shape for armature in arms for bone in armature.pose.bones
               if bone.custom_shape is not None}
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH" and o not in helpers]
    if len(meshes) != 1 or len(arms) != 1 or len(bpy.data.actions) != 0:
        raise ValueError("Requires one static mesh and one armature, without animations")
    mesh, arm = meshes[0], arms[0]
    modifiers = list(mesh.modifiers)
    if (
        mesh.data.shape_keys
        or len(modifiers) != 1
        or modifiers[0].type != "ARMATURE"
        or modifiers[0].object != arm
        or mesh.animation_data
        or arm.animation_data
    ):
        raise ValueError("Unsupported morphs, animation or modifier stack")
    original_deform = {bone.name: bone.use_deform for bone in arm.data.bones}
    used = {mesh.vertex_groups[g.group].name for v in mesh.data.vertices for g in v.groups if g.weight > 1e-8}
    for bone in arm.data.bones:
        bone.use_deform = bone.use_deform and bone.name in used
    if not any(bone.use_deform for bone in arm.data.bones):
        raise ValueError("No originally weighted deform joints")
    arm.data.pose_position = "REST"
    bpy.context.view_layer.update()
    original = np.array([v.co[:] for v in mesh.data.vertices])
    extent = max(mesh.dimensions)
    if not math.isfinite(extent) or extent <= 0:
        raise ValueError("Degenerate source dimensions")

    proxy = mesh.copy()
    proxy.data = mesh.data.copy()
    bpy.context.collection.objects.link(proxy)
    proxy.name = "WeightProxy"
    matrix = mesh.matrix_world.copy()
    proxy.parent = None
    proxy.matrix_world = matrix
    for modifier in list(proxy.modifiers):
        proxy.modifiers.remove(modifier)
    proxy.vertex_groups.clear()
    bpy.ops.object.select_all(action="DESELECT")
    proxy.select_set(True)
    bpy.context.view_layer.objects.active = proxy
    # Voxel size in world units: normalize object scale only on helper.
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.remove_doubles(threshold=extent * 0.00005)
    bpy.ops.object.mode_set(mode="OBJECT")
    proxy.data.remesh_voxel_size = extent * fraction
    proxy.data.use_remesh_preserve_volume = True
    bpy.ops.object.voxel_remesh()
    if not proxy.data.vertices:
        raise RuntimeError("Proxy remeshing produced no geometry")
    smoothing = proxy.modifiers.new("ProxySmooth", "SMOOTH")
    smoothing.factor, smoothing.iterations = 0.65, 4
    bpy.ops.object.modifier_apply(modifier=smoothing.name)
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.parent_set(type="ARMATURE_AUTO")
    deform_bones = {b.name for b in arm.data.bones if b.use_deform}
    groups = {g.index for g in proxy.vertex_groups if g.name in deform_bones}
    weights = np.array([
        sum(g.weight for g in v.groups if g.group in groups)
        for v in proxy.data.vertices
    ])
    if not np.isfinite(weights).all() or (weights <= 1e-8).any():
        raise RuntimeError("Proxy heat weighting did not bind every vertex")

    # Transfer weights only, in rest space; never apply proxy geometry to target.
    for modifier in list(proxy.modifiers):
        proxy.modifiers.remove(modifier)
    mesh.modifiers.remove(modifiers[0])
    mesh.vertex_groups.clear()
    for group in proxy.vertex_groups:
        mesh.vertex_groups.new(name=group.name)
    bpy.ops.object.select_all(action="DESELECT")
    mesh.select_set(True)
    bpy.context.view_layer.objects.active = mesh
    transfer = mesh.modifiers.new("TransferProxyWeights", "DATA_TRANSFER")
    transfer.object = proxy
    transfer.use_vert_data = True
    transfer.data_types_verts = {"VGROUP_WEIGHTS"}
    transfer.vert_mapping = "POLYINTERP_NEAREST"
    transfer.layers_vgroup_select_src = "ALL"
    transfer.layers_vgroup_select_dst = "NAME"
    transfer.mix_mode, transfer.mix_factor = "REPLACE", 1.0
    bpy.ops.object.modifier_apply(modifier=transfer.name)
    deform_groups = {g.index for g in mesh.vertex_groups if g.name in deform_bones}
    # Normalized, finite, four strongest actual deform influences for GLB.
    for vertex in mesh.data.vertices:
        old = [(g.group, g.weight) for g in vertex.groups]
        chosen = sorted(
            [(i, w) for i, w in old if i in deform_groups and math.isfinite(w) and w > 1e-8],
            key=lambda item: (-item[1], item[0]),
        )[:4]
        total = sum(w for _, w in chosen)
        if total <= 1e-8:
            raise RuntimeError(f"Unweighted transfer vertex {vertex.index}")
        for i, _ in old:
            mesh.vertex_groups[i].remove([vertex.index])
        for i, weight in chosen:
            mesh.vertex_groups[i].add([vertex.index], weight / total, "REPLACE")
    modifier = mesh.modifiers.new("Armature", "ARMATURE")
    modifier.object = arm
    proxy_count = len(proxy.data.vertices)
    bpy.data.objects.remove(proxy, do_unlink=True)
    if not np.array_equal(original, np.array([v.co[:] for v in mesh.data.vertices])):
        raise RuntimeError("Original mesh positions changed")
    for bone in arm.data.bones:
        bone.use_deform = original_deform[bone.name]
    arm.data.pose_position = "POSE"
    bpy.context.view_layer.update()
    print(f"Proxy vertices {proxy_count}; original vertices {len(original)}; all bound")
    bpy.ops.object.select_all(action="DESELECT")
    mesh.select_set(True)
    arm.select_set(True)
    bpy.ops.export_scene.gltf(
        filepath=str(candidate), export_format="GLB", export_animations=False, use_selection=True
    )
    if not candidate.is_file():
        raise RuntimeError("Candidate was not exported")


if __name__ == "__main__":
    main()
