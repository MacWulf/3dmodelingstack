"""Render matching geometry, unlit base color and full material views in Blender."""
import json
from pathlib import Path
import sys

import bpy
from mathutils import Vector


def load(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(path))
    bpy.context.view_layer.update()
    meshes = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
    if not meshes:
        raise ValueError(f"No mesh in {path}")
    return meshes


def frame(objects):
    points = [obj.matrix_world @ Vector(corner) for obj in objects for corner in obj.bound_box]
    low = [min(point[i] for point in points) for i in range(3)]
    high = [max(point[i] for point in points) for i in range(3)]
    return {"center": [(a + b) / 2 for a, b in zip(low, high)], "height": high[2] - low[2]}


def scene_setup(view):
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 12
    scene.cycles.use_denoising = True
    scene.view_settings.view_transform = "Standard"
    scene.render.resolution_x = 640
    scene.render.resolution_y = 640
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.world = bpy.data.worlds.new("Comparison")
    scene.world.use_nodes = True
    scene.world.node_tree.nodes["Background"].inputs[0].default_value = (.20, .20, .20, 1)
    scene.world.node_tree.nodes["Background"].inputs[1].default_value = .38
    scene.render.film_transparent = True
    camera = bpy.data.objects.new("Fixed camera", bpy.data.cameras.new("Fixed camera"))
    scene.collection.objects.link(camera)
    scene.camera = camera
    camera.data.type = "ORTHO"
    center, height = Vector(view["center"]), view["height"]
    for index, direction in enumerate(((-2, -3, 4), (2, -1, 1), (.5, 2, 1.5))):
        light = bpy.data.lights.new(f"Area {index}", "AREA")
        light.energy = (300, 100, 220)[index] * height**2
        light.shape = "DISK"
        light.size = height * 1.5
        obj = bpy.data.objects.new(light.name, light)
        scene.collection.objects.link(obj)
        obj.location = center + Vector(direction) * height
        obj.rotation_euler = (center - obj.location).to_track_quat("-Z", "Y").to_euler()
    return scene, camera


def unlit():
    for material in bpy.data.materials:
        if not material.use_nodes:
            continue
        tree = material.node_tree
        shader = next((node for node in tree.nodes if node.type == "BSDF_PRINCIPLED"), None)
        output = next((node for node in tree.nodes if node.type == "OUTPUT_MATERIAL" and
                       node.is_active_output), None)
        if not (shader and output):
            continue
        color = shader.inputs["Base Color"]
        emission = tree.nodes.new("ShaderNodeEmission")
        if color.is_linked:
            tree.links.new(color.links[0].from_socket, emission.inputs["Color"])
        else:
            emission.inputs["Color"].default_value = color.default_value
        tree.links.new(emission.outputs[0], output.inputs["Surface"])


def render(stage, mode, view, dest, views):
    scene, camera = scene_setup(view)
    override = None
    if mode == "geometry":
        override = bpy.data.materials.new("Neutral clay")
        override.use_nodes = True
        override.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (.5,.5,.5,1)
    elif mode == "base":
        unlit()
    scene.view_layers[0].material_override = override
    center, height = Vector(view["center"]), view["height"]
    choices = {"front": ((0, -1, .03), 0, 1.14),
               "detail": ((0, -1, .03), .23, .62),
               "threequarter": ((.64, -1, .15), .10, .95),
               "back": ((0, 1, .03), 0, 1.14)}
    for name in views:
        direction, offset, scale = choices[name]
        focal = center + Vector((0, 0, height * offset))
        camera.location = focal + Vector(direction).normalized() * height * 4
        camera.rotation_euler = (focal - camera.location).to_track_quat("-Z", "Y").to_euler()
        camera.data.ortho_scale = height * scale
        bpy.ops.render.render()
        bpy.data.images["Render Result"].save_render(str(dest / f"{stage}-{mode}-{name}.png"), scene=scene)


def main(request):
    dest = Path(request["output"])
    dest.mkdir(parents=True, exist_ok=True)
    view = request.get("frame") or frame(load(request["alignment"]))
    (dest / "frame.json").write_text(json.dumps(view), encoding="utf-8")
    for stage, data in request["stages"].items():
        for mode in data["modes"]:
            load(data["file"])
            render(stage, mode, view, dest, data.get("views", request.get("views", ["front", "detail"])))


if __name__ == "__main__":
    main(json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text(encoding="utf-8")))
