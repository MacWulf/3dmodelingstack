"""One short-lived process per attempt. No shell, no MCP-supplied command lines."""

import contextlib
import os
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

from filelock import FileLock

from ..blender import Blender
from ..orchestrator import atomic
from . import dispatch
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
    windows_env,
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

_scheduled_log = None


def run(argv):
    # Scheduled pythonw starts with no standard streams; forward backend logs explicitly.
    output = (
        {"stdout": _scheduled_log, "stderr": subprocess.STDOUT}
        if _scheduled_log
        else {}
    )
    subprocess.run(
        [str(x) for x in argv],
        check=True,
        env=windows_env() if str(argv[0]).lower() == "powershell.exe" else None,
        timeout=14400,
        stdin=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        **output,
    )


def adapter(spec, path, s, inputs):
    result = path / OUTPUT[spec["stage"]]
    request = path / "brief.json"
    previous = s["history"][:-1]
    piece = s["history"][-1].get("part")
    atomic(
        request,
        {
            "schema": 1,
            "description": (
                f"Reconstruct only the isolated {piece} in the approved camera pose. "
                if piece
                else ""
            )
            + s["brief"],
            "kind": "character",
            "references": [latest(s, "crop_" + piece)]
            if piece
            else ([s["file"]] if s["source"] == "image" else []),
            "part": piece,
            "source": None if piece else current_asset(s),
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

    attempt = s["history"][-1]
    name = attempt["component"]
    part = attempt.get("part")

    def blender(script, *args):
        run(
            [
                cfg["blender"],
                "-b",
                "--factory-startup",
                "--disable-autoexec",
                "--python-exit-code",
                "1",
                "--python",
                BASE / "runtime" / script,
                "--",
                *args,
            ]
        )

    if stage == "cloth":
        blender("cloth.py", source, spec("cloth"), path)
        return {
            "cloth_scene": path / "cloth.blend",
            "simulation": path / "simulation.json",
        }
    if stage == "isolate":
        row = inputs["isolation"]
        if not row.get("prompt", "").strip() or not row.get("join", "").strip():
            raise ValueError("Describe identity and seam cover or attachment")
        if part == "head" and any(step.get("part") == "glasses" for step in s["plan"]):
            row = {
                **row,
                "prompt": row["prompt"] + " Remove glasses, restore face beneath them.",
            }
        row = {
            **row,
            "prompt": row["prompt"]
            + " Keep "
            + row["join"]
            + ". Preserve pose, camera, scale and orientation. Only this part on white.",
        }
        atomic(path / "isolation.json", {part: row})
        invoke(
            "generate",
            "-Image",
            s["file"],
            "-SplitSpec",
            path / "isolation.json",
            "-OnlyPart",
            part,
        )
        return {
            "crop_" + part: one(
                path / "asset-qwen/output/split_parts", part + "_*.png"
            ),
            "isolation_" + part: path / "isolation.json",
        }
    if stage == "part":
        if name == "import-part":
            file = incoming(root, inputs["file"], {".glb"})
            shutil.copyfile(file, path / "piece.glb")
            return {"piece": path / "piece.glb"}
        out = path / "asset-qwen/output/split_parts"
        out.mkdir(parents=True)
        shutil.copyfile(latest(s, "crop_" + part), out / (part + "_00001.png"))
        q = attempt["quality"]
        invoke(
            "generate",
            "-Image",
            s["file"],
            "-SplitSpec",
            latest(s, "isolation_" + part),
            "-ApprovedSplit",
            "-OnlyPart",
            part,
            "-Profile",
            q["profile"],
            "-Quality",
            q["name"],
            "-Variation",
            attempt["variation"],
        )
        return {
            "piece": one(path / "asset-08/output/3d", "asset_" + part + "_final_*.glb"),
            "wtivo": one(path / "asset-08", "*/wtivo.json"),
        }
    if stage == "assemble":
        pieces = {
            a["part"]: a["files"]["piece"]
            for a in s["history"]
            if a["stage"] == "part" and a["decision"] == "approve"
        }
        fit = inputs["fit"]
        if set(fit["placements"]) != set(pieces) or set(fit) - {
            "placements",
            "body_cuts",
            "midline_x",
        }:
            raise ValueError(
                "Fit exactly the reviewed parts without filename overrides"
            )
        atomic(path / "sources.json", {"body": source, **pieces})
        blender("fit.py", spec("fit"), path / "sources.json")
        return {
            "asset": path / "asset-fitted.glb",
            "fit": path / "fit.json",
            "alignment": path / "alignment.json",
        }
    if stage == "finish" or name == "blender-humanoid":
        atomic(
            path / "controls.json",
            inputs["finish"] if stage == "finish" else inputs.get("humanoid", {}),
        )
        blender("refine.py", source, path, stage)
        files = {"asset": path / "result.glb", "metrics": path / "metrics.json"}
        if stage == "rig":
            files["mapping"] = path / "mapping.json"
        return files
    if stage == "prepare":
        split = inputs["split"]
        requested = [step["part"] for step in s["plan"] if step["stage"] == "part"]
        if requested:
            split = {"body": dict(split["body"])}
            strip = set(requested) & {"glasses", "accessory", "loincloth", "garment"}
            if strip:
                split["body"]["prompt"] += (
                    " Remove separate overlays ("
                    + ", ".join(sorted(strip))
                    + "). Keep fitted base clothing and original pose."
                )
            split["body"]["prompt"] += (
                " Keep full body with placeholders for replaced anatomy. Preserve landmarks for alignment."
            )
        atomic(path / "split.json", split)
        invoke("generate", "-Image", s["file"], "-SplitSpec", path / "split.json")
        out = path / "asset-qwen/output/split_parts"
        return {
            "split": path / "split.json",
            "body": one(out, "body_*.png"),
            **({"head_crop": one(out, "head_*.png")} if "head" in split else {}),
        }
    if stage == "generate":
        out = path / "asset-qwen/output/split_parts"
        out.mkdir(parents=True)
        shutil.copyfile(latest(s, "body"), out / "body_00001.png")
        invoke(
            "generate",
            "-Image",
            s["file"],
            "-SplitSpec",
            latest(s, "split"),
            "-ApprovedSplit",
            "-Profile",
            attempt["quality"]["profile"],
            "-Quality",
            attempt["quality"]["name"],
            "-Variation",
            attempt["variation"],
        )
        return {
            "asset": one(path / "asset-08/output/3d", "asset_body_final_*.glb"),
            "wtivo": one(path / "asset-08", "*/wtivo.json"),
        }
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
        if "expressions" in inputs:
            atomic(
                path / "clip.json",
                {**read(motion), "expressions": inputs["expressions"]},
            )
            motion = path / "clip.json"
        out = path / "motion.glb"
        invoke(
            "animate",
            "-Source",
            source,
            "-Motion",
            motion,
            "-BoneMap",
            spec("bone_map") if "bone_map" in inputs else latest(s, "mapping"),
            "-Candidate",
            out,
        )
        blender("check_motion.py", out, path / "deformation.json")
        return {"asset": out, "deformation": path / "deformation.json"}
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
            if stage == "part":
                files = {"piece": files["asset"]}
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
            if stage == "part" and (doc.get("skins") or doc.get("animations")):
                raise ValueError("Parts must be static")
            if stage in ("rig", "animate", "split") and not doc.get("skins"):
                raise ValueError("Expected skinned output")
            if stage == "animate" and not doc.get("animations"):
                raise ValueError("Expected motion")
    if "asset" in files and files["asset"].with_suffix(".blend").is_file():
        files["blend"] = files["asset"].with_suffix(".blend")
    if stage == "split":
        files["before_split"] = Path(current_asset(s))
    if stage in ("rig", "animate") and "asset" in files and shutil.which(cfg["blender"]):
        future = s["plan"][s["index"] + 1:]
        if any(step["stage"] in ("animate", "split") for step in future):
            advice = path / "anatomy.json"
            try:
                run([
                    cfg["blender"], "-b", "--factory-startup", "--disable-autoexec",
                    "--python-exit-code", "1", "--python",
                    BASE / "runtime/anatomy_suggestions.py", "--", files["asset"], advice,
                ])
                report = read(advice)
                if report.get("schema_version") != 1 or not {"bone_map", "plane"} <= report.keys():
                    raise ValueError("Unrecognized anatomy report")
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                # The rig or animation itself remains usable with explicit inputs.
                atomic(advice, {"schema_version": 1, **{
                    key: {"status": "review", "reason": str(exc)[:240], "value": None}
                    for key in ("bone_map", "plane")
                }})
            files["anatomy"] = advice
    subject = files.get("piece", files.get("asset"))
    if (
        subject is not None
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
                subject,
                path,
            ]
        )
    if (path / "framing.json").is_file():
        files["framing"] = path / "framing.json"
    for view in ("front", "back", "side", "threequarter"):
        p = path / (view + ".png")
        if p.is_file():
            files[view] = p
    return {k: str(p) for k, p in files.items()}


def work_once(root, job, n, token=None):
    work = folder(root, job)
    with FileLock(str(work / "worker.lock"), timeout=5):
        with lock(work):
            s = load(root, job)
            if (
                s["status"] != "running"
                or len(s["history"]) != n
                or s["history"][-1].get("scheduler_id") != token
            ):
                return
            a = s["history"][-1]
            a.update(worker_entered=time.time(), pid=os.getpid())
            atomic(work / "project.json", s)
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


def main(root, job, n, token=None):
    global _scheduled_log
    if token is None:
        work_once(root, job, n)
        return
    # The task may start just after reconnect has recovered it; never run it again.
    s = load(root, job)
    if (
        not 1 <= n <= len(s["history"])
        or s["history"][n - 1].get("scheduler_id") != token
    ):
        return
    try:
        with (folder(root, job) / f"v{n:03}" / "worker.log").open(
            "a", encoding="utf-8", buffering=1
        ) as stream:
            _scheduled_log = stream
            with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
                try:
                    work_once(root, job, n, token)
                except Exception:
                    traceback.print_exc()
                    raise
    finally:
        _scheduled_log = None
        dispatch.discard(token)


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]), *sys.argv[4:])
