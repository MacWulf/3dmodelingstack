import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from stack3d.adapters.pixelartistry.wtivo_retry import FALLBACK_POINTS, STANDARD_POINTS, TIMEOUT_SECONDS, run_native, stop_tree


CHILD = """
import argparse, pathlib, sys, time
p = argparse.ArgumentParser()
for flag in ('input-vertices-npy','output-vertices-npy','output-faces-npy','proxy_points','input-res','scenario'):
    p.add_argument('--'+flag, required=True)
a = p.parse_args()
assert pathlib.Path(a.input_vertices_npy).read_bytes() == b'approved mesh'
assert a.input_res == '1536'
if a.scenario == 'always_timeout' or (a.scenario == 'timeout' and a.proxy_points == '6000000'):
    pathlib.Path(a.output_vertices_npy).write_bytes(b'partial')
    time.sleep(20)
if a.scenario == 'native_error':
    sys.exit(7)
if a.scenario != 'missing_output':
    pathlib.Path(a.output_vertices_npy).write_text(a.proxy_points)
    pathlib.Path(a.output_faces_npy).write_text(a.proxy_points)
print('[FINAL] watertight=True | bad_edge_groups=0')
"""


class WTiVoRetryTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows taskkill fallback")
    def test_native_child_is_reaped_even_if_taskkill_fails_or_does_nothing(self):
        for failure in (PermissionError("denied"), subprocess.CalledProcessError(1, "taskkill"),
                        subprocess.TimeoutExpired("taskkill", 15), None):
            with self.subTest(failure=failure):
                child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
                try:
                    with patch("subprocess.run", side_effect=failure) as taskkill:
                        stop_tree(child)
                    self.assertTrue(taskkill.call_args.kwargs["check"])
                    self.assertIsNotNone(child.returncode)
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.wait(timeout=5)

    def execute(self, scenario, points=STANDARD_POINTS):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root/"child.py").write_text(CHILD, encoding="utf-8")
            (root/"input.npy").write_bytes(b"approved mesh")
            args = [
                sys.executable, str(root/"child.py"), "--input-vertices-npy", str(root/"input.npy"),
                "--output-vertices-npy", str(root/"out-v.npy"),
                "--output-faces-npy", str(root/"out-f.npy"),
                "--proxy_points", str(points), "--input-res", "1536", "--scenario", scenario,
            ]
            with contextlib.redirect_stdout(io.StringIO()):
                code = run_native(args, root/"evidence", timeout=1)
            rows = [json.loads(s) for s in (root/"evidence/attempts.jsonl").read_text().splitlines()]
            outputs = sorted(p.read_text() for p in root.glob("out-*.npy"))
            return code, rows, outputs

    def test_retry_original_then_smaller(self):
        code, rows, outputs = self.execute("timeout")
        self.assertEqual(TIMEOUT_SECONDS, 180)
        self.assertEqual(code, 0)
        self.assertEqual([(x["proxy_points"], x["status"]) for x in rows],
                         [(STANDARD_POINTS,"timeout"),(STANDARD_POINTS,"timeout"),(FALLBACK_POINTS,"success")])
        self.assertEqual(outputs, [str(FALLBACK_POINTS)] * 2)

    def test_success_and_other_sizes_never_change_budget(self):
        for points in (STANDARD_POINTS, 12_000_000, FALLBACK_POINTS):
            code, rows, outputs = self.execute("success", points)
            self.assertEqual((code,len(rows),outputs),(0,1,[str(points)] * 2))

    def test_non_timeout_does_not_reduce_quality_or_publish_partial_output(self):
        for reason in ("native_error", "missing_output"):
            code, rows, outputs = self.execute(reason)
            self.assertEqual((code,len(rows),rows[0]["status"],outputs),(1,1,reason,[]))

    def test_terminal_timeout_is_reported_without_publishing_partial_output(self):
        code, rows, outputs = self.execute("always_timeout", FALLBACK_POINTS)
        self.assertEqual((code,len(rows),rows[0]["status"],outputs),(124,1,"timeout",[]))


if __name__ == "__main__":
    unittest.main()
