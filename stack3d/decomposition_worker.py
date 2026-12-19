"""Blender-only static assembly: preserve independent mesh nodes and compare matched views."""
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Euler, Matrix, Vector

VIEWS = {"front": (0, -1, 0), "threequarter": (1, -2, .8), "side": (1, 0, 0), "back": (0, 1, 0)}


def model(path):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(path))
    imported = set(bpy.data.objects) - before
    meshes = sorted((o for o in imported if o.type == "MESH"), key=lambda o: o.name)
    if not meshes or any(o.type == "ARMATURE" for o in imported) or any(
        o.data.shape_keys or any(m.type == "ARMATURE" for m in o.modifiers) for o in meshes
    ) or any(o.animation_data and o.animation_data.action for o in imported):
        raise ValueError("This stage needs nonempty static GLBs: run before rigging or animation")
    for obj in meshes:
        matrix = obj.matrix_world.copy()
        obj.parent = None
        obj.matrix_world = matrix
        ensure_vertex_material(obj)
    for obj in imported - set(meshes):
        bpy.data.objects.remove(obj, do_unlink=True)
    return meshes


def ensure_vertex_material(obj):
    layer = obj.data.color_attributes.active_color
    if not layer or any(obj.data.materials):
        return
    mat = bpy.data.materials.new("Vertex colors")
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    color = nodes.new("ShaderNodeVertexColor")
    color.layer_name = layer.name
    bsdf = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
    mat.node_tree.links.new(color.outputs["Color"], bsdf.inputs["Base Color"])
    obj.data.materials.append(mat)


def stats(objects):
    triangles = 0
    points = []
    for obj in objects:
        obj.data.calc_loop_triangles()
        if not obj.data.loop_triangles:
            raise ValueError("Empty mesh in assembly")
        triangles += len(obj.data.loop_triangles)
        for v in obj.data.vertices:
            p = obj.matrix_world @ v.co
            if not all(math.isfinite(x) for x in p):
                raise ValueError("Nonfinite mesh coordinates")
            points.append(p)
    low = [min(v[i] for v in points) for i in range(3)]
    high = [max(v[i] for v in points) for i in range(3)]
    return {"meshes": len(objects), "triangles": triangles, "bounds": [low, high]}


def render_pair(output, sets, comparison):
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.render.resolution_x = scene.render.resolution_y = 360
    scene.render.threads_mode = "FIXED"
    scene.render.threads = 4
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 40
    scene.cycles.use_denoising = False  # Some Blender builds do not ship OpenImageDenoise.
    scene.world = scene.world or bpy.data.worlds.new("Comparison world")
    scene.world.color = (.18, .18, .18)
    data = bpy.data.cameras.new("comparison-camera")
    cam = bpy.data.objects.new("comparison-camera", data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    frame = [v["bounds"] for v in comparison.values() if isinstance(v, dict) and "bounds" in v]
    lo = Vector(tuple(min(x[0][i] for x in frame) for i in range(3)))
    hi = Vector(tuple(max(x[1][i] for x in frame) for i in range(3)))
    center, diameter = (lo + hi) / 2, max((hi - lo).length, .001)
    for direction, power in (((3, -4, 5), 165), ((-3, 2, 4), 85), ((0, 4, 0), 45)):
        light_data = bpy.data.lights.new("comparison-light", "AREA")
        light_data.energy, light_data.size = power * diameter**2, diameter
        light = bpy.data.objects.new("comparison-light", light_data)
        scene.collection.objects.link(light)
        light.location = center + Vector(direction) * diameter / 3
        light.rotation_euler = (center - light.location).to_track_quat("-Z", "Y").to_euler()
    data.type = "ORTHO"
    data.ortho_scale = diameter * 1.12
    data.clip_end = max(1000., 8 * diameter)
    data.clip_start = max(.00001, diameter * .0001)
    for variant, objects in sets.items():
        for other in sets.values():
            for o in other:
                o.hide_render = other is not objects
        for view, direction in VIEWS.items():
            pos = center + Vector(direction).normalized() * diameter * 2
            cam.location = pos
            cam.rotation_euler = (center - pos).to_track_quat("-Z", "Y").to_euler()
            scene.render.filepath = str(output / f"{variant}-{view}.png")
            bpy.ops.render.render(write_still=True)


def main(request):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    output = Path(request["output"])
    candidates, groups = [], {}
    for key, part in request["parts"].items():
        objects = model(part["source"])
        tf = part["transform"]
        rot = Euler(list(map(math.radians, tf["rotation_degrees_xyz"])), "XYZ")
        matrix = Matrix.Translation(Vector(tf["translation"])) @ rot.to_matrix().to_4x4() @ Matrix.Scale(tf["scale"], 4)
        for i, obj in enumerate(objects, 1):
            obj.name = f"{key}__{i:02d}"
            obj.data.name = obj.name
            obj.matrix_world = matrix @ obj.matrix_world
            obj["asset_part_id"] = key
        bpy.context.view_layer.update()
        groups[key] = stats(objects)
        candidates += objects
    bpy.ops.export_scene.gltf(filepath=str(output / "candidate.glb"), export_format="GLB",
                              export_extras=True, export_animations=False, export_yup=True)
    # Reimport what the downstream tools will actually use, not the pre-export scene.
    bpy.ops.wm.read_factory_settings(use_empty=True)
    candidates = model(output / "candidate.glb")
    exported = {key: sum(obj.get("asset_part_id") == key for obj in candidates) for key in groups}
    if exported != {key: val["meshes"] for key, val in groups.items()}:
        raise ValueError("GLB round-trip lost part membership")
    control = model(request["control"])
    comparison = {"control": stats(control), "candidate": stats(candidates),
                  "groups": groups, "exported_meshes_by_part": exported, "views": list(VIEWS)}
    render_pair(output, {"control": control, "candidate": candidates}, comparison)
    (output / "comparison.json").write_text(json.dumps(comparison, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main(json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text(encoding="utf-8")))
