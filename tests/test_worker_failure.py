import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from stack3d.platform import dispatch
from stack3d.platform.cli import worker_failure


class WorkerFailureTests(unittest.TestCase):
    @unittest.skipUnless(dispatch.os.name == "nt", "Windows Task Scheduler")
    def test_nested_access_denied_is_readable(self):
        error = Exception("COM exception")
        error.excepinfo = (0, None, None, None, 0, -2147024891)
        with patch.object(dispatch, "_com", side_effect=error), patch.object(Path, "is_file", return_value=True):
            with self.assertRaisesRegex(OSError, "Task Scheduler: Access denied .*0x80070005"):
                dispatch.launch(Path.cwd(), "fixture", 1, None, "a" * 32)

    def test_dispatch_error_survives_missing_or_empty_log(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "worker.log"
            error = "Could not start the Windows worker via Task Scheduler: access denied"
            state = {"status": "failed", "last_attempt": {"log": str(log), "error": error}}
            for exists in (False, True):
                if exists:
                    log.touch()
                message = worker_failure(state, "animate")
                self.assertIn(error, message)
                self.assertIn("animate", message)

    def test_log_tail_preserves_context_and_bounds_output(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "worker.log"
            log.write_bytes(b"discarded" + b"x" * 7000 + b"\xffdiagnostic")
            state = {"status": "stopped", "last_attempt": {"log": str(log), "error": "backend failed"}}
            message = worker_failure(state, "verify")
            self.assertIn("backend failed", message)
            self.assertIn("diagnostic", message)
            self.assertNotIn("discarded", message)

    def test_no_attempt_still_reports_stage_and_status(self):
        message = worker_failure({"status": "stopped", "last_attempt": None}, "split")
        self.assertIn("split", message)
        self.assertIn("stopped", message)
