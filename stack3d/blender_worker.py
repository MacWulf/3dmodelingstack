"""Runs inside Blender 4.x; never executes Python contained in imported assets."""
import sys
import json
import math
from pathlib import Path
import bpy
from mathutils import Vector

def meshes():
    return [o for o in bpy.context.scene.objects if o.type == "MESH"]

def report():
    objects = meshes()
    tris, verts, degenerate, missing_uv, nonfinite = 0, 0, 0, 0, 0
    for obj in objects:
        mesh = obj.data
        mesh.calc_loop_triangles()
        tris += len(mesh.loop_triangles)
        verts += len(mesh.vertices)
        degenerate += sum(t.area < 1e-12 for t in mesh.loop_triangles)
        missing_uv += not bool(mesh.uv_layers)
        nonfinite += sum(not all(math.isfinite(x) for x in v.co) for v in mesh.vertices)
    rigs = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]
    return {"meshes":len(objects), "triangles":tris, "vertices":verts,
            "degenerate_triangles":degenerate, "nonfinite_vertices":nonfinite,
            "meshes_without_uv":missing_uv, "armatures":len(rigs),
            "bones":sum(len(r.data.bones) for r in rigs),
            "animations":sorted(a.name for a in bpy.data.actions),
            "materials":len({m.name for o in objects for m in o.data.materials if m})}

def export_model(path, apply_modifiers=False):
    bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB",
                              export_animations=True, export_yup=True, export_apply=apply_modifiers)

def bounds():
    points = [o.matrix_world @ Vector(c) for o in meshes() for c in o.bound_box]
    lo = Vector(tuple(min(p[i] for p in points) for i in range(3)))
    hi = Vector(tuple(max(p[i] for p in points) for i in range(3)))
    return (lo+hi)/2, max((hi-lo).length, 0.1)


def save_render(path):
    bpy.ops.render.render()
    bpy.data.images["Render Result"].save_render(filepath=str(path), scene=bpy.context.scene)


def previews(out):
    center, diameter = bounds()
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 32
    scene.cycles.use_denoising = False
    scene.render.resolution_x = 320
    scene.render.resolution_y = 320
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.world = scene.world or bpy.data.worlds.new("Preview world")
    scene.world.color = (0.25, 0.25, 0.25)
    for position, power in [((3,-4,5), 1300), ((-3,2,4), 900), ((0,4,0), 500)]:
        data = bpy.data.lights.new("preview", "AREA")
        light = bpy.data.objects.new("preview", data)
        scene.collection.objects.link(light)
        light.location = center + Vector(position) * diameter / 3
        light.rotation_euler = (center-light.location).to_track_quat("-Z","Y").to_euler()
        data.energy = power * diameter**2 / 4
        data.shape = "DISK"
        data.size = diameter
    data = bpy.data.cameras.new("preview")
    cam = bpy.data.objects.new("preview", data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    data.type = "ORTHO"
    data.ortho_scale = diameter * 1.15
    for name, direction in [("front",(0,-1,0)),("back",(0,1,0)),("side",(1,0,0)),("threequarter",(1,-2,1))]:
        cam.location = center + Vector(direction).normalized() * diameter * 2
        cam.rotation_euler = (center-cam.location).to_track_quat("-Z","Y").to_euler()
        save_render(out / (name+".png"))

def prepare(req):
    out = Path(req["output"])
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=req["input"])
    if not meshes():
        raise ValueError("No mesh in imported GLB")
    # Optional fixes are explicitly requested, not destructive defaults.
    if req.get("merge_distance"):
        import bmesh
        for o in meshes():
            if o.data.shape_keys or any(m.type == "ARMATURE" for m in o.modifiers):
                continue
            bm = bmesh.new()
            bm.from_mesh(o.data)
            bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=req["merge_distance"])
            bm.to_mesh(o.data)
            bm.free()
    before = report()
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=str(out/"asset.blend"))
    export_model(out/"asset.glb")
    lods = []
    if not before["armatures"]:
        for i, ratio in enumerate(req.get("lod_ratios", []), 1):
            mods = []
            for o in meshes():
                m = o.modifiers.new("LOD", "DECIMATE")
                m.ratio = ratio
                mods.append((o,m))
            export_model(out/f"lod{i}.glb", apply_modifiers=True)
            lods.append(f"lod{i}.glb")
            for o,m in mods:
                o.modifiers.remove(m)
    previews(out)
    # Test the exported file, rather than assuming a successful exporter is sufficient.
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(out/"asset.glb"))
    after = report()
    lod_metrics = {}
    for lod in lods:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=str(out/lod))
        lod_metrics[lod] = report()
    result = {"source":before, "roundtrip":after, "lods":lods, "lod_metrics":lod_metrics,
              "render_views":["front.png","back.png","side.png","threequarter.png"]}
    (out/"technical.json").write_text(json.dumps(result, indent=2))
if __name__ == "__main__":
    prepare(json.loads(Path(sys.argv[sys.argv.index("--")+1]).read_text()))
