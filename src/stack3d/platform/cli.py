"""Privileged local operations stay outside the MCP surface."""

import argparse
import asyncio
import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from filelock import FileLock

from ..storage import atomic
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
                BASE / "launchers/bootstrap-unirig-windows.ps1", "-Root", directory,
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
                BASE / "launchers/bootstrap-windows.ps1",
                "-Root",
                directory,
                "-Python",
                python,
                *(["-WithCGAL"] if cfg.get("remesh_backend") == "cgal" else []),
                *(["-WithWTiVo"] if cfg.get("remesh_backend") == "wtivo" else []),
            ],
            check=True,
            env=windows_env(),
        )
        subprocess.run(
            [
                *cmd,
                BASE / "launchers/run-windows.ps1",
                "-Stage",
                "preflight",
                "-Install",
                directory,
                "-RunDirectory",
                root / "preflight",
                "-Blender",
                cfg["blender"],
                "-RemeshBackend", cfg.get("remesh_backend", "cumesh"),
                "-WTiVoCPULimit", str(cfg.get("wtivo_cpu_limit", 8)),
            ],
            check=True,
            env=windows_env(),
        )
        cfg["install"] = str(directory)
    atomic(root / "settings.json", cfg)
    return doctor(root)


def head_nod_steps():
    # Technical fixture only; no production character or motion assumptions.
    frames = []
    for frame, degrees in ((0, 0), (8, 7), (16, 0), (24, -7), (32, 0)):
        a = math.radians(degrees) / 2
        frames.append({
            "frame": frame,
            "rotations": {"pelvis": [1, 0, 0, 0], "Head": [math.cos(a), math.sin(a), 0, 0]},
            "pelvis_displacement_by_height": [0, 0, 0],
        })
    return (
        ("animate", {"bone_map": {"map": {"Body": "pelvis", "Nod": "Head"}},
                     "motion": {"name": "Smoke_Nod", "fps": 24, "frames": frames}}, "deformation"),
        ("split", {"plane": {"point": [0, 0, .32], "normal": [0, 0, 1],
                              "tolerance": 1e-5}}, "seam"),
        ("verify", {}, "verify"),
    )


def check_head_nod_evidence(stage, report):
    if stage == "animate":
        meshes = report.get("meshes", {}).values()
        passed = report.get("samples", 0) >= 3 and bool(meshes) and all(
            m["unweighted"] == 0 and m["edges_above_2x"] == 0
            and m["peak_motion_by_height"] > .001 and m["endpoint_distance"] < 1e-5
            for m in meshes
        )
    elif stage == "split":
        passed = (report.get("coverage") == "sampled_action"
                  and report.get("paired_seam_vertices", 0) >= 3
                  and report.get("poses_measured", 0) >= 3
                  and 0 <= report.get("max_gap_asset_units", 1) <= 1e-5)
    elif stage == "verify":
        motion = report.get("preservation", {})
        passed = (report.get("skinned_primitives") == 2 and motion.get("status") == "passed"
                  and any(c["clip"] == "Smoke_Nod" and c["joints"] == 2
                          and c["pose_samples"] >= 3 and not c["failed_metrics"]
                          for c in motion.get("clips", [])))
    else:
        raise ValueError(f"Unknown nod smoke stage: {stage}")
    if not passed:
        raise RuntimeError(f"Synthetic nod smoke failed at {stage}: {report}")


def worker_failure(state, stage):
    attempt = state.get("last_attempt") or {}
    message = f"Self-test failed at {stage} (status: {state.get('status', 'unknown')})"
    # Dispatch errors are recorded in project state before a worker can write a log.
    if attempt.get("error"):
        message += f"\n{attempt['error']}"
    if attempt.get("log"):
        try:
            with Path(attempt["log"]).open("rb") as stream:
                stream.seek(max(0, stream.seek(0, os.SEEK_END) - 6000))
                tail = stream.read().decode("utf-8", errors="replace").strip()
        except OSError as exc:
            message += f"\nWorker log unavailable: {exc}"
        else:
            if tail:
                message += f"\n{tail}"
    return message


async def self_test(native=False, config=None, head_nod=False):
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
                or not (BASE / "engines/godot/compare_pose.gd").is_file()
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
            if native or head_nod:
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
                        BASE / ("diagnostics/make_nod_fixture.py" if head_nod else "diagnostics/make_coherent_fixture.py"),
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
                        extras=["split"] if head_nod else [],
                    )
                )["id"]
                await call("approve_project", job=job)
                steps = head_nod_steps() if head_nod else (
                    ("animate", {"bone_map": {"map": {"Joint": "pelvis"}}}, "asset"),
                    ("verify", {}, "verify"),
                )
                for expected, data, evidence_key in steps:
                    state = await call("run_next_step", job=job, inputs=data)
                    async with asyncio.timeout(420):
                        while state["status"] == "running":
                            await asyncio.sleep(0.5)
                            state = await call("get_status", job=job)
                    if state["status"] != "review":
                        raise RuntimeError(worker_failure(state, expected))
                    attempt = state["last_attempt"]
                    if attempt["stage"] != expected:
                        raise RuntimeError(f"Unexpected smoke stage: {attempt['stage']}")
                    await call("get_evidence", job=job, key=evidence_key)
                    if head_nod:
                        check_head_nod_evidence(expected, read(Path(attempt["files"][evidence_key])))
                    await call(
                        "review_step",
                        job=job,
                        attempt=state["attempts"],
                        decision="approve",
                        findings="Synthetic protocol fixture only, no visual rating",
                    )
                exported = await call("export_project", job=job)
                if head_nod:
                    if not all(Path(exported[key]).is_file() for key in ("asset", "head", "report")):
                        raise RuntimeError("Missing animated body, separate head or report")
                    summary["head_nod"] = "passed; locomotion not tested"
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
    smoke = sub.add_parser("self-test")
    smoke.add_argument("--native", action="store_true")
    smoke.add_argument("--head-nod", action="store_true", help="Run the separate synthetic Blender + Godot nod smoke test")
    trellis = sub.add_parser("register-trellis")
    trellis.add_argument("--install", type=Path, default=trellis_folder())
    trellis.add_argument("--resolution", type=int, choices=[512, 1024], default=1024)
    setup = sub.add_parser("provision")
    setup.add_argument("name", choices=["character", "unirig", "threejs"])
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
        result = asyncio.run(self_test(args.native, tools(root), head_nod=args.head_nod))
    elif args.action == "register-trellis":
        result = manage(
            root,
            "install-component",
            trellis_manifest(args.install.resolve(), args.resolution),
        )
    elif args.action == "provision" and args.name == "threejs":
        from .three import provision as install_viewer
        result = install_viewer(root)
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
