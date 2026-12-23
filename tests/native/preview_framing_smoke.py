"""Native Blender regression: blender -b --python-exit-code 1 --python tests/native/preview_framing_smoke.py."""
import json
from pathlib import Path
import runpy
import sys
import tempfile

import bpy

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "src/stack3d/engines/blender/render-import-cpu.py"
preview = runpy.run_path(str(SCRIPT))


def cube(name, size, location):
    bpy.ops.mesh.primitive_cube_add(size=size, location=location)
    bpy.context.object.name = name


def run():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        asset = tmp / "rig.glb"
        # Start with a real animated GLB and add separate renderable meshes.
        sys.argv = ["blender", "--", str(asset)]
        runpy.run_path(str(ROOT / "tests/native/create_rig_fixture.py"))
        cube("Separate head", 0.3, (0, 0, 1.15))
        cube("Side prop", 0.2, (0.9, 0, 0.5))
        bpy.ops.export_scene.gltf(filepath=str(asset), export_format="GLB")
        evidence = []
        for disable_shapes in (False, True):
            bpy.ops.wm.read_factory_settings(use_empty=True)
            bpy.ops.import_scene.gltf(
                filepath=str(asset), merge_vertices=True,
                disable_bone_shape=disable_shapes,
            )
            rigs = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]
            assert len(rigs) == 1
            shape = next(iter(rigs[0].pose.bones)).custom_shape
            if disable_shapes:
                assert shape is None
            else:
                assert shape is not None, "Fixture must exercise an imported bone shape"
                # Force a wide offset so the helper provably changes raw bounds.
                shape.location.x = 50
                cube("Hidden render utility", 10, (-50, 0, 0))
                bpy.context.object.hide_render = True
            out = tmp / ("without-shape" if disable_shapes else "with-shape")
            preview["render_preview"](out)
            for view in ("front", "back", "threequarter", "side"):
                assert (out / (view + ".png")).stat().st_size > 1000
            f = json.loads((out / "framing.json").read_text())
            assert set(f["objects"]) == {"Animated block", "Separate head", "Side prop"}, f
            assert f["objects"]["Side prop"][1][0] > f["objects"]["Animated block"][1][0], f
            assert f["objects"]["Separate head"][1][2] > f["objects"]["Animated block"][1][2], f
            evidence.append(f)
        assert evidence[0] == evidence[1], evidence
        print("PASS: Blender preview and landmark calibration invariant to bone widgets; body, head and prop retained.")


if __name__ == "__main__":
    run()
