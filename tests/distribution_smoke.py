"""Install the built ZIP without checkout imports and verify the actual stdio plugin."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile
import tomllib

ROOT = Path(__file__).resolve().parents[1]


def main():
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    archive = ROOT / "dist" / f"stack3d-{version}.zip"
    expected = archive.with_suffix(".zip.sha256").read_text().split()[0]
    if hashlib.sha256(archive.read_bytes()).hexdigest() != expected:
        raise ValueError("Installer checksum mismatch")
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        home = work / "stack installation"
        bundle = work / "bundle"
        with zipfile.ZipFile(archive) as z:
            z.extractall(bundle)
        def run(script, *args):
            subprocess.run([sys.executable, "-I", script, *args], cwd=work, check=True, timeout=360)
        installer = bundle / "install.py"
        run(installer, "--home", home)
        run(ROOT / "tests/installed_smoke.py", home)
        if os.name == "nt":
            # Use a hidden test console with real unredirected console handles,
            # without a new visible window on interactive developer machines.
            startup = subprocess.STARTUPINFO()
            startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startup.wShowWindow = subprocess.SW_HIDE
            subprocess.run(
                [sys.executable, "-I", ROOT / "tests/windows_console_smoke.py", home / "launch.py"],
                cwd=work, check=True, timeout=60, startupinfo=startup,
                creationflags=subprocess.CREATE_NEW_CONSOLE,
            )
        sentinel = home / "workspace/imports/keep.txt"
        sentinel.write_text("keep")
        run(installer, "update", "--home", home)
        run(home / "launch.py", "self-test")
        run(installer, "uninstall", "--home", home)
        if sentinel.read_text() != "keep" or (home / "launch.py").exists():
            raise RuntimeError("Uninstall failed to preserve workspace or remove launcher")
        print("PASS: verified ZIP, isolated install, plugin, update and uninstall")


if __name__ == "__main__":
    main()
