"""Stable launcher retained across side-by-side upgrades."""

import json
import os
import re
import runpy
import subprocess
import sys
from pathlib import Path

home = Path(__file__).resolve().parent
revision = json.loads((home / "stack3d-install.json").read_text(encoding="utf-8"))[
    "active"
]
if not revision or not re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+", revision):
    raise SystemExit("Install Stack3D before launching it.")
exe = (
    home
    / "versions"
    / revision
    / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
)
run = subprocess.run
if os.name == "nt":
    # An explicit terminal invocation already has a console. Its console
    # handles cannot be forwarded into a different hidden console.
    import ctypes
    attached_console = bool(ctypes.windll.kernel32.GetConsoleCP())
    policy = exe.parent.parent / "Lib/site-packages/stack3d/process.py"
    if not attached_console and policy.is_file():
        run = runpy.run_path(str(policy))["hidden_run"]
raise SystemExit(
    run(
        [
            exe,
            "-I",
            "-m",
            "stack3d.platform.cli",
            "--workspace",
            home / "workspace",
            *sys.argv[1:],
        ],
        cwd=home,
        stdin=sys.stdin, stdout=sys.stdout, stderr=sys.stderr,
    ).returncode
)
