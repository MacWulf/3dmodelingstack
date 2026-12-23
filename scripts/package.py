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
    # setuptools reuses build/lib in a checkout, retaining files deleted on a
    # later revision. Assemble from an isolated source tree instead.
    source = Path(tmp) / "source"
    source.mkdir()
    for name in ("pyproject.toml", "LICENSE", "README.md"):
        shutil.copyfile(root / name, source / name)
    shutil.copytree(root / "src", source / "src", ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"))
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
        cwd=source,
        check=True,
    )
    (wheel,) = Path(tmp).glob("*.whl")
    with zipfile.ZipFile(wheel) as files:
        members = set(files.namelist())
        # Check the distribution against the actual source tree, including
        # files read by other interpreters (PowerShell, Blender and Godot).
        package = root / "src/stack3d"
        required = {
            p.relative_to(root / "src").as_posix()
            for p in package.rglob("*")
            if p.is_file()
            and "__pycache__" not in p.parts
            and p.suffix
            in {".mjs", ".html", ".py", ".md", ".gd", ".godot", ".json", ".sh", ".ps1", ".txt"}
        }
        missing = required - members
        unexpected = {
            name
            for name in members
            if ".dist-info/" not in name and name not in required
        }
        if missing or unexpected:
            raise ValueError(
                f"Wheel mismatch: missing={sorted(missing)}, unexpected={sorted(unexpected)}"
            )
        for name in members:
            if "tests" in Path(name).parts or Path(name).name.startswith("test_"):
                raise ValueError(f"Development file in wheel: {name}")
    bundle = dist / f"stack3d-{version}.zip"
    with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as z:
        for name in (
            "install.ps1",
            "install.sh",
            "install.py",
            "launch.py",
            "AGENTS.md",
            "LICENSE",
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
