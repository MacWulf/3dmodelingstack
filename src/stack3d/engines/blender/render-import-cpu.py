import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector


def preview_framing():
    """Compute calibration from renderable asset meshes, not armature widgets."""
    scene = bpy.context.scene
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    helpers = {
        bone.custom_shape
        for armature in scene.objects if armature.type == "ARMATURE"
        for bone in armature.pose.bones if bone.custom_shape is not None
    }
    bounds = {}
    for obj in bpy.context.view_layer.objects:
        if obj.type != "MESH" or obj in helpers or obj.hide_render:
            continue
        ev = obj.evaluated_get(depsgraph)
        if not ev.data.vertices:
            continue
        world = [ev.matrix_world @ Vector(vertex) for vertex in ev.bound_box]
        bounds[obj.name] = [
            [min(v[i] for v in world) for i in range(3)],
            [max(v[i] for v in world) for i in range(3)],
        ]
    if not bounds:
        raise RuntimeError("No renderable asset meshes")
    low = Vector([min(b[0][i] for b in bounds.values()) for i in range(3)])
    high = Vector([max(b[1][i] for b in bounds.values()) for i in range(3)])
    extent = max(high - low)
    if extent <= 0 or not math.isfinite(extent):
        raise RuntimeError("Invalid asset bounds")
    return low, high, dict(
        center=list((low + high) / 2),
        span=extent * 1.17,
        pixels=512,
        axes="Blender X right, Y depth, Z up. Front u=X, side u=Y, v=-Z.",
        objects=bounds,
    )


def render_preview(out, front_only=False):
    out.mkdir(exist_ok=True, parents=True)
    lo, hi, framing = preview_framing()
    # Use this same projection for every view and for pixel-to-world landmarks.
    (out / "framing.json").write_text(json.dumps(framing, indent=2))
    center = Vector(framing["center"])
    d = max(hi - lo)
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = 12
    sc.cycles.use_denoising = True
    sc.render.resolution_x = sc.render.resolution_y = framing["pixels"]
    sc.render.resolution_percentage = 100
    sc.view_settings.view_transform = "AgX"
    sc.world = bpy.data.worlds.new("Studio")
    sc.world.use_nodes = True
    background = sc.world.node_tree.nodes.get("Background")
    background.inputs[0].default_value = (.24, .25, .29, 1)
    background.inputs[1].default_value = .65

    def look(obj):
        obj.rotation_euler = (center - obj.location).to_track_quat("-Z", "Y").to_euler()

    for idx, (xyz, energy) in enumerate([((-.8, -2, 2), 450), ((1.6, -1, .85), 275), ((0, 1.3, 1.5), 345)]):
        data = bpy.data.lights.new(f"Softbox{idx}", "AREA")
        data.energy = energy * d * d
        data.shape = "DISK"
        data.size = 2 * d
        obj = bpy.data.objects.new(data.name, data)
        sc.collection.objects.link(obj)
        obj.location = center + d * Vector(xyz)
        look(obj)

    camera = bpy.data.cameras.new("Reference Review")
    camera.type = "ORTHO"
    camera.ortho_scale = framing["span"]
    obj = bpy.data.objects.new("Reference Review", camera)
    sc.collection.objects.link(obj)
    sc.camera = obj
    sc.render.image_settings.file_format = "PNG"
    sc.render.film_transparent = True
    for label, angle in [("front", 0), ("threequarter", 35), ("side", 90), ("back", 180)]:
        if front_only and label != "front":
            continue
        theta = math.radians(angle)
        obj.location = center + d * Vector((2.8 * math.sin(theta), -2.8 * math.cos(theta), 0.03 if angle == 35 else 0))
        look(obj)
        sc.render.filepath = str(out / (label + ".png"))
        try:
            bpy.ops.render.render(write_still=True)
        except RuntimeError as exc:
            # Some CPU-only Blender builds lack the optional OIDN library.
            # Preserve the default quality on capable builds; retry once for this
            # specific unsupported feature, not for unrelated render failures.
            if not sc.cycles.use_denoising or "OpenImageDenoise support" not in str(exc):
                raise
            sc.cycles.use_denoising = False
            print("OpenImageDenoise unavailable; using CPU render without denoising", flush=True)
            bpy.ops.render.render(write_still=True)
    print("OUTPUT", len(framing["objects"]), lo, hi, out)


def main():
    source, out = map(Path, sys.argv[sys.argv.index("--") + 1:][:2])
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(source), merge_vertices=True)
    render_preview(out, front_only=sys.argv[-1] == "front")


if __name__ == "__main__":
    main()
