import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from stack3d.character_pipeline import CRITERIA, CharacterPipeline, settings, visual_review


def review(score=90):
    return {"scores": dict.fromkeys(CRITERIA, score),
            "findings": "Protocol fixture review", "evidence": ["front.png"]}


def mock_glb(path):
    path.write_bytes(struct.pack("<4sII", b"glTF", 2, 20) + b"\x00" * 8)


class NativeMock:
    def repair(self, source, directory, options, geometry, timeout):
        directory.mkdir()
        mock_glb(directory / "asset.glb")
        return {"texture_coverage": {"hit_fraction": .99}}

    def character(self, run, source, directory, options, timeout):
        if run == "reference":
            (directory / "reference.json").write_text("{}")
            return {}
        if run == "analyze":
            return {"geometry": {"boundary_edges": 0, "nonmanifold_edges": 0, "winding_edges": 0,
                                 "degenerate_faces": 0, "intersection_pairs": 0},
                    "mesh": {"triangles": 5000, "meshes_without_uv": 0}, "silhouette_iou": [.94] * 4}
        directory.mkdir(exist_ok=True)
        mock_glb(directory / "character.glb")
        names = ["Idle", "Walk", "Run"]
        return {"unweighted_vertices": 0, "unnormalized_vertices": 0, "over_four_influences": 0,
                "clips": {n: {"finite": True, "max_displacement_height": .1, "max_strain_p95": .21,
                              "severely_strained_edges": 0} for n in names},
                "roundtrip": {"armatures": 1, "triangles": 5080, "animations": names},
                "export_skin": {"skins": 1, "weighted": True, "triangles": 5000, "animations": names}}


class CharacterPipelineTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "source.glb"
        self.raw = self.root / "raw.glb"
        mock_glb(self.source)
        mock_glb(self.raw)
        self.pipeline = CharacterPipeline(self.root / "work", NativeMock())

    def start(self, **options):
        return self.pipeline.start("A pose humanoid", self.source, self.raw, origin="fixture",
                                   license="fixture", options=options | {"render": False})

    @patch("stack3d.character_pipeline.verify", return_value="Godot fixture")
    def test_resume_and_visual_acceptance(self, _):
        state = self.start(max_candidates=2)
        job = state["id"]
        result = self.pipeline.run(job, 1)
        self.assertEqual(result["status"], "paused")
        self.assertEqual(result["best"], 1)
        self.assertIsNone(result["accepted"])
        restored = CharacterPipeline(self.pipeline.workspace, NativeMock())
        result = restored.run(job)
        self.assertEqual(result["status"], "needs_visual_review")
        self.assertEqual(len(result["candidates"]), 2)
        result = restored.review(job, 1, review())
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["accepted"], 1)
        self.assertEqual(self.source.read_bytes(), Path(result["sources"][0]["source"]).read_bytes())
        self.assertEqual(self.raw.read_bytes(), Path(result["sources"][0]["geometry"]).read_bytes())

    @patch("stack3d.character_pipeline.verify", side_effect=RuntimeError("Engine import failed"))
    def test_visual_score_cannot_override_gates(self, _):
        job = self.start(max_candidates=1)["id"]
        state = self.pipeline.run(job)
        self.assertEqual(state["status"], "stopped")
        self.assertFalse(state["candidates"][0]["checks"]["engine"])
        self.assertIsNone(self.pipeline.review(job, 1, review(100))["accepted"])

    def test_blocked_text_only_job(self):
        job = self.pipeline.start("A pose humanoid")["id"]
        result = self.pipeline.run(job)
        self.assertEqual(result["status"], "blocked")
        self.assertIn("Text-to-image", result["events"][0]["error"])
        self.assertFalse(result["sources"])
        self.assertEqual(result["credits"], 0)

    def test_reference_feedback_is_reused_and_views_are_retained(self):
        state = self.pipeline.start("A pose humanoid")
        generated = self.pipeline.folder(state["id"]) / "generated-001"
        state["events"].append({"stage": "generation"})
        def fake_adapter(stage, folder, request, timeout):
            self.assertEqual(stage, "references")
            self.assertEqual(folder, generated)
            if request["attempt"] == 1:
                return {"approved": False, "findings": "Missing feet"}
            self.assertEqual(request["feedback"], "Missing feet")
            for name in ("front.png", "side.png", "back.png"):
                (folder / name).write_bytes(b"fixture" * 20)
            return {"approved": True, "findings": "All test views present",
                    "views": ["front.png", "side.png", "back.png"]}
        with patch.object(self.pipeline, "adapter", side_effect=fake_adapter):
            with self.assertRaisesRegex(RuntimeError, "No compatible"):
                self.pipeline.generate_source(state, lambda: 60)
        self.assertEqual([Path(path).name for path in state["references"]],
                         ["front.png", "side.png", "back.png"])

    @patch("stack3d.character_pipeline.verify", return_value="Godot fixture")
    def test_interrupted_candidate_is_retained_and_never_accepted(self, _):
        state = self.start(max_candidates=2)
        job = state["id"]
        state["candidates"] = [{"number": 1, "source_index": 0, "strategy": "solid-voxel",
                                "status": "running", "stages": [{"status": "running", "started_at": 0}]}]
        self.pipeline.save(state)
        result = self.pipeline.run(job)
        self.assertEqual(result["status"], "stopped")
        self.assertEqual(result["candidates"][0]["status"], "interrupted")
        self.assertEqual(result["candidates"][0]["stages"][0]["status"], "interrupted")
        self.assertIsNone(result["accepted"])

    def test_settings_and_review_validation(self):
        for config in ({"max_credits": 1}, {"max_candidates": 0}, {"min_silhouette": float("nan")},
                       {"target_triangles": 9000, "source_triangles": 500}):
            with self.assertRaises(ValueError):
                settings(config)
        with self.assertRaises(ValueError):
            visual_review(review(float("nan")))
        with self.assertRaises(ValueError):
            visual_review(review() | {"evidence": []})

    def test_experience_orders_successful_strategy_first(self):
        profile = self.pipeline.profile(self.start())
        history = self.pipeline.root / "experience.json"
        history.write_text(json.dumps({profile: {"quad": {"gate_sum": 18, "runs": 3}}}))
        self.assertEqual(self.pipeline.strategy_order(profile)[0], "quad")
