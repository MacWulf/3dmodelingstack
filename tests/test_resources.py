import importlib.util
import json
import re
import tempfile
import unittest
from pathlib import Path
from stack3d.platform.catalog import BASE as w


def load(rel):
    return json.loads((w / rel).read_text(encoding="utf-8-sig"))


def module(name, filename):
    m = importlib.util.spec_from_file_location(
        name, w / "adapters/pixelartistry" / filename
    )
    out = importlib.util.module_from_spec(m)
    m.loader.exec_module(out)
    return out


class ResourceTests(unittest.TestCase):
    def test_source_pins(self):
        manifest = load("resources/sources.json")
        for name in (
            "ComfyUI",
            "PixelArtistry-Split-Character",
            "PixelArtistry-Animated-Characters",
            "UniRig",
            "CuMeshWheel",
        ):
            self.assertRegex(manifest[name][1], r"^[0-9a-f]{40}$")
        for x in manifest["nodes"].values():
            self.assertRegex(x[1], r"^[0-9a-f]{40}$")

    def test_model_integrity_manifest(self):
        m = load("resources/models.json")
        self.assertEqual(len(m), 15)
        for path, entry in m.items():
            self.assertRegex(entry["sha256"], r"^[0-9a-f]{64}$")
            self.assertNotIn("..", Path(path).parts)
            if entry["source"].startswith("https:"):
                self.assertRegex(entry["source"], r"/resolve/[0-9a-f]{40}/")

    def test_motion_contract(self):
        c = load("resources/templates/quaternius-walk-in-place.json")
        self.assertEqual(c["fps"], 24)
        self.assertEqual(len(c["frames"]), 33)
        bones = set(c["frames"][0]["rotations"])
        self.assertIn("pelvis", bones)
        self.assertGreater(len(bones), 15)
        for i, k in enumerate(c["frames"]):
            self.assertEqual(i, k["frame"])
            self.assertEqual(bones, set(k["rotations"]))
            for n in bones:
                self.assertEqual(len(k["rotations"][n]), 4)

    def test_template_contract(self):
        split = load("resources/templates/split.template.json")
        self.assertEqual({"body", "head"}, set(split))
        self.assertGreater(split["head"]["crop"]["width"], 0)
        fit = load("resources/templates/placement.template.json")
        self.assertIn("head", fit["placements"])
        self.assertEqual([], fit["body_cuts"])
        mapping = load("resources/templates/bone-map.template.json")["map"]
        self.assertTrue(
            set(mapping.values())
            <= set(
                load("resources/templates/quaternius-walk-in-place.json")["frames"][0][
                    "rotations"
                ]
            )
        )

    def test_split_prunes_inactive_parts(self):
        q = module("pixelartistry_split", "split.py")

        def node(t, **p):
            return {"class_type": t, "inputs": p}

        g = {
            "1": node("LoadImage", image="a.png"),
            "2": node("TextEncodeQwenImage21", prompt="A", image=["1", 0]),
            "3": node("ImageCrop", image=["1", 0], x=0, y=0, width=2, height=2),
            "4": node("TextEncodeQwenImage21", image=["3", 0], prompt="B"),
            "5": node("SaveImage", images=["2", 0], filename_prefix="split_parts/body"),
            "6": node("SaveImage", images=["4", 0], filename_prefix="split_parts/head"),
            "7": node("SaveImage", images=["4", 0], filename_prefix="split_parts/leg"),
        }
        x = q.configure_split(
            g,
            {
                "body": {"prompt": "new body"},
                "head": {
                    "prompt": "new head",
                    "crop": {"x": 10, "y": 20, "width": 30, "height": 40},
                },
            },
        )
        self.assertEqual(set(x), set("123456"))
        self.assertEqual(x["3"]["inputs"]["y"], 20)
        self.assertEqual(x["4"]["inputs"]["prompt"], "new head")
        isolated = q.configure_split(
            g,
            {
                "glasses": {
                    "prompt": "temples",
                    "crop": dict(x=0, y=0, width=12, height=8),
                }
            },
        )
        self.assertEqual(set(isolated), set("1346"))
        self.assertEqual(
            isolated["6"]["inputs"]["filename_prefix"], "split_parts/glasses"
        )

    def test_quality_settings(self):
        from stack3d.adapters.pixelartistry import recipes
        self.assertEqual(recipes.quality("auto", [dict(free_mib=11000)])["steps"], 25)
        self.assertEqual(recipes.quality("auto", [])["name"], "preview")
        graph = {
            str(k): {"class_type": kind, "inputs": {field: 4, "seed": 0}}
            for k, kind, field in [
                (358, "UTXGenerateTextureViewsV23", "steps"),
                (364, "UTXGenerateTextureViewsV23", "steps"),
                (374, "UTXUnwrapMeshUVV25", "atlas_size"),
                (377, "UTXFastSurfaceTextureBaker", "texture_size"),
            ]
        }
        recipes.apply_texture(graph, "production", 7)
        for k in ["358", "364"]:
            self.assertEqual(graph[k]["inputs"], {"steps": 25, "seed": 7})
        self.assertEqual(graph["377"]["inputs"]["texture_size"], 4096)
        graph["377"]["inputs"]["texture_size"] = ["link", 1]
        with self.assertRaises(ValueError):
            recipes.apply_texture(graph, "preview")


class StandaloneScripts(unittest.TestCase):
    def test_repair_help_without_installed_dependencies(self):
        import subprocess
        import sys

        script = Path(__file__).resolve().parents[1] / "scripts/repair_character.py"
        with tempfile.TemporaryDirectory() as work:
            result = subprocess.run(
                [sys.executable, "-I", "-S", str(script), "--help"],
                cwd=work,
                capture_output=True,
                text=True,
                timeout=30,
                check=True,
            )
        self.assertIn("--blender", result.stdout)

    def test_blender_discovery_respects_workspace_without_installed_metadata(self):
        from stack3d.blender import find_blender
        from unittest.mock import patch

        with (
            tempfile.TemporaryDirectory() as work,
            patch("shutil.which", return_value="system-blender"),
        ):
            self.assertEqual(find_blender(work), "system-blender")
            (Path(work) / "settings.json").write_text(
                json.dumps({"blender": "local-blender"}), encoding="utf-8-sig"
            )
            self.assertEqual(find_blender(work), "local-blender")

    def test_workspace_created_before_blender_install_can_rediscover_it(self):
        from unittest.mock import patch
        from stack3d.blender import find_blender
        from stack3d.platform.catalog import tools

        with (
            tempfile.TemporaryDirectory() as work,
            patch("shutil.which", return_value=None),
            patch("stack3d.blender._windows_blender", return_value="new-install"),
        ):
            root = Path(work)
            (root / "settings.json").write_text('{"blender":"blender"}')
            self.assertEqual(find_blender(root), "new-install")
            self.assertEqual(tools(root)["blender"], "new-install")
            (root / "settings.json").write_text('{"blender":"operator-selected"}')
            self.assertEqual(tools(root)["blender"], "operator-selected")

    def test_blank_discovery_settings_match_the_default_fingerprint(self):
        from unittest.mock import patch
        from stack3d.platform.catalog import settings, tools
        with tempfile.TemporaryDirectory() as work, patch("stack3d.platform.catalog.find_blender", return_value="detected-blender"):
            root = Path(work)
            baseline = settings(root)
            for blank in (None, "", "  "):
                (root / "settings.json").write_text(json.dumps({"blender": blank, "godot": blank}), encoding="utf-8")
                self.assertEqual(settings(root), baseline)
                self.assertEqual(tools(root)["blender"], "detected-blender")
            (root / "settings.json").write_text(json.dumps({"blender": "explicit-blender"}), encoding="utf-8")
            self.assertEqual(tools(root)["blender"], "explicit-blender")
