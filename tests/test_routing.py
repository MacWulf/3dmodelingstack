import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_platform import fixture

from stack3d.platform import catalog, cli, flow, routing, three
from stack3d.storage import atomic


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
