from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from stack3d.character_pipeline import CharacterPipeline
from stack3d.quality_route import quality_route


class QualityWorkflowTests(unittest.TestCase):
    def test_geometry_first_and_projection_does_not_regenerate(self):
        self.assertEqual(quality_route(geometry="defect", color="source_defect")["next_stage"], "repair_geometry")
        route = quality_route(geometry="good", color="projection_defect", matched_uv=True)
        self.assertEqual(route["next_stage"], "rebake_existing_uv")
        self.assertIsNone(route["ultratex_flags"])

    def test_require_clean_matching_inputs_for_ultratex(self):
        cases = ((False, True, "prepare_clean_front_reference"),
                 (True, False, "prepare_matching_uv_target"),
                 (True, True, "ultratex_base_color_comparison"))
        for ref, uv, stage in cases:
            with self.subTest(stage=stage):
                r = quality_route(geometry="good", color="source_defect", clean_reference=ref, matched_uv=uv)
                self.assertEqual(r["next_stage"], stage)
                self.assertFalse(r["can_promote_automatically"])

    def test_proven_flags_match_existing_runner(self):
        r = quality_route(geometry="good", color="source_defect", clean_reference=True, matched_uv=True)
        vals = dict(zip(r["ultratex_flags"][::2], r["ultratex_flags"][1::2]))
        self.assertEqual(vals, {"--resolution": "1024", "--steps": "4", "--seed": "0",
            "--bake": "sharp_anchor_v2", "--camera-fit": "native_mesh_fit", "--uv-mode": "keep_existing"})
        runner = Path(__file__).resolve().parents[1] / "scripts" / "run_ultratex.py"
        proc = subprocess.run([sys.executable, str(runner), "--help"], check=True, capture_output=True, text=True)
        for option in vals:
            self.assertIn(option, proc.stdout)

    def test_static_split_does_not_claim_rig_or_texture_compatibility(self):
        r = quality_route(usage="animated_humanoid", geometry="good", color="clean", assembled=True)
        self.assertEqual(r["next_stage"], "verify_component_motion_in_target_engine")
        self.assertIs(r["whole_character_rig_compatible"], False)
        self.assertTrue(r["motion_unverified"])
        self.assertEqual(quality_route(geometry="good", color="source_defect", assembled=True)
                         ["next_stage"], "plan_component_texture_pass")

    def test_motion_checks_and_whole_character_state(self):
        r = quality_route(usage="animated_humanoid", geometry="good", color="clean")
        self.assertEqual(r["next_stage"], "verify_idle_walk_run_in_godot")
        self.assertEqual(r["recipe"]["motion"]["tests"], ["Idle", "Walk", "Run"])
        self.assertEqual(r["recipe"]["decomposition"]["default"], "off")
        with tempfile.TemporaryDirectory() as work:
            self.assertEqual(CharacterPipeline(work).start("Humanoid")["quality_workflow"]["version"], 1)
