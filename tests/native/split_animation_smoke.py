"""Native regression: the geometry-only split preserves fractional animation keys."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def fixture():
    import bpy
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, 0.5))
    mesh = bpy.context.object
    bpy.ops.object.transform_apply(location=True, rotation=False, scale=True)
    if "raised" in sys.argv:
        # Two outlying hands crossing neck height, in the same skinned mesh.
        for x in (-2, 2):
            bpy.ops.mesh.primitive_cube_add(size=.25, location=(x, 0, .5))
        for obj in sc.objects:
            obj.select_set(True)
        bpy.context.view_layer.objects.active = mesh
        bpy.ops.object.join()
    bpy.ops.object.armature_add(enter_editmode=True)
    rig = bpy.context.object
    bone = rig.data.edit_bones[0]
    bone.name = "root"
    bone.head, bone.tail = (0, 0, 0), (0, 0, 1)
    bpy.ops.object.mode_set(mode="OBJECT")
    group = mesh.vertex_groups.new(name="root")
    group.add(list(range(len(mesh.data.vertices))), 1, "REPLACE")
    mod = mesh.modifiers.new("Rig", "ARMATURE")
    mod.object = rig
    mesh.parent = rig
    pose = rig.pose.bones["root"]
    pose.rotation_mode = "QUATERNION"
    from mathutils import Quaternion
    sc.render.fps = 120
    sc.frame_start, sc.frame_end = 0, 37
    for frame in range(38):
        pose.rotation_quaternion = Quaternion((1, 0, 0), (frame % 5) * 0.1)
        pose.keyframe_insert(data_path="rotation_quaternion", frame=frame)
    rig.animation_data.action.name = "Fractional"
    sc.frame_set(0)
    bpy.ops.export_scene.gltf(filepath=sys.argv[-1], export_format="GLB",
                              export_animations=True, export_force_sampling=True)


def run():
    blender, godot = sys.argv[1:3]
    def call(script, *args):
        subprocess.run([blender, "-b", "--factory-startup", "--threads", "4",
                        "--python-exit-code", "1", "--python", str(script),
                        "--", *map(str, args)], check=True, timeout=120)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        src = folder / "source.glb"
        call(__file__, "fixture", src)
        spec = folder / "plane.json"
        spec.write_text(json.dumps({"point": [0, 0, .5], "normal": [0, 0, 1]}))
        out = folder / "split"
        call(ROOT / "src/stack3d/engines/blender/split_coherent.py", src, spec, out)
        (folder / "project.godot").write_text('[application]\nconfig/name="Split regression"\n')
        report = folder / "pose.json"
        subprocess.run([godot, "--headless", "--path", str(folder), "--script",
                        str(ROOT / "src/stack3d/engines/godot/compare_pose.gd"), "--",
                        str(src), str(out / "character.glb"), "Fractional", str(report)],
                       check=True, timeout=120)
        result = json.loads(report.read_text())
        assert result["duration_difference_s"] < 1e-4, result
        assert result["rotation_difference_deg"] < .05, result
        assert result["position_difference"] < 1e-5, result
        seam = json.loads((out / "seam.json").read_text())
        assert seam["max_gap_asset_units"] < 1e-5 and seam["paired_seam_vertices"] > 2
        print("PASS fractional motion preservation", result)
        raised = folder / "raised.glb"
        call(__file__, "raised", "fixture", raised)
        spec.write_text(json.dumps({"point": [0, 0, .5], "normal": [0, 0, 1], "radius": 1}))
        out = folder / "local"
        call(ROOT / "src/stack3d/engines/blender/split_coherent.py", raised, spec, out)
        local = json.loads((out / "seam.json").read_text())
        assert local["paired_seam_vertices"] == seam["paired_seam_vertices"]
        call(__file__, "check-hands", out / "character.glb")
        print("PASS raised hands stay on body")


if __name__ == "__main__":
    if "--" in sys.argv and sys.argv[-2] == "check-hands":
        import bpy
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=sys.argv[-1])
        for name in ("head", "body"):
            mesh = bpy.data.objects[name]
            tips = [v for v in mesh.data.vertices if abs((mesh.matrix_world @ v.co).x) > 1]
            assert bool(tips) == (name == "body")
    elif "--" in sys.argv and sys.argv[-2] == "fixture":
        fixture()
    else:
        run()
