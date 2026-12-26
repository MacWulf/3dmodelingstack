"""Headless execution policy, including actual nested native Windows children."""
import json
import os
import subprocess
import sys
import unittest

from stack3d.process import background_options, hidden_run


class ProcessPolicyTests(unittest.TestCase):
    def test_existing_process_options_preserved(self):
        opts = {"timeout": 12, "start_new_session": os.name != "nt"}
        result = background_options(opts)
        self.assertEqual({key:result[key] for key in opts}, opts)
        self.assertNotIn("creationflags", opts)

    @unittest.skipUnless(os.name == "nt", "Windows console visibility")
    def test_probe_and_inherited_backend_console_invisible(self):
        query = ("import ctypes,json; ctypes.windll.kernel32.GetConsoleWindow.restype=ctypes.c_void_p; "
                 "h=ctypes.windll.kernel32.GetConsoleWindow(); print(json.dumps({"
                 "'console':bool(h),'visible':bool(h and ctypes.windll.user32.IsWindowVisible(ctypes.c_void_p(h)))}),flush=True)")
        nested = query + ";import subprocess,sys;subprocess.run([sys.executable,'-c'," + repr(query) + "],check=True)"
        for leaf, code, count in ((True, query, 1), (False, nested, 2)):
            with self.subTest(leaf=leaf):
                proc = hidden_run([sys.executable, "-c", code], leaf=leaf,
                                  check=True, capture_output=True, text=True, timeout=30)
                results = [json.loads(line) for line in proc.stdout.splitlines()]
                self.assertEqual(len(results), count)
                self.assertFalse(any(row["visible"] for row in results), results)
                if leaf:
                    self.assertFalse(results[0]["console"])
                else:
                    self.assertTrue(all(row["console"] for row in results))
