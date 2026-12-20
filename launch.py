"""Stable launcher retained across side-by-side upgrades."""

import json
import os
import re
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
raise SystemExit(
    subprocess.call(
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
    )
)
