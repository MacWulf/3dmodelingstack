import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from stack3d.decomposition import infer_observations, local_input, plan_breakdown, run_decomposition


def observation(label, signals, confidence="observed", attachment="Join at the matching surface"):
    return {"id": "sample", "label": label, "signals": signals, "evidence": "Shown in a local fixture.",
            "confidence": confidence, "attachment": attachment}


def brief(*observations):
    return {"description": "Sample local asset", "usage": "Real-time preview", "observations": list(observations)}


class DecompositionPolicyTests(unittest.TestCase):
    def test_generic_same_rule_under_three_labels(self):
        for label in ("replaceable glasses", "detachable robot shell", "replaceable wall panel"):
            with self.subTest(label=label):
                result = plan_breakdown(brief(observation(label, ["removable"])))
                self.assertEqual(result["parts"][0]["decision"], "separate")
                self.assertEqual(brief(observation(label, ["removable"])), result["brief"])

    def test_distinct_physics_and_function(self):
        for signal in ("distinct_physics", "independent_motion", "detail_lost"):
            with self.subTest(signal=signal):
                part = plan_breakdown(brief(observation("anything", [signal, "appearance_only"])))["parts"][0]
                self.assertEqual(part["decision"], "separate")

    def test_appearance_and_continuous_surface_stay_together(self):
        plan = plan_breakdown(brief(observation("contrasting material", ["appearance_only", "continuous_deformation"])))
        self.assertEqual(plan["parts"][0]["decision"], "keep")

    def test_uncertainty_or_conflict_requires_trial(self):
        for sample in (observation("uncertain", ["removable"], "uncertain"),
                       observation("conflict", ["removable", "continuous_deformation"])):
            self.assertEqual(plan_breakdown(brief(sample))["parts"][0]["decision"], "trial")

    def test_refuses_split_without_attaching_plan(self):
        with self.assertRaises(ValueError):
            plan_breakdown(brief(observation("missing", ["removable"], attachment=" ")))

    def test_refuses_unknown_rule_and_duplicate_or_unsafe_id(self):
        with self.assertRaises(ValueError):
            plan_breakdown(brief(observation("unknown", ["anything"])))
        one = observation("one", ["removable"])
        with self.assertRaises(ValueError):
            plan_breakdown(brief(one, one))
        with self.assertRaises(ValueError):
            plan_breakdown(brief(one | {"id": "../danger"}))

    def test_empty_observations_are_valid_control(self):
        self.assertEqual(plan_breakdown(brief())["parts"], [])

    def test_vision_reuses_policy(self):
        with patch("stack3d.local_character_ai.vision", return_value={"observations": [
            observation("possible fitting", ["removable"], "uncertain")]}):
            p = infer_observations("Device", "Visualization", [Path("sample.png")], "fixture")
        self.assertEqual(p["parts"][0]["decision"], "trial")

    def test_reject_paths_outside_imports(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)
            (path / "imports").mkdir()
            (path / "other.glb").write_bytes(b"fixture")
            for value in ("../other.glb", str(path / "other.glb")):
                with self.assertRaises(ValueError):
                    local_input(path, value, {".glb"})

    def test_no_hidden_autoselection(self):
        simple = {"asset": {"version": "2.0"}, "meshes": [{}]}
        from struct import pack
        data = json.dumps(simple).encode().ljust((len(json.dumps(simple)) + 3) // 4 * 4)
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "imports"
            path.mkdir()
            (path / "control.glb").write_bytes(pack("<4sIIII", b"glTF", 2, len(data) + 20, len(data), 0x4E4F534A) + data)
            plan = brief(observation("ambiguous component", ["removable"], "uncertain"))
            result = run_decomposition(work, plan, "control.glb", {})
            self.assertEqual(result["status"], "control_only")
            self.assertIsNone(result["candidate"])
            self.assertEqual(result["selected"], str(path / "control.glb"))
            with self.assertRaises(ValueError):
                run_decomposition(work, plan, "control.glb", {"sample": {}}, trials=["forged"])
