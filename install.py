"""Install a local distribution or checkout. No GitHub access after installation."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
WIN = os.name == "nt"
# A caller may be running inside a temporary project venv. Keep the launcher independent.
HOST_PYTHON = getattr(sys, "_base_executable", None) or sys.executable
MCP_PYTHON = str(Path(HOST_PYTHON).with_name("pythonw.exe")) if WIN else HOST_PYTHON
if WIN and not Path(MCP_PYTHON).is_file():
    MCP_PYTHON = HOST_PYTHON
PYTHON = "Scripts/python.exe" if WIN else "bin/python"
MARKER = "stack3d-install.json"


def checksum(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    temp.replace(path)


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def call(*args):
    subprocess.run(args, cwd=Path.home() if Path.home().is_dir() else HERE, check=True)


def source():
    manifest = HERE / "distribution.json"
    if manifest.exists():
        info = load(manifest)
        wheel = HERE / info["wheel"]
        if (
            wheel.parent != HERE
            or wheel.suffix != ".whl"
            or checksum(wheel) != info["sha256"]
        ):
            raise ValueError("Distribution wheel checksum mismatch")
        return wheel, info["version"]
    return HERE, tomllib.loads((HERE / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]["version"]


def execute(home, revision, *args):
    call(
        home / "versions" / revision / PYTHON,
        "-I",
        "-m",
        "stack3d.platform.cli",
        "--workspace",
        home / "workspace",
        *args,
    )


def plugin(home, revision):
    exe = home / "versions" / revision / PYTHON
    root = home / "plugin"
    root.mkdir(exist_ok=True)
    package = Path(
        subprocess.check_output(
            [exe, "-I", "-c", "import stack3d.platform as p; print(p.__file__)"],
            text=True,
        ).strip()
    ).parent
    shutil.copytree(package / "skills", root / "skills", dirs_exist_ok=True)
    write(
        root / "plugin.json",
        {
            "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
            "name": "stack3d",
            "version": revision,
            "description": "Local 3D asset workflows with reviewed checkpoints",
        },
    )
    write(
        root / "mcp.json",
        {
            "$schema": "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json",
            "mcpServers": {
                "stack3d": {
                    "type": "stdio",
                    "command": MCP_PYTHON,
                    "args": ["-I", str(home / "launch.py"), "serve"],
                }
            },
        },
    )
    with zipfile.ZipFile(home / "stack3d-plugin.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for path in [
            root / "plugin.json",
            root / "mcp.json",
            *sorted((root / "skills").glob("*/SKILL.md")),
        ]:
            z.write(path, path.relative_to(root))


def codex(home, remove=False):
    """Use the host CLI and leave unrelated user configuration alone."""
    cli = shutil.which("codex.cmd" if WIN else "codex")
    if not cli:
        raise RuntimeError(
            "Codex CLI unavailable. Use the generated local plugin or MCP command."
        )
    cmd = [cli, "mcp"]
    probe = subprocess.run(
        [*cmd, "get", "stack3d", "--json"], capture_output=True, text=True, check=False
    )
    if probe.returncode == 0:
        config = json.loads(probe.stdout)
        if str(home / "launch.py") not in config.get("transport", {}).get("args", []):
            raise ValueError(
                "Existing unrelated stack3d MCP entry. Resolve the name conflict first."
            )
        if remove:
            call(*cmd, "remove", "stack3d")
            return
        if config["transport"].get("command") == MCP_PYTHON and config.get("enabled"):
            return
    if not remove:
        call(
            *cmd,
            "add",
            "stack3d",
            "--",
            MCP_PYTHON,
            "-I",
            home / "launch.py",
            "serve",
        )
    if not remove:
        call(*cmd, "get", "stack3d", "--json")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        nargs="?",
        default="install",
        choices=["install", "update", "rollback", "uninstall"],
    )
    parser.add_argument("--home", type=Path, default=Path.home() / ".stack3d")
    parser.add_argument(
        "--codex", action="store_true", help="Register via the local Codex CLI"
    )
    parser.add_argument(
        "--native",
        action="store_true",
        help="Test Blender and animated export before activation",
    )
    args = parser.parse_args()
    home = args.home.resolve()
    marker = home / MARKER
    if home == home.parent or home == Path.home() or home == HERE:
        raise ValueError("Choose a dedicated installation directory")
    if home.exists() and not marker.exists() and any(home.iterdir()):
        raise ValueError(
            "Installation directory must be empty or managed by this installer"
        )
    home.mkdir(exist_ok=True, parents=True)
    if not marker.exists():
        write(marker, {"format": 1, "active": None, "previous": None, "codex": False})
    state = load(marker)
    if state.get("format") != 1:
        raise ValueError("Unsupported installation format")
    if args.action in ("update", "rollback", "uninstall"):
        for job in (home / "workspace/projects").glob("*/project.json"):
            if load(job)["status"] == "running":
                raise ValueError(
                    "Finish or recover active jobs before modifying the installation"
                )
    if args.action == "uninstall":
        if state["codex"]:
            codex(home, True)
        for folder in ("versions", "plugin"):
            dest = home / folder
            if dest.exists():
                if dest.resolve() != dest or dest.is_symlink():
                    raise ValueError("Unsafe directory")
                shutil.rmtree(dest)
        for file in ("stack3d-plugin.zip", "launch.py"):
            (home / file).unlink(missing_ok=True)
        write(marker, {"format": 1, "active": None, "previous": None, "codex": False})
        print("Runtime removed. Models and project data retained:", home)
        return
    if args.action == "rollback":
        revision = state["previous"]
        if not revision:
            raise ValueError("No previous version")
    else:
        artifact, revision = source()
    import re

    if not re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+", revision):
        raise ValueError("Invalid version")
    env = home / "versions" / revision
    if args.action != "rollback" and (
        state["active"] != revision or not (env / PYTHON).exists()
    ):
        uv = shutil.which("uv")
        if uv:
            if not (env / PYTHON).exists():
                call(uv, "venv", "--python", HOST_PYTHON, env)
            call(
                uv,
                "pip",
                "install",
                "--python",
                env / PYTHON,
                "--reinstall-package",
                "3d-asset-orchestrator",
                artifact,
            )
        else:
            call(HOST_PYTHON, "-m", "venv", env)
            call(
                env / PYTHON,
                "-m",
                "pip",
                "install",
                "--disable-pip-version-check",
                artifact,
            )
    execute(home, revision, "self-test", *(["--native"] if args.native else []))
    if state["active"] != revision:
        state.update(previous=state["active"], active=revision)
    if HERE != home:
        shutil.copyfile(HERE / "launch.py", home / "launch.py")
    plugin(home, revision)
    write(marker, state)
    if args.codex or state["codex"]:
        codex(home)
        state["codex"] = True
        write(marker, state)
    execute(home, revision, "doctor")
    print("MCP command:", MCP_PYTHON, "-I", home / "launch.py", "serve")
    print("Local plugin:", home / "stack3d-plugin.zip")


if __name__ == "__main__":
    main()
