"""Windows rig runner contracts without downloading models."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "native_unirig", ROOT / "src/stack3d/adapters/unirig/unirig-windows.py"
)
native = importlib.util.module_from_spec(spec)
spec.loader.exec_module(native)


class TestNativeUniRig(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "install with spaces"
        self.home.mkdir()
        (self.home / "native-ready").write_text(native.PIN)
        self.source = self.root / "new model.glb"
        self.source.write_bytes(b"untouched source")
        self.dest = self.root / "output dir"
        self.calls = []

    def fixture_call(self, argv, **kwargs):
        self.calls.append(argv)
        for arg in argv:
            if arg.startswith("--output="):
                Path(arg.partition("=")[2]).write_bytes(b"synthetic native export")

    def test_skeleton_stops_then_skin_and_merge_on_resume(self):
        with patch.object(native.subprocess, "run", side_effect=self.fixture_call):
            native.rig(self.home, self.source, self.dest, None, True)
            self.assertEqual([x[3] for x in self.calls], ["extract", "infer"])
            self.assertFalse((self.dest / "03-unirig-native.glb").exists())
            native.rig(self.home, self.source, self.dest, None, False)
            self.assertEqual([x[3] for x in self.calls], ["extract", "infer", "extract", "infer", "merge"])
            self.assertTrue((self.dest / "03-unirig-native.glb").is_file())
            with self.assertRaisesRegex(ValueError, "finished rig"):
                native.rig(self.home, self.source, self.dest, None, False)
        self.assertEqual(self.source.read_bytes(), b"untouched source")

    def test_install_not_ready_cannot_run(self):
        (self.home / "native-ready").unlink()
        with patch.object(native.subprocess, "run") as process:
            with self.assertRaisesRegex(RuntimeError, "provision"):
                native.rig(self.home, self.source, self.dest, None, False)
            process.assert_not_called()

    def test_review_cannot_accept_edited_skeleton(self):
        with self.assertRaisesRegex(ValueError, "before supplying"):
            native.rig(self.home, self.source, self.dest, self.dest / "edit.fbx", True)


if __name__ == "__main__":
    unittest.main()
