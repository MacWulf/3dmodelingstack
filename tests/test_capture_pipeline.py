"""Contract checks for the capture orchestration boundaries (no inference)."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from stack3d import capture
from stack3d.capture import models, pipeline
from stack3d.storage import atomic, digest, read


def request(*sources, **kwargs):
    return capture.Request(
        video_file="source.mp4", origin="fixture", license="test",
        tracks=[{"source": source} for source in sources], **kwargs,
    )


class CapturePipeline(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.imports = self.root / "imports"
        self.imports.mkdir()
        self.video = self.imports / "source.mp4"
        self.video.write_bytes(b"video")
        self.target = self.imports / "target.glb"
        self.target.write_bytes(b"target")
        self.bvh = self.imports / "take.bvh"
        self.bvh.write_text(
            "HIERARCHY\nROOT Jaw\n{\n OFFSET 0 0 0\n"
            " CHANNELS 6 Xposition Yposition Zposition Zrotation Yrotation Xrotation\n}\n"
            "MOTION\nFrames: 3\nFrame Time: 0.033333\n" + "0 0 0 0 0 90\n" * 3
        )
        self.cfg = {"motion_python": "isolated-video-python", "blender": "blender"}
        self.config = patch.object(pipeline.catalog, "tools", return_value=self.cfg).start()
        self.addCleanup(patch.stopall)

    def decode(self, cmd, log, timeout):
        self.assertEqual(cmd[:2], ["isolated-video-python", "-I"])
        self.assertEqual(Path(cmd[2]).name, "video.py")
        self.assertEqual(log.name, "video.log")
        self.assertEqual(timeout, 1800)
        params = read(cmd[3])
        self.assertEqual(params["video"], str(self.video))
        atomic(cmd[4], {
            "fps": 25, "timestamps_ms": [0, 40, 80],
            "channels": {key: [[0.1, 1], [0.2, 1], [0.3, 1]] for key in params["names"]},
            "versions": {"fixture": "1"},
        })

    def test_selected_model_matrix_and_raw_output(self):
        cases = [
            (["face.jawOpen", "head.x"], ["face"]),
            (["hand.Right.6.bend"], ["hand"]),
            (["pose.15.x"], ["pose"]),
            (["face.jawOpen", "hand.Right.6.bend", "pose.15.x"], ["face", "hand", "pose"]),
        ]
        for sources, selected in cases:
            with self.subTest(sources=sources), patch.object(
                pipeline, "provision", side_effect=lambda root, key, download: f"{key}.task"
            ) as provision, patch.object(pipeline, "execute", side_effect=self.decode) as execute:
                result = capture.capture(self.root, request(*sources))
                self.assertEqual([call.args[1] for call in provision.call_args_list], selected)
                self.assertTrue(all(call.args[2] is False for call in provision.call_args_list))
                self.assertEqual(result["components"], selected)
                self.assertEqual(result["frames"], 3)
                self.assertNotIn("asset", result)
                self.assertEqual(execute.call_count, 1)
                folder = Path(result["directory"])
                self.assertEqual(read(folder / "decode.json")["limit"], capture.MAX_FRAMES)
                self.assertEqual(read(folder / "provenance.json")["video_sha256"], digest(self.video))
                self.assertEqual(read(folder / "provenance.json")["versions"], {"fixture": "1"})
                self.assertEqual(read(folder / "report.json"), result)

    def test_bvh_only_does_not_provision_mediapipe(self):
        with patch.object(pipeline, "provision") as provision, patch.object(
            pipeline, "execute", side_effect=self.decode
        ), patch.object(pipeline.v2, "infer") as infer:
            result = capture.capture(self.root, request("v2.Jaw.x", v2_bvh="take.bvh"))
            provision.assert_not_called()
            infer.assert_not_called()
            folder = Path(result["directory"])
            self.assertEqual(read(folder / "decode.json")["limit"], 301)
            self.assertEqual(read(folder / "decode.json")["models"], {})
            self.assertEqual(read(folder / "provenance.json")["v2"], {
                "mode": "user-supplied prediction, alignment unverified",
                "bvh_sha256": digest(self.bvh),
            })
            self.assertAlmostEqual(read(folder / "motion.json")["channels"]["v2.Jaw.x"][0][0], 1.57079632679)

    def test_live_v2_and_face_share_source_clock(self):
        self.cfg["motion_v2"] = {"test": {"reference": "fixture"}}
        with patch.object(pipeline, "provision", return_value="face.task") as provision, patch.object(
            pipeline, "execute", side_effect=self.decode
        ), patch.object(pipeline.v2, "infer", return_value=(self.bvh, {"device": "mock"})) as infer:
            result = capture.capture(self.root, request("v2.Jaw.x", "face.jawOpen", v2_profile="test"))
            provision.assert_called_once_with(self.root, "face", False)
            infer.assert_called_once_with(self.cfg["motion_v2"]["test"], self.video, Path(result["directory"]))
            motion = read(Path(result["directory"]) / "motion.json")
            self.assertEqual(set(motion["channels"]), {"face.jawOpen", "v2.Jaw.x"})
            self.assertEqual(motion["timestamps_ms"], [0, 40, 80])
            self.assertEqual(read(Path(result["provenance"]))["v2"]["bvh_sha256"], digest(self.bvh))

    def test_unknown_profile_rejected_before_provision(self):
        with patch.object(pipeline, "provision") as provision, patch.object(pipeline, "execute") as execute:
            with self.assertRaisesRegex(ValueError, "Unknown motion_v2 profile"):
                capture.capture(self.root, request("v2.Jaw.x", v2_profile="unavailable"))
            provision.assert_not_called()
            execute.assert_not_called()
            self.assertFalse(list(self.imports.glob("capture-*")))

    def test_local_v2_only_requires_cv2_not_mediapipe(self):
        self.cfg.pop("motion_python")
        def lookup(name):
            self.assertEqual(name, "cv2")
            return object()
        with patch.object(pipeline.importlib.util, "find_spec", side_effect=lookup), patch.object(pipeline, "provision") as provision:
            self.assertEqual(pipeline._select_models(self.root, self.cfg, {"v2": ["v2.Jaw.x"]}, False), {})
            provision.assert_not_called()

    def test_video_changed_before_composition_rejected(self):
        def modify(*args):
            self.decode(*args)
            self.video.write_bytes(b"changed")
        with patch.object(pipeline, "provision", return_value="face.task"), patch.object(
            pipeline, "execute", side_effect=modify
        ):
            with self.assertRaisesRegex(ValueError, "Video changed during capture"):
                capture.capture(self.root, request("head.x"))
        folder, = self.imports.glob("capture-*")
        self.assertFalse((folder / "report.json").exists())
        self.assertFalse((folder / "provenance.json").exists())

    def test_target_changed_before_export_rejected(self):
        req = capture.Request(
            video_file="source.mp4", origin="fixture", license="test", target_file="target.glb",
            tracks=[{"source": "head.x", "target": {"kind": "rotation", "name": "head", "axis": "x"}}],
        )
        def modify(*args):
            self.decode(*args)
            self.target.write_bytes(b"changed")
        with patch.object(pipeline.flow, "validate_glb", return_value={}), patch.object(
            pipeline, "provision", return_value="face.task"
        ), patch.object(pipeline, "execute", side_effect=modify) as execute:
            with self.assertRaisesRegex(ValueError, "Target changed during capture"):
                capture.capture(self.root, req)
            execute.assert_called_once()
        folder, = self.imports.glob("capture-*")
        self.assertTrue((folder / "layers.json").exists())
        self.assertFalse((folder / "report.json").exists())
        self.assertFalse((folder / "capture.glb").exists())

    def test_public_functions_are_reexported(self):
        self.assertIs(capture.capture, pipeline.capture)
        for name in ("MODELS", "metadata", "model_path", "provision", "capabilities"):
            self.assertIs(getattr(capture, name), getattr(models, name))
        self.assertIs(capture.execute, pipeline.execute)
