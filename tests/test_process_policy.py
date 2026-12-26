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

    @unittest.skipUnless(os.name == "nt", "Windows process-tree cancellation")
    def test_interruption_and_timeout_stop_nested_hidden_listener(self):
        import socket
        import tempfile
        import time
        from pathlib import Path
        from unittest.mock import patch

        listener = ("import socket,time,sys,pathlib; s=socket.socket(); "
                    "s.bind(('127.0.0.1',0)); s.listen(); "
                    "pathlib.Path(sys.argv[1]).write_text(str(s.getsockname()[1])); "
                    "time.sleep(60)")
        # The grandchild is deliberately in another hidden console, like the
        # TRELLIS adapter's ComfyUI server.
        parent = ("import subprocess,sys; info=subprocess.STARTUPINFO(); "
                  "info.dwFlags|=subprocess.STARTF_USESHOWWINDOW; "
                  "info.wShowWindow=subprocess.SW_HIDE; "
                  "p=subprocess.Popen([sys.executable,'-c'," + repr(listener) +
                  ",sys.argv[1]],creationflags=subprocess.CREATE_NEW_CONSOLE,startupinfo=info); p.wait()")
        communicate = subprocess.Popen.communicate
        for interruption in (KeyboardInterrupt, subprocess.TimeoutExpired):
            with self.subTest(interruption=interruption):
                with tempfile.TemporaryDirectory() as tmp:
                    port_file = Path(tmp)/"port.txt"
                    args = [sys.executable, "-c", parent, str(port_file)]
                    def interrupt_when_listening(proc, *a, **kw):
                        if proc.args != args:
                            return communicate(proc, *a, **kw)
                        # Only interrupt the first wait; the cleanup path may
                        # call communicate again to collect remaining output.
                        if not port_file.exists():
                            deadline = time.monotonic()+10
                            while not port_file.exists() and time.monotonic()<deadline:
                                time.sleep(.025)
                            self.assertTrue(port_file.exists(), "nested listener did not start")
                            with socket.create_connection(("127.0.0.1", int(port_file.read_text())), timeout=2):
                                pass
                            if interruption is KeyboardInterrupt:
                                raise KeyboardInterrupt
                            raise subprocess.TimeoutExpired(args, 1)
                        return communicate(proc, *a, **kw)
                    with patch.object(subprocess.Popen, "communicate", interrupt_when_listening):
                        with self.assertRaises(interruption):
                            hidden_run(args, capture_output=True)
                    port = int(port_file.read_text())
                    with self.assertRaises(OSError):
                        socket.create_connection(("127.0.0.1", port), timeout=.5)
