import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

import trimesh
from stack3d.adapters.partcrafter.run import arguments, export_parts


class PartCrafterProps(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ref = self.root / "fixture.png"
        self.ref.touch()
        self.output = self.root / "out"
        self.argv = ["--weights", str(self.root / "weights"), "--image", str(self.ref),
                     "--output", str(self.output), "--parts"]

    def test_bad_parts_and_existing_destination(self):
        with contextlib.redirect_stderr(io.StringIO()):
            for bad in ("1", "17", "x"):
                with self.assertRaises(SystemExit):
                    arguments([*self.argv, bad])
            self.assertEqual(arguments([*self.argv, "3"]).parts, 3)
            self.output.mkdir()
            with self.assertRaises(SystemExit):
                arguments([*self.argv, "3"])

    def test_invalid_part_has_no_complete_output(self):
        with self.assertRaises(ValueError):
            export_parts([trimesh.creation.box(), None], 2, self.output, {})
        self.assertFalse(self.output.exists())

    def test_glb_roundtrip_preserves_two_objects_and_placement(self):
        a = trimesh.creation.box()
        b = trimesh.creation.box()
        b.apply_translation([3, 0, 0])
        export_parts([a, b], 2, self.output, {"seed": 42})
        manifest = json.loads((self.output / "manifest.json").read_text())
        self.assertEqual(manifest["status"], "needs_visual_review")
        self.assertEqual(len(manifest["parts"]), 2)
        scene = trimesh.load(str(self.output / manifest["assembly"]), force="scene")
        self.assertEqual(set(scene.graph.nodes_geometry), {"part_00", "part_01"})
        self.assertAlmostEqual(scene.bounds[1, 0], 3.5)
        part = trimesh.load(str(self.output / "part_01.glb"), force="scene")
        self.assertAlmostEqual(part.bounds[0, 0], 2.5)
