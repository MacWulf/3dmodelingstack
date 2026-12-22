from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

RUNTIME = Path(__file__).resolve().parents[1] / "src/stack3d/quality"
sys.path.insert(0, str(RUNTIME))
from export_quality import clip_names, glb_document, normal_map_check
from review_quality import review_evidence


class ExportQualityTests(unittest.TestCase):
    def test_duplicates_cannot_override_clip_identity(self):
        clip = {"name": "Walk", "channels": [{}]}
        with self.assertRaisesRegex(ValueError, "unique"):
            clip_names({"animations": [clip, clip]})

    def test_normal_map_missing_tangents_is_advisory_only(self):
        first = {"material": 0, "attributes": {"POSITION": 0}}
        second = {"material": 1, "attributes": {"POSITION": 0, "TANGENT": 1}}
        doc = {"materials": [{}, {"normalTexture": {"index": 0}}],
               "meshes": [{"primitives": [first, second]}]}
        self.assertEqual(normal_map_check(doc)["status"], "needs_visual_review")
        del second["attributes"]["TANGENT"]
        report = normal_map_check(doc)
        self.assertEqual(report["status"], "warning")
        self.assertEqual(report["affected_primitives"], 1)
        self.assertIn("primitive 1", report["warnings"][0])

    def test_normal_map_ignores_asset_without_normal_map(self):
        self.assertEqual(normal_map_check({})["status"], "not_applicable")

    def test_truncated_json_cannot_be_inspected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "broken.glb"
            path.write_bytes(struct.pack("<4sIII4s", b"glTF", 2, 20, 32, b"JSON"))
            with self.assertRaisesRegex(ValueError, "chunk"):
                glb_document(path)

    def test_missing_reference_is_not_a_pass(self):
        row = review_evidence({})
        self.assertEqual(row["plausibility"]["status"], "not_assessed")
        self.assertEqual(row["contacts"]["status"], "not_assessed")

    def test_supplied_plausibility_and_contacts_can_warn(self):
        row = review_evidence({
            "plausibility": {"source": "synthetic reference", "observations": [
                {"name": "hinge travel", "units": "degrees", "range": [0, 90], "actual": 100}]},
            "contacts": {"surface": "flat", "limits": {"slide_speed": .2, "hover": .1, "penetration": .05},
                         "windows": [{"contact": "pad", "floor_y": 0,
                                      "samples": [[0, 0, .11, 0], [1, .6, -.08, 0]]}]},
        })
        self.assertEqual(row["plausibility"]["status"], "warning")
        self.assertEqual(row["contacts"]["status"], "warning")
        self.assertEqual(set(row["contacts"]["windows"][0]["warnings"]), {"slide_speed", "hover", "penetration"})

    def test_animated_entry_point_needs_explicit_intent(self):
        completed = subprocess.run([sys.executable, str(RUNTIME / "verify-glb.py"),
                                    "not-yet-exported.glb", "--animated"], capture_output=True, text=True)
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("Specify --preserve-from", completed.stderr)


if __name__ == "__main__":
    unittest.main()
