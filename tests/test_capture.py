"""Offline contract checks. Real inference and Blender use native/capture_smoke.py."""
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from stack3d import capture
from stack3d.capture.schema import Motion, Request, compose
from stack3d.capture.v2 import rotations


def request(*tracks, **options):
    return Request(video_file="source.mp4", origin="generated", license="test",
                   tracks=list(tracks), **options)


def clip(**channels):
    return Motion(fps=25, timestamps_ms=[0, 40, 80, 120], channels=channels)


JAW = {"kind": "rotation", "name": "Mandible", "axis": "x"}
PRIMARY = {"source": "face.jawOpen", "target": JAW, "priority": 2, "gain": 2}
SECONDARY = {"source": "v2.Jaw.x", "target": JAW}
SAMPLES = [(0., 1.), None, (1., 1.), (.5, .2)]
BVH = """HIERARCHY
ROOT Jaw
{
 OFFSET 0 0 0
 CHANNELS 6 Xposition Yposition Zposition Zrotation Yrotation Xrotation
}
MOTION
Frames: 4
Frame Time: 0.033333
""" + "0 0 0 0 0 90\n" * 4


class Capture(unittest.TestCase):
    def test_components_and_channels(self):
        req = request({"source": "head.y"}, {"source": "face.jawOpen"},
                      {"source": "hand.Right.6.bend"}, {"source": "pose.15.x"})
        self.assertEqual(set(req.components), {"hand", "face", "pose"})
        self.assertFalse(req.download_missing)
        for key in ["hand.Left.20.bend", "pose.33.x", "head.w", "v2.noaxis", "other"]:
            with self.assertRaises(ValueError):
                request({"source": key})
        with self.assertRaises(ValueError):
            request({"source": "head.z"}, download_missing="yes")

    def test_layers_and_clock(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "take.bvh"
            path.write_text(BVH)
            v2 = rotations(path, ["v2.Jaw.x"], 4)
            self.assertAlmostEqual(v2["v2.Jaw.x"][0][0], math.pi/2)
            with self.assertRaisesRegex(ValueError, "one row"):
                rotations(path, ["v2.Jaw.x"], 5)
            path.write_text(BVH.replace("90", "nan"))
            with self.assertRaises(ValueError):
                rotations(path, ["v2.Jaw.x"], 4)
        req = request(SECONDARY, PRIMARY, target_file="rig.glb", v2_bvh="take.bvh")
        motion = clip(**v2, **{"face.jawOpen": SAMPLES})
        layers, stats = compose(motion, req)
        self.assertEqual(layers[0]["values"], [0., 1., 2., math.pi/2])
        self.assertEqual(layers[0]["used"], {"face.jawOpen": 3, "v2.Jaw.x": 1})
        self.assertEqual(stats["face.jawOpen"], {"accepted": 2, "interpolated": 1, "missing": 1})

    def test_missing_and_limits(self):
        track = dict(PRIMARY, target={"kind": "morph", "mesh": "Hull", "name": "Open"})
        motion = clip(**{"face.jawOpen": SAMPLES})
        for policy, expected in [("hold", [0, 1, 1, 1]), ("neutral", [0, 1, 1, 0])]:
            req = request(track, target_file="rig.glb", missing=policy)
            self.assertEqual(compose(motion, req)[0][0]["values"], expected)
            with self.assertRaises(ValueError):
                compose(clip(**{"face.jawOpen": [None]*4}), req)
        with self.assertRaisesRegex(ValueError, "frame 1"):
            compose(motion, request(track, target_file="rig.glb", max_gap=0))

    def test_angle_wrap(self):
        req = request(dict(PRIMARY, source="head.z", gain=1), target_file="rig.glb")
        motion = clip(**{"head.z": [(3., 1.), None, (-3., 1.), (-2.9, 1.)]})
        self.assertAlmostEqual(compose(motion, req)[0][0]["values"][1], math.pi)

    def test_invalid_motion(self):
        for samples in [[None], [(math.inf, 1.)]*4, [(1., 1.5)]*4]:
            with self.assertRaises(ValueError):
                clip(**{"head.x": samples})
        with self.assertRaises(ValueError):
            Motion(fps=24, timestamps_ms=[0, 0], channels={"head.z": [None, None]})

    def test_reject_ambiguous_destinations(self):
        with self.assertRaisesRegex(ValueError, "priorities"):
            request(PRIMARY, PRIMARY, target_file="rig.glb")
        with self.assertRaisesRegex(ValueError, "chain"):
            request(dict(PRIMARY, target=dict(JAW, kind="ik")), target_file="rig.glb")
        with self.assertRaises(ValueError):
            request(SECONDARY, target_file="rig.glb", v2_bvh="test.bvh", v2_profile="test")
        with self.assertRaises(ValueError):
            request(PRIMARY, target_file="rig.glb", command=["untrusted"])

    def test_offline_default_and_checksum(self):
        with tempfile.TemporaryDirectory() as temp, patch("stack3d.capture.models.httpx.stream") as get:
            root = Path(temp)
            with self.assertRaisesRegex(ValueError, "download_missing"):
                capture.provision(root, "face", False)
            get.assert_not_called()
            response = get.return_value.__enter__.return_value
            response.iter_bytes.return_value = [b"invalid"]
            with self.assertRaisesRegex(ValueError, "checksum"):
                capture.provision(root, "face", True)
            self.assertFalse(capture.model_path(root, "face").exists())
            get.assert_called_once_with("GET", capture.metadata("face")["url"], timeout=90)

    def test_outside_imports(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            (root / "imports").mkdir()
            (root / "escape.mp4").touch()
            req = request({"source": "head.x"})
            req.video_file = "../escape.mp4"
            with self.assertRaisesRegex(ValueError, "imports"):
                capture.capture(root, req)
