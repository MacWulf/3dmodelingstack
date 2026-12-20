"""One short-lived process per attempt. No shell, no MCP-supplied command lines."""

import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

from filelock import FileLock

from ..blender import Blender
from ..orchestrator import atomic
from .catalog import (
    BASE,
    OUTPUT,
    catalog,
    digest,
    fingerprint,
    gpu,
    missing,
    read,
    tools,
)
from .flow import (
    check_files,
    current_asset,
    fail,
    folder,
    incoming,
    latest,
    load,
    lock,
    validate_glb,
)


def run(argv):
    subprocess.run(
        [str(x) for x in argv], check=True, timeout=14400, stdin=subprocess.DEVNULL
    )


def adapter(spec, path, s, inputs):
    result = path / OUTPUT[spec["stage"]]
    request = path / "brief.json"
    previous = s["history"][:-1]
    atomic(
        request,
        {
            "schema": 1,
            "description": s["brief"],
            "kind": "character",
            "references": [s["file"]] if s["source"] == "image" else [],
            "source": current_asset(s),
            "stage": spec["stage"],
            "inputs": inputs,
            "notes": previous[-1].get("findings", "") if previous else "",
        },
    )
    run(
        [
            x.replace("{brief}", str(request)).replace("{output}", str(result))
            for x in spec["argv"]
        ]
    )
    if spec["stage"] == "split":
        return {"asset": result, "head": path / "head.glb", "seam": path / "seam.json"}
    return {"asset" if result.suffix == ".glb" else spec["stage"]: result}


def native(root, path, s, stage, inputs, cfg):
    source = current_asset(s)

    def spec(name):
        p = path / (name + ".json")
        atomic(p, inputs[name])
        return p

    def invoke(action, *args):
        run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "RemoteSigned",
                "-File",
                BASE / "run-character.ps1",
                "-Stage",
                action,
                "-Install",
                cfg["install"],
                "-RunDirectory",
                path,
                "-Blender",
                cfg["blender"],
                "-Godot",
                cfg["godot"],
                "-Label",
                "asset",
                *args,
            ]
        )

    if stage == "prepare":
        invoke("generate", "-Image", s["file"], "-SplitSpec", spec("split"))
        out = path / "asset-qwen/output/split_parts"
        return {
            "split": path / "split.json",
            "body": one(out, "body_*.png"),
            "head_crop": one(out, "head_*.png"),
        }
    if stage == "generate":
        out = path / "asset-qwen/output/split_parts"
        out.mkdir(parents=True)
        for part, key in (("body", "body"), ("head", "head_crop")):
            shutil.copyfile(latest(s, key), out / (part + "_00001.png"))
        invoke(
            "generate",
            "-Image",
            s["file"],
            "-SplitSpec",
            latest(s, "split"),
            "-ApprovedSplit",
        )
        return {"asset": one(path / "asset-08/output/3d", "asset_body_final_*.glb")}
    if stage in ("skeleton", "rig"):
        extra = (
            ["-ReviewSkeleton"]
            if stage == "skeleton"
            else [
                "-EditedSkeleton",
                incoming(root, inputs["edited"], {".fbx"})
                if "edited" in inputs
                else latest(s, "skeleton"),
            ]
        )
        invoke(
            "rig",
            "-Source",
            source,
            "-UniRigHome",
            cfg["unirig"],
            "-WslDistro",
            cfg["distro"],
            *extra,
        )
        return (
            {"skeleton": path / "unirig/01-predicted-skeleton.fbx"}
            if stage == "skeleton"
            else {"asset": path / "unirig/03-unirig-native.glb"}
        )
    if stage == "animate":
        motion = (
            spec("motion")
            if "motion" in inputs
            else BASE / "examples/quaternius-walk-in-place.json"
        )
        out = path / "motion.glb"
        invoke(
            "animate",
            "-Source",
            source,
            "-Motion",
            motion,
            "-BoneMap",
            spec("bone_map"),
            "-Candidate",
            out,
        )
        return {"asset": out}
    if stage == "split":
        invoke("coherent-split", "-Source", source, "-PlaneSpec", spec("plane"))
        return {
            "asset": path / "coherent/character.glb",
            "head": path / "coherent/head.glb",
            "seam": path / "coherent/seam.json",
        }
    if stage == "detail":
        out = path / "detail.glb"
        invoke(
            "normal-detail",
            "-Source",
            source,
            "-DenseSource",
            incoming(root, inputs["dense"], {".glb"}),
            "-RayDistance",
            float(inputs["ray_distance"]),
            "-Candidate",
            out,
        )
        return {"asset": out}
    if stage in ("joint", "contacts"):
        report = path / "report.json"
        invoke(
            "joint-check" if stage == "joint" else "contacts",
            "-Source",
            source,
            "-JointSpec" if stage == "joint" else "-ContactSpec",
            spec(stage),
            "-ReviewEvidence",
            report,
        )
        return {stage: report}
    if stage == "physics":
        project = cfg["physics_projects"][inputs["scene"]]
        if digest(Path(project["asset"])) != digest(Path(source)):
            raise ValueError(
                "Update the trusted review project's asset to match the reviewed GLB"
            )
        report = path / "physics.json"
        invoke(
            "secondary-physics",
            "-PhysicsProject",
            project["project"],
            "-PhysicsScene",
            project["scene"],
            "-PhysicsHz",
            int(inputs.get("hz", 60)),
            "-ReviewEvidence",
            report,
        )
        return {"physics": report}
    if stage == "verify":
        report = path / "verify.json"
        flags = []
        if s["target"] == "rigged":
            flags = ["--rigged"]
        if s["target"] == "animated":
            preserve = latest(s, "before_split")
            flags = ["--animated"] + (
                ["--preserve-from", preserve, "--godot", cfg["godot"]]
                if preserve
                else ["--new-clip"]
            )
        run(
            [
                sys.executable,
                BASE / "runtime/verify-glb.py",
                source,
                "--report",
                report,
                *flags,
            ]
        )
        if (
            "--preserve-from" in flags
            and read(report)["preservation"]["status"] != "passed"
        ):
            raise ValueError("Motion preservation was not verified")
        return {"verify": report}
    raise ValueError("Unsupported stage")


def one(directory, pattern):
    found = list(directory.glob(pattern))
    if len(found) != 1:
        raise RuntimeError("Expected exactly one output " + pattern)
    return found[0]


def execute(root, path, s):
    a = s["history"][-1]
    stage = a["stage"]
    cfg = tools(root)
    params = read(path / "inputs.json")
    if digest(Path(s["file"])) != s["sha256"] or fingerprint(cfg) != s["settings"]:
        raise ValueError("Source or runtime settings changed")
    for previous in s["history"][:-1]:
        if previous["decision"] == "approve":
            check_files(previous)
    if stage == "repair":
        rejected = next(
            a
            for a in reversed(s["history"])
            if a["decision"] == "revise" and a["index"] == s["index"]
        )
        check_files(rejected)
        Blender(cfg["blender"]).repair(
            rejected["files"]["asset"], path, params["repair"]
        )
        files = {"asset": path / "asset.glb", "technical": path / "technical.json"}
    else:
        component = catalog(root)[a["component"]]
        if fingerprint(component) != a["fingerprint"]:
            raise ValueError("Component changed. Restore pinned adapter")
        problems = missing(component, cfg, gpu())
        if problems:
            raise RuntimeError("Missing: " + str(problems))
        if component.get("builtin"):
            files = native(root, path, s, stage, params["inputs"], cfg)
        else:
            files = adapter(component, path, s, params["inputs"])
    for p in files.values():
        if (
            not p.resolve(strict=True).is_relative_to(path.resolve())
            or not p.is_file()
            or not p.stat().st_size
        ):
            raise ValueError("Invalid output " + str(p))
        if p.suffix == ".json":
            read(p)
        if p.suffix == ".glb":
            doc = validate_glb(p)
            if stage in ("rig", "animate", "split") and not doc.get("skins"):
                raise ValueError("Expected skinned output")
            if stage == "animate" and not doc.get("animations"):
                raise ValueError("Expected motion")
    if "asset" in files and files["asset"].with_suffix(".blend").is_file():
        files["blend"] = files["asset"].with_suffix(".blend")
    if stage == "split":
        files["before_split"] = Path(current_asset(s))
    if (
        "asset" in files
        and cfg["previews"]
        and shutil.which(cfg["blender"])
        and stage != "repair"
    ):
        run(
            [
                cfg["blender"],
                "-b",
                "--factory-startup",
                "--disable-autoexec",
                "--python-exit-code",
                "1",
                "--python",
                BASE / "runtime/render-import-cpu.py",
                "--",
                files["asset"],
                path,
            ]
        )
    for view in ("front", "back", "side", "threequarter"):
        p = path / (view + ".png")
        if p.is_file():
            files[view] = p
    return {k: str(p) for k, p in files.items()}


def work_once(root, job, n):
    work = folder(root, job)
    with FileLock(str(work / "worker.lock"), timeout=5):
        with lock(work):
            s = load(root, job)
            if s["status"] != "running" or len(s["history"]) != n:
                return
        a = s["history"][-1]
        try:
            with FileLock(str(root / "compute.lock"), timeout=14400):
                started = time.monotonic()
                files = execute(root, work / f"v{n:03}", s)
                a["compute_seconds"] = round(time.monotonic() - started, 2)
                a.update(
                    files=files, digests={k: digest(Path(v)) for k, v in files.items()}
                )
            s["status"] = "review"
        except Exception as exc:  # noqa: BLE001 - record backend errors at the worker boundary
            traceback.print_exc()
            fail(s, exc)
        a["seconds"] = round(time.time() - a["started"], 2)
        with lock(work):
            atomic(work / "project.json", s)


if __name__ == "__main__":
    work_once(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]))
