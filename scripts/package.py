"""Build the portable installer ZIP and integrity file without a source checkout at runtime."""

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
dist = root / "dist"
dist.mkdir(exist_ok=True)
version = tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"]
with tempfile.TemporaryDirectory() as tmp:
    subprocess.run(
        [
            sys.executable,
            "-m",
            "build",
            *(["--installer", "uv"] if shutil.which("uv") else []),
            "--wheel",
            "--outdir",
            tmp,
        ],
        cwd=root,
        check=True,
    )
    (wheel,) = Path(tmp).glob("*.whl")
    with zipfile.ZipFile(wheel) as files:
        for required in (
            "baseline/run-character.ps1",
            "baseline/runtime/refine.py",
            "baseline/runtime/anatomy_suggestions.py",
            "baseline/runtime/cloth.py",
            "baseline/runtime/check_motion.py",
            "baseline/runtime/recipes.py",
            "baseline/runtime/comfy_wtivo.py",
            "baseline/runtime/wtivo_retry.py",
            "baseline/examples/fit.template.json",
            "stack3d/platform/skills/part-assembly/SKILL.md",
            "baseline/bootstrap-unirig-windows.ps1",
            "baseline/runtime/unirig-windows.py",
            "baseline/runtime/windows-unirig-attention.py",
            "baseline/runtime/unirig-windows-lock.txt",
            "baseline/partcrafter/bootstrap-windows.ps1",
            "baseline/partcrafter/run-windows.ps1",
            "baseline/runtime/godot/project.godot",
            "baseline/tests/make_nod_fixture.py",
            "stack3d/platform/skills/3d-modeling/SKILL.md",
        ):
            if required not in files.namelist():
                raise ValueError("Missing " + required)
    bundle = dist / f"stack3d-{version}.zip"
    with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as z:
        for name in (
            "install.ps1",
            "install.sh",
            "install.py",
            "launch.py",
            "AGENTS.md",
            "docs/installation.md",
            "docs/components.md",
        ):
            z.write(root / name, name)
        z.write(wheel, wheel.name)
        z.writestr(
            "distribution.json",
            json.dumps(
                {
                    "version": version,
                    "wheel": wheel.name,
                    "sha256": hashlib.sha256(wheel.read_bytes()).hexdigest(),
                }
            ),
        )
    bundle.with_suffix(".zip.sha256").write_text(
        hashlib.sha256(bundle.read_bytes()).hexdigest() + "  " + bundle.name + "\n"
    )
    print(bundle)
