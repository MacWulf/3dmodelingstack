"""Native stages dispatched by the existing isolated Blender runner."""
import json
from pathlib import Path
import sys
import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from blender_worker import previews, report, save_render
from character_rig import CLIPS, animate, fit, pack_actions, refine_weights, skin, skin_report
from mesh_quality import diagnose, diagnostic_image, silhouette, silhouette_iou, silhouette_regions
from repair_worker import active, load_static
from adapters.trellis2 import read_glb


def box(obj):
    points = [obj.matrix_world @ Vector(point) for point in obj.bound_box]
    return [[func(p[axis] for p in points) for axis in range(3)] for func in (min, max)]


def analyze(obj, out, req):
    metrics, points, triangles, regions = diagnose(obj)
    result = {"mesh": report(), "geometry": metrics}
    result["regions"] = diagnostic_image(out / "geometry-mask.png", points, triangles, regions)
    if req.get("reference_silhouette"):
        reference = json.loads(Path(req["reference_silhouette"]).read_text(encoding="utf-8"))
        projected = silhouette(obj, reference["bounds"])
        result["silhouette_iou"] = silhouette_iou(reference["projections"], projected)
        result["silhouette_regions"] = silhouette_regions(reference["projections"], projected)
    if req.get("render"):
        previews(out)
    return result


def rig_model(obj, out, req):
    if len(obj.data.polygons) > req["face_limit"]:
        raise ValueError("Simplify geometry before rigging")
    active(obj)
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    rig, height = fit(obj, req.get("landmarks", {}), req["pose"])
    skin(obj, rig, height, req["method"])
    actions = animate(rig)
    result = skin_report(obj, rig, height, actions)
    if req["method"] == "refined" and result["strain_vertices"]:
        refine_weights(obj, rig, result["strain_vertices"])
        result = skin_report(obj, rig, height, actions)
    pack_actions(rig, actions)
    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=str(out / "character.blend"))
    bpy.ops.export_scene.gltf(filepath=str(out / "character.glb"), export_format="GLB",
                              export_animations=True, export_animation_mode="NLA_TRACKS",
                              export_nla_strips=True)
    if req.get("render", True):
        # Create the shared preview lighting and camera in the rest pose.
        previews(out)
        camera = bpy.context.scene.camera
        center = sum((Vector(v) for v in box(obj)), Vector((0, 0, 0))) / 2
        camera.location = center + Vector((1, -2, .5)).normalized() * height * 3
        camera.rotation_euler = (center - camera.location).to_track_quat("-Z", "Y").to_euler()
        for name, action in actions.items():
            rig.animation_data.action = action
            for sample, offset in enumerate((CLIPS[name][0] // 4, CLIPS[name][0] * 3 // 4), 1):
                bpy.context.scene.frame_set(1 + offset)
                save_render(out / f"{name.lower()}-{sample}.png")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(out / "character.glb"))
    result["roundtrip"] = report()
    # Blender may add meshes as bone widgets on import. Check the actual GLB skin primitives.
    document = read_glb(out / "character.glb", require_pbr=False)
    primitives = [primitive for node in document["nodes"] if "skin" in node and "mesh" in node
                  for primitive in document["meshes"][node["mesh"]]["primitives"]]
    result["export_skin"] = {
        "skins": len(document.get("skins", [])),
        "triangles": sum(document["accessors"][p["indices"]]["count"] // 3 for p in primitives),
        "weighted": bool(primitives) and all({"JOINTS_0", "WEIGHTS_0"} <= p["attributes"].keys()
                                             for p in primitives),
        "animations": sorted(a["name"] for a in document.get("animations", [])),
    }
    return result


def main(req):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    stage = req["stage"]
    out = Path(req["output"])
    obj = load_static(req["input"])
    bpy.context.view_layer.update()
    if stage == "reference":
        bounds = box(obj)
        result = {"bounds": bounds, "projections": silhouette(obj, bounds)}
    elif stage == "analyze":
        result = analyze(obj, out, req)
    elif stage == "rig":
        result = rig_model(obj, out, req)
    else:
        raise ValueError(f"Unknown native stage {stage}")
    (out / f"{stage}.json").write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    main(json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text(encoding="utf-8")))
