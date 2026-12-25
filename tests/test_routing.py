import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_platform import fixture

from stack3d.platform import catalog, cli, components, flow, routing, three
from stack3d.storage import atomic
from stack3d.orchestrator import Orchestrator


class Routing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        cli.init(self.root)
        (self.root / "imports/ref.png").write_bytes(b"fixture")
        fixture(self.root / "imports/model.glb")
        self.enterContext(patch.object(catalog, "gpu", return_value=[]))
        self.enterContext(patch("stack3d.platform.planning.gpu", return_value=[]))

    def register(self, name, traits):
        cli.manage(
            self.root,
            "install-component",
            {
                "id": name,
                "version": "1",
                "stage": "generate",
                "traits": traits,
                "network": False,
                "paid": False,
                "argv": [sys.executable, "{brief}", "{output}"],
            },
        )

    def test_new_adapter_and_replayable_plan(self):
        self.register("a", [])
        self.register("b", ["thin-parts"])
        route = routing.recommend(
            self.root, "mesh", "ref.png", prefer={"generate": ["thin-parts"]}
        )
        self.assertEqual(route["arguments"]["overrides"], {"generate": "b"})
        self.assertEqual([s["stage"] for s in route["steps"]], ["generate", "verify"])
        job = flow.create(self.root, "test", **route["arguments"])
        self.assertEqual(flow.load(self.root, job["id"])["plan"], route["steps"])
        self.assertEqual(catalog.defaults(self.root)["active"], {})

    def test_unavailable_adapter_and_pins(self):
        self.register("cpu", [])
        self.register("large", ["detail"])
        path = self.root / "components/large.json"
        atomic(path, {**catalog.read(path), "min_vram_gb": 24})

        def route(**kw):
            return routing.recommend(
                self.root, "mesh", "ref.png", prefer={"generate": ["detail"]}, **kw
            )

        self.assertEqual(route()["steps"][0]["component"], "cpu")
        self.assertIn(
            "required GPU memory", route(overrides={"generate": "large"})["missing"]
        )
        atomic(self.root / "selection.json", {"active": {"generate": "large"}})
        self.assertIn("required GPU memory", route()["missing"])
        self.assertFalse(route(overrides={"generate": "cpu"})["missing"])

    def test_hybrid_image_preserves_clean_reference_preparation(self):
        with self.assertRaisesRegex(ValueError, "plan_components"):
            routing.recommend(self.root, "mesh", "ref.png", extras=["ornaments"])
        self.register("image-only", ["detail"])
        rows = [{"label": "frames", "kind": "glasses", "regular": True,
                 "evidence": "two regular frames"}]
        route = components.recommend(self.root, "ref.png", "mesh", rows, [], "auto", None,
                                     {"generate": ["detail"], "ornaments": ["detail"]})
        self.assertEqual([s["stage"] for s in route["steps"]],
                         ["prepare", "generate", "ornaments", "verify"])
        self.assertEqual(route["steps"][1]["component"], "pixelartistry")
        self.assertIn("Requires reviewed clean-reference preparation",
                      next(c for d in route["decisions"] if d["stage"] == "generate"
                           for c in d["candidates"] if c["id"] == "image-only")["missing"])
        self.assertIn("ornaments", [d["stage"] for d in route["decisions"]])
        with self.assertRaisesRegex(ValueError, "clean-reference"):
            components.recommend(self.root, "ref.png", "mesh", rows, [], "auto",
                                 {"generate": "image-only"}, None)
        with self.assertRaisesRegex(ValueError, "plan_components"):
            flow.create(self.root, "test", "ref.png", target="mesh", extras=["ornaments"])
        self.assertEqual(flow.create(self.root, "test", **route["arguments"])["status"], "draft")

    def test_low_poly_is_explicit_and_never_provisions(self):
        before = set(self.root.rglob("*"))
        with patch.object(catalog, "doctor", side_effect=AssertionError("not a provisioning plan")):
            route = routing.recommend(self.root, "low-poly", "ref.png")
        self.assertEqual(route["component"], "meshaxiom")
        self.assertEqual(route["mode"], "manual-opt-in")
        self.assertFalse(route["automatic_download"])
        self.assertFalse(route["automatic_execution"])
        self.assertEqual(route["guidance"], {"topic": "low-poly-guide"})
        self.assertEqual(set(self.root.rglob("*")), before)
        self.assertNotIn("meshaxiom", catalog.catalog(self.root))
        with self.assertRaisesRegex(ValueError, "image"):
            routing.recommend(self.root, "low-poly", "model.glb")
        (self.root / "outside.png").write_bytes(b"outside")
        with self.assertRaises(ValueError):
            routing.recommend(self.root, "low-poly", "../outside.png")
        with self.assertRaises(ValueError):
            routing.recommend(self.root, "low-poly", "ref.png", overrides={"generate": "meshaxiom"})
        plan = routing.recommend(self.root, "mesh", "ref.png")
        self.assertEqual(plan["steps"][0]["component"], "pixelartistry")

    def test_motion_design_is_manual_and_requires_a_rig(self):
        before = set(self.root.rglob("*"))
        with patch.object(flow, "validate_glb", return_value={"skins": [{}]}):
            route = routing.recommend(self.root, "motion-design", "model.glb")
        self.assertEqual(route["guidance"], {"topic": "motion-design-guide"})
        self.assertEqual(route["mode"], "manual-opt-in")
        self.assertFalse(route["automatic_download"])
        self.assertFalse(route["automatic_execution"])
        for key in ("ardy_adapter", "ardy_setup", "ardy_requirements", "soma_clip_adapter"):
            self.assertTrue(Path(route["motion_routes"][key]).is_file())
        self.assertTrue(Path(route["optional_proxy_skin"]["script"]).is_file())
        self.assertEqual(set(self.root.rglob("*")), before)
        with patch.object(flow, "validate_glb", return_value={}):
            with self.assertRaisesRegex(ValueError, "Rig"):
                routing.recommend(self.root, "motion-design", "model.glb")
        with self.assertRaisesRegex(ValueError, "rigged"):
            routing.recommend(self.root, "motion-design", "ref.png")

    def test_ground_correction_is_optional_and_precedes_split(self):
        with patch.object(flow, "validate_glb", return_value={"skins":[{}],"animations":[{}]}):
            normal = routing.recommend(self.root, "animated", "model.glb")
            fixed = routing.recommend(self.root, "animated", "model.glb", extras=["ground","split"])
        self.assertEqual([x["stage"] for x in normal["steps"]], ["verify"])
        self.assertEqual([x["stage"] for x in fixed["steps"]], ["ground","split","verify"])
        self.assertEqual(fixed["steps"][0]["required"], ["ground"])
        self.assertEqual(fixed["steps"][0]["component"], "blender-ground-contact")
        self.assertNotIn("ground", catalog.defaults(self.root)["active"])
        with self.assertRaisesRegex(ValueError,"single intact"):
            routing.recommend(self.root,"animated","ref.png",extras=["ground","finish"])

    def test_skip_existing_work(self):
        with patch.object(
            flow, "validate_glb", return_value={"skins": [{}], "animations": [{}]}
        ):
            route = routing.recommend(self.root, "animated", "model.glb")
        self.assertEqual([s["stage"] for s in route["steps"]], ["verify"])
        self.assertIn(
            "verify_godot_import", routing.recommend(self.root, "godot")["tools"]
        )
        self.assertIn(
            "repair_asset_version", routing.recommend(self.root, "repair")["tools"]
        )

    def test_godot_uses_the_configured_executable(self):
        atomic(self.root / "settings.json", {"godot": sys.executable})
        self.assertFalse(routing.recommend(self.root, "godot")["missing"])
        folder = self.root / "imports"
        with patch.object(Orchestrator, "_load", return_value={"versions": [{"folder": str(folder)}]}), \
             patch("stack3d.orchestrator.verify", return_value="GODOT_MESHES=1") as verify:
            self.assertEqual(Orchestrator(self.root).verify_godot("job", 1)["status"], "pass")
            verify.assert_called_once_with(folder / "asset.glb", executable=sys.executable)

    def test_preview_boundaries(self):
        fixture(self.root / "imports/external.glb", external=True)
        fixture(self.root / "outside.glb")
        for name in ("external.glb", "../outside.glb", "ref.png"):
            with self.assertRaises(ValueError):
                routing.recommend(self.root, "preview", name)
        (self.root / three.ARCHIVE).write_bytes(b"wrong archive")
        with self.assertRaisesRegex(ValueError, "provision"):
            three.preview(self.root, "model.glb")
        self.assertFalse((self.root / "previews").exists())

    def test_invalid_traits(self):
        with self.assertRaises(ValueError):
            self.register("bad", ["invalid trait"])
