"""Hybrid planning and validation work without Node, Blender, inference or credentials."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from stack3d.platform import cli, components, flow, ornaments, planning
from stack3d.platform.catalog import BASE
from stack3d.storage import read


def observation(kind, **flags):
    return {"kind": kind, "label": kind, "evidence": "synthetic reference", **flags}


class Hybrid(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        cli.init(self.root)
        (self.root / "imports/ref.png").write_bytes(b"synthetic")
        self.recipes = read(BASE / "resources/templates/ornaments.template.json")

    def test_evidence_and_anatomy(self):
        result = components.classify(
            [
                observation("hand", detailed=True, covered_seam=True, count=2),
                observation("head", covered_seam=True),
                observation("foot", detailed=True),
                observation("glasses", regular=True),
                observation("button", regular=True, count=4),
                observation("ring", regular=True, visible=False),
                observation("accessory", detailed=True),
            ]
        )
        self.assertEqual(result["parts"], ["hand", "head", "accessory"])
        self.assertEqual(
            [r["route"] for r in result["decisions"]],
            [
                "separate",
                "separate",
                "base",
                "procedural",
                "procedural",
                "base",
                "separate",
            ],
        )
        self.assertEqual(result["recipes"][1]["count"], 4)

    def test_irregular_decoration_uses_separate_reconstruction(self):
        plan = components.classify([observation("ornament", detailed=True)])
        self.assertEqual(plan["parts"], ["accessory"])
        self.assertEqual(plan["decisions"][0]["part"], "accessory")

    def test_unknown_detail_requires_review(self):
        with self.assertRaisesRegex(ValueError, "Resolve"):
            flow.create(
                self.root,
                "test",
                "ref.png",
                observations=[observation("other", detailed=True)],
            )

    def test_approval_scope(self):
        rows = [observation("glasses", regular=True)]
        with self.assertRaisesRegex(ValueError, "Resolve"):
            flow.create(self.root, "test", "ref.png", observations=rows)
        with self.assertRaisesRegex(ValueError, "Match approved"):
            ornaments.validate(self.recipes, components.classify(rows))
        with self.assertRaisesRegex(ValueError, "unique"):
            components.classify(rows + rows)

    def test_unsupported_sources_and_rigs(self):
        for source in ["rigged", "animated"]:
            with self.assertRaisesRegex(ValueError, "unrigged"):
                planning.plan(self.root, source, "animated", ["ornaments"])
        with self.assertRaisesRegex(ValueError, "blender-humanoid"):
            planning.plan(
                self.root, "mesh", "animated", ["ornaments"], {"rig": "unirig"}
            )
        with self.assertRaisesRegex(ValueError, "split"):
            planning.plan(self.root, "mesh", "animated", ["split", "ornaments"])

    def test_host_before_attachments_and_rig(self):
        with patch("shutil.which", return_value=None):
            steps = planning.plan(
                self.root, "mesh", "animated", ["finish", "ornaments"], parts=["hand"]
            )
        self.assertEqual(
            [s["stage"] for s in steps],
            ["part", "assemble", "finish", "ornaments", "rig", "animate", "verify"],
        )
        self.assertEqual(steps[4]["component"], "blender-humanoid")
        self.assertIn("Node.js", steps[3]["missing"])
        self.assertIn("Blender", steps[3]["missing"])
        self.assertIn("provision threejs", str(steps[3]["missing"]))

    def test_no_programs_unbounded_or_nonfinite_input(self):
        first = self.recipes[0]
        self.assertTrue(ornaments.validate(self.recipes, None))
        for bad in [
            {"script": "user.js"},
            {"count": 25},
            {"width": float("inf")},
            {"width": 0},
            {"anchor": [0, float("nan")]},
            {"label": "../../file"},
            {"count": 2},
            {
                "generator": "custom",
                "primitives": [{"shape": "tube", "points": [[0, 0, 0]]}],
            },
        ]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                ornaments.validate([{**first, **bad}], None)
