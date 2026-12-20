"""Privileged local operations stay outside the MCP surface."""

import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from filelock import FileLock

from ..orchestrator import atomic
from .catalog import (
    BASE,
    VERSION,
    catalog,
    defaults,
    doctor,
    gpu,
    missing,
    read,
    tools,
    trellis_folder,
    trellis_manifest,
    validate,
    windows_env,
)


def init(root):
    root.mkdir(exist_ok=True, parents=True)
    for name in ("imports", "projects", "components"):
        (root / name).mkdir(exist_ok=True)
    if not (root / "settings.json").exists():
        atomic(root / "settings.json", tools(root))


def manage(root, action, value):
    with FileLock(str(root / "selection.lock"), timeout=5):
        if action == "install-component":
            spec = value if isinstance(value, dict) else read(Path(value))
            validate(spec)
            dest = root / "components" / (spec["id"] + ".json")
            if spec["id"] in catalog(root) and (
                not dest.exists() or read(dest) != spec
            ):
                raise ValueError("ID exists. Use a distinct ID for an upgrade trial.")
            issues = missing(spec, tools(root), gpu())
            if issues:
                raise ValueError("Missing: " + str(issues))
            atomic(dest, spec)
            return {
                "registered": spec["id"],
                "next": "Test via a project override before changing defaults.",
            }
        if value not in catalog(root):
            raise ValueError("Unknown ID")
        validate(catalog(root)[value])
        dest = root / "components" / (value + ".json")
        if not dest.is_file():
            raise ValueError("Only manually registered manifests may be removed")
        d = defaults(root)
        if any(value in group.values() for group in [d["active"], *d["history"]]):
            raise ValueError("Referenced by default selection or rollback history")
        for p in (root / "projects").glob("*/project.json"):
            s = read(p)
            if s["status"] not in ("complete", "stopped") and any(
                a["component"] == value for a in s["plan"]
            ):
                raise ValueError("Still pinned by project " + s["id"])
        dest.unlink()
        return {"removed_manifest": value, "retained": "model weights and runtime"}


def provision(root, name, python, install):
    cfg = read(root / "settings.json")
    if name == "unirig":
        if os.name != "nt":
            raise ValueError("This UniRig provisioner requires native Windows x64")
        home = install or cfg.get("unirig")
        # A previous WSL setting is not a Windows installation path.
        if install is None and (not home or not Path(home).is_absolute()):
            home = root.parent / "models" / "unirig-windows"
        if not Path(home).is_absolute():
            raise ValueError("Specify a dedicated, absolute Windows UniRig directory")
        directory = Path(home).resolve()
        subprocess.run(
            [
                "powershell.exe", "-NoProfile", "-NonInteractive",
                "-ExecutionPolicy", "RemoteSigned", "-File",
                BASE / "bootstrap-unirig-windows.ps1", "-Root", directory,
            ],
            check=True,
            env=windows_env(),
        )
        cfg["unirig"] = str(directory)
        cfg.pop("distro", None)
    else:
        directory = Path(install or cfg["install"]).resolve()
        cmd = [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "RemoteSigned",
            "-File",
        ]
        subprocess.run(
            [
                *cmd,
                BASE / "bootstrap-windows.ps1",
                "-Root",
                directory,
                "-Python",
                python,
            ],
            check=True,
            env=windows_env(),
        )
        subprocess.run(
            [
                *cmd,
                BASE / "run-windows.ps1",
                "-Stage",
                "preflight",
                "-Install",
                directory,
                "-RunDirectory",
                root / "preflight",
                "-Blender",
                cfg["blender"],
            ],
            check=True,
            env=windows_env(),
        )
        cfg["install"] = str(directory)
    atomic(root / "settings.json", cfg)
    return doctor(root)


async def self_test(native=False, config=None):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        init(root)
        if config:
            atomic(root / "settings.json", config)
        params = StdioServerParameters(
            command=sys.executable,
            args=["-I", "-m", "stack3d.server"],
            env={**os.environ, "ASSET_WORKSPACE": str(root)},
            cwd=str(root),
        )
        async with stdio_client(params) as channels, ClientSession(*channels) as client:
            await client.initialize()

            async def call(name, **kw):
                result = await client.call_tool(name, kw)
                if result.isError:
                    raise RuntimeError(str(result.content))
                if result.structuredContent is not None:
                    return result.structuredContent
                try:
                    return json.loads(result.content[0].text)
                except ValueError:
                    return result.content[0].text

            cap = await call("get_capabilities")
            if (
                not cap["skills"]
                or not (BASE / "runtime/godot/compare_pose.gd").is_file()
            ):
                raise RuntimeError("Missing packaged skills or runtime")
            await call("get_guidance", topic="3d-modeling")
            await call("plan_workflow")
            summary = {
                "version": VERSION,
                "mcp": "ok",
                "skills": cap["skills"],
                "native": "not run",
                "inference": "not run",
            }
            if native:
                asset = root / "imports" / "fixture.glb"
                await asyncio.to_thread(
                    subprocess.run,
                    [
                        tools(root)["blender"],
                        "-b",
                        "--factory-startup",
                        "--disable-autoexec",
                        "--python-exit-code",
                        "1",
                        "--python",
                        BASE / "tests/make_coherent_fixture.py",
                        "--",
                        asset,
                    ],
                    check=True,
                    stdout=subprocess.DEVNULL,
                    timeout=180,
                )
                job = (
                    await call(
                        "create_project",
                        brief="Synthetic integration fixture",
                        source_file=asset.name,
                        source="rigged",
                        target="animated",
                    )
                )["id"]
                await call("approve_project", job=job)
                for data in ({"bone_map": {"map": {"Joint": "pelvis"}}}, {}):
                    state = await call("run_next_step", job=job, inputs=data)
                    async with asyncio.timeout(420):
                        while state["status"] == "running":
                            await asyncio.sleep(0.5)
                            state = await call("get_status", job=job)
                    if state["status"] != "review":
                        raise RuntimeError(
                            Path(state["last_attempt"]["log"]).read_text(
                                errors="replace"
                            )[-6000:]
                        )
                    await call(
                        "get_evidence", job=job, key="asset" if data else "verify"
                    )
                    await call(
                        "review_step",
                        job=job,
                        attempt=state["attempts"],
                        decision="approve",
                        findings="Synthetic protocol fixture only, no visual rating",
                    )
                await call("export_project", job=job)
                summary["native"] = (
                    "Blender fixture, retarget, animated GLB and export verification passed"
                )
            return summary


def main():
    parser = argparse.ArgumentParser(prog="stack3d")
    parser.add_argument(
        "--workspace",
        type=Path,
        default=Path(
            os.environ.get("ASSET_WORKSPACE", Path.home() / ".stack3d/workspace")
        ),
    )
    sub = parser.add_subparsers(dest="action", required=True)
    for name in ("doctor", "serve", "init", "paths"):
        sub.add_parser(name)
    for name in ("install-component", "remove-component"):
        sub.add_parser(name).add_argument("value")
    sub.add_parser("self-test").add_argument("--native", action="store_true")
    trellis = sub.add_parser("register-trellis")
    trellis.add_argument("--install", type=Path, default=trellis_folder())
    trellis.add_argument("--resolution", type=int, choices=[512, 1024], default=1024)
    setup = sub.add_parser("provision")
    setup.add_argument("name", choices=["character", "unirig"])
    setup.add_argument("--python", default=sys.executable)
    setup.add_argument("--install")
    args = parser.parse_args()
    root = args.workspace.resolve()
    init(root)
    if args.action == "serve":
        from ..server import build

        build(root).run(transport="stdio")
        return
    if args.action == "self-test":
        result = asyncio.run(self_test(args.native, tools(root)))
    elif args.action == "register-trellis":
        result = manage(
            root,
            "install-component",
            trellis_manifest(args.install.resolve(), args.resolution),
        )
    elif args.action == "provision":
        result = provision(root, args.name, args.python, args.install)
    elif args.action.endswith("-component"):
        result = manage(root, args.action, args.value)
    elif args.action == "paths":
        result = {
            "workspace": str(root),
            "runtime": str(BASE),
            "skills": str(Path(__file__).with_name("skills")),
        }
    else:
        result = doctor(root)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
