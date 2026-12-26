"""GPU capacity polling must never allocate a visible Windows console."""
import subprocess
import unittest
from unittest.mock import patch

from stack3d.platform import catalog


class GPUProbeTests(unittest.TestCase):
    def test_capacity_query_disables_console_window(self):
        with patch.object(catalog.subprocess, "check_output", return_value="GPU, 12288, 10240") as run:
            self.assertEqual(catalog.gpu(), [{"name": "GPU", "total_mib": 12288, "free_mib": 10240}])
        self.assertEqual(run.call_args.kwargs.get("creationflags", 0), getattr(subprocess, "CREATE_NO_WINDOW", 0))
