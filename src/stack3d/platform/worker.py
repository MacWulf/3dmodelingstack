"""One short-lived process per attempt. No shell, no MCP-supplied command lines."""

import contextlib
import os
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

import psutil
from filelock import FileLock, ReadWriteLock

from ..blender import Blender, blender_command
from ..storage import atomic
from . import dispatch, multiview, part_repair
from .queue.runtime import heartbeat
from .queue.reports import complete_report
from .stages import Stage
from .catalog import (
    BASE,
    OUTPUT,
    catalog,
    digest,
    fingerprint,
    gpu,
    missing,
    read,
    settings,
    resolve_tools,
    windows_env,
)
from .flow import (
    check_files,
    current_asset,
    fail,
    folder,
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


def adapter(spec, path, s, inputs, view_set=None):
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
            + s["brief"]
            + (" Exclude these separately fitted details and restore the underlying surfaces: "
               + ", ".join(r["label"] for r in s["components"]["recipes"])
               if spec["stage"]=="generate" and (s.get("components") or {}).get("recipes") else ""),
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
    if view_set:
        brief=read(request)
        brief["references"]=[str(path/f"reference_{key}.png") for key in view_set["views"]]
        brief["reference_set"]=view_set
        atomic(request,brief)
    run(
        [
            x.replace("{brief}", str(request)).replace("{output}", str(result))
            for x in spec["argv"]
        ]
    )
    if spec["stage"] == "split":
        return {"asset": result, "head": path / "head.glb", "seam": path / "seam.json"}
    return {"asset" if result.suffix == ".glb" else spec["stage"]: result}


def _execute_backend(root, path, s, params, cfg, view_set):
    a = s["history"][-1]
    stage = a["stage"]
    inputs = params["inputs"]
    if a.get("repair_source") and stage=="part":
        original=s["history"][a["repair_source"]-1]
        check_files(original)
        files=part_repair.execute(root,path,a,original,params["repair"],cfg["blender"],run)
    elif stage == "repair":
        rejected = s["history"][a["repair_source"] - 1]
        check_files(rejected)
        options = dict(params["repair"])
        cap = a.get("triangles")
        from ..adapters.pixelartistry.budget_policy import body_repair_target
        options["target_triangles"] = body_repair_target(options.get("target_triangles"), cap)
        Blender(cfg["blender"]).repair(rejected["files"]["asset"], path, options)
        if cap is not None:
            from ..adapters.pixelartistry.graph_compile import glb_triangle_count
            if glb_triangle_count(path / "asset.glb") > cap:
                raise ValueError("Repair output exceeds accepted source triangle limit")
        files = {"asset": path / "asset.glb", "technical": path / "technical.json"}
    else:
        component = catalog(root)[a["component"]]
        if fingerprint(component) != a["fingerprint"]:
            raise ValueError("Component changed. Restore pinned adapter")
        problems = missing(component, cfg, gpu(), root)
        if problems:
            raise RuntimeError("Missing: " + str(problems))
        if component.get("builtin"):
            files = Stage(root, path, s, stage, params["inputs"], cfg, run).execute()
        else:
            files = adapter(component, path, s, inputs,view_set)
            if stage == "part":
                files = {"piece": files["asset"]}
    return files


def _validate_outputs(path, stage, files):
    """Reject nonlocal, missing or incompatible backend output before previewing it."""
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
            if stage in ("rig", "animate", "ground", "split") and not doc.get("skins"):
                raise ValueError("Expected skinned output")
            if stage in ("animate", "ground") and not doc.get("animations"):
                raise ValueError("Expected motion")


def _collect_anatomy(path, s, stage, cfg, files):
    if (
        stage in ("rig", "animate", "ground")
        and "asset" in files
        and shutil.which(cfg["blender"])
    ):
        future = s["plan"][s["index"] + 1 :]
        if any(step["stage"] in ("animate", "split") for step in future):
            advice = path / "anatomy.json"
            try:
                run(
                    blender_command(cfg["blender"], BASE / "engines/blender/anatomy_suggestions.py",
                                    files["asset"], advice)
                )
                report = read(advice)
                if (
                    report.get("schema_version") != 1
                    or not {"bone_map", "plane"} <= report.keys()
                ):
                    raise ValueError("Unrecognized anatomy report")
            except (
                OSError,
                ValueError,
                RuntimeError,
                subprocess.SubprocessError,
            ) as exc:
                # The rig or animation itself remains usable with explicit inputs.
                atomic(
                    advice,
                    {
                        "schema_version": 1,
                        **{
                            key: {
                                "status": "review",
                                "reason": str(exc)[:240],
                                "value": None,
                            }
                            for key in ("bone_map", "plane")
                        },
                    },
                )
            files["anatomy"] = advice


def _collect_previews(path, stage, cfg, a, files, refs):
    subject = files.get("piece", files.get("asset"))
    if (
        subject is not None
        and (cfg["previews"] or refs or a.get("repair_source"))
        and shutil.which(cfg["blender"])
        and (stage != "repair" or refs)
    ):
        run(
            blender_command(cfg["blender"], BASE / "engines/blender/render-import-cpu.py",
                            subject, path)
        )
    if (path / "framing.json").is_file():
        files["framing"] = path / "framing.json"
    for view in multiview.REVIEW_VIEWS:
        p = path / (view + ".png")
        if p.is_file():
            files[view] = p
    if refs or ("patch" in files):
        if not multiview.ANGLES.keys()<=files.keys():
            raise ValueError("Four rendered views required")
        if refs:
            multiview.compare(path,files)


def execute(root, path, s):
    a = s["history"][-1]
    stage = a["stage"]
    configured = settings(root)
    cfg = resolve_tools(configured)
    params = read(path / "inputs.json")
    if digest(Path(s["file"])) != s["sha256"] or fingerprint(configured) != s["settings"]:
        raise ValueError("Source or runtime settings changed")
    for previous in s["history"][:-1]:
        if previous["decision"] == "approve":
            check_files(previous)
    inputs=params["inputs"]
    component=catalog(root).get(a["component"],{})
    refs,view_set=multiview.prepare(root,path,s,inputs,component)
    files = _execute_backend(root, path, s, params, cfg, view_set)
    files.update(refs)
    _validate_outputs(path, stage, files)
    if "asset" in files and files["asset"].with_suffix(".blend").is_file():
        files["blend"] = files["asset"].with_suffix(".blend")
    if stage == "split":
        files["before_split"] = Path(current_asset(s))
    _collect_anatomy(path, s, stage, cfg, files)
    _collect_previews(path, stage, cfg, a, files, refs)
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
            a.update(worker_entered=time.time(), pid=os.getpid(), birth=psutil.Process().create_time())
            atomic(work / "project.json", s)
        try:
            gate = ReadWriteLock(root / "compute.sqlite3", timeout=14400, is_singleton=False)
            queued = a.get("queue_token")
            pulse = heartbeat(work / f"v{n:03}") if queued else contextlib.nullcontext()
            with pulse, (gate.read_lock() if queued else gate.write_lock()):
                started = time.monotonic()
                files = execute(root, work / f"v{n:03}", s)
                a["compute_seconds"] = round(time.monotonic() - started, 2)
                a.update(
                    files=files, digests={k: digest(Path(v)) for k, v in files.items()}
                )
            s["status"] = "review"
            complete_report(s, a)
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
