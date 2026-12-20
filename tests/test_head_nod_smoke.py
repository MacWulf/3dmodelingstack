import copy
import unittest

from stack3d.platform.cli import check_head_nod_evidence, head_nod_steps


class HeadNodSmokeTests(unittest.TestCase):
    def test_is_a_nonconstant_motion_with_closed_loop(self):
        animate, split, verify = head_nod_steps()
        frames = animate[1]["motion"]["frames"]
        self.assertEqual(frames[0]["rotations"], frames[-1]["rotations"])
        self.assertNotEqual(frames[0]["rotations"], frames[1]["rotations"])
        self.assertEqual((animate[0], split[0], verify[0]), ("animate", "split", "verify"))

    def test_rejects_bad_deformation_or_motionless_export(self):
        report = {"samples": 33, "meshes": {"fixture": {
            "unweighted": 0, "edges_above_2x": 0, "peak_motion_by_height": .03,
            "endpoint_distance": 0.,
        }}}
        check_head_nod_evidence("animate", report)
        for key, value in (("unweighted", 1), ("edges_above_2x", 1),
                           ("peak_motion_by_height", 0), ("endpoint_distance", .1)):
            bad = copy.deepcopy(report)
            bad["meshes"]["fixture"][key] = value
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                check_head_nod_evidence("animate", bad)

    def test_requires_an_animated_closed_seam(self):
        report = {"paired_seam_vertices": 24, "coverage": "sampled_action",
                  "poses_measured": 33, "max_gap_asset_units": 0.}
        check_head_nod_evidence("split", report)
        for bad in (dict(report, coverage="rest_pose_only"),
                    dict(report, max_gap_asset_units=.001)):
            with self.assertRaises(RuntimeError):
                check_head_nod_evidence("split", bad)

    def test_requires_the_specific_motion_to_survive_in_godot(self):
        clip = {"clip": "Smoke_Nod", "joints": 2, "pose_samples": 162, "failed_metrics": []}
        report = {"skinned_primitives": 2, "preservation": {"status": "passed", "clips": [clip]}}
        check_head_nod_evidence("verify", report)
        for bad in (dict(report, skinned_primitives=1), dict(report, preservation={
            "status": "passed", "clips": [dict(clip, failed_metrics=["rotation"])]
        })):
            with self.assertRaises(RuntimeError):
                check_head_nod_evidence("verify", bad)
