"""Executable character finishing: preserve geometry, patch Base Color, prove the result."""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys

from .blender import Blender
from .character_pipeline import CharacterPipeline
from .decomposition import verify_glb
from .orchestrator import atomic
from .quality_route import quality_route


def _local_file(path, suffixes):
    path = Path(path).resolve(strict=True)
    if not path.is_file() or path.suffix.lower() not in suffixes:
        raise ValueError(f"Unexpected or missing input: {path.name}")
    return path


def _digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _binary_glb(path):
    verify_glb(path)
    buf = path.read_bytes()
    n = struct.unpack_from("<I", buf, offset=12)[0]
    offset = 20 + n
    size, name = struct.unpack_from("<I4s", buf, offset=offset)
    if name != b"BIN\0" or size != len(buf) - offset - 8:
        raise ValueError("Expected one embedded GLB binary buffer")
    return json.loads(buf[20:offset]), buf[offset+8:]


def verify_color_only(before, after, *, animated=True):
    """Prove that the original geometry, UV, rig, animation and non-albedo channels are unchanged."""
    old, old_bin = _binary_glb(before)
    new, new_bin = _binary_glb(after)
    if not new_bin.startswith(old_bin):
        raise ValueError("Color transfer replaced original binary data")
    if animated and (not old.get("skins") or not old.get("animations")):
        raise ValueError("Expected an animated rig; use static mode only for static assets")
    required = {"Idle", "Walk", "Run"}
    if animated and not required.issubset({a.get("name") for a in old["animations"]}):
        raise ValueError("Expected the three proven animation clips")
    test = copy.deepcopy(new)
    for k in ("images", "textures", "bufferViews"):
        if len(new[k]) != len(old[k]) + 1 or new[k][:-1] != old[k]:
            raise ValueError(f"Unexpected replacement beyond one Base Color {k} entry")
        test[k].pop()
    if len(new["buffers"]) != 1 or len(old["buffers"]) != 1:
        raise ValueError("Expected a single embedded binary buffer")
    test["buffers"][0]["byteLength"] = old["buffers"][0]["byteLength"]
    prims = [x for m in old["meshes"] for x in m["primitives"]]
    if len(prims) != 1:
        raise ValueError("Expected one paint primitive; finish before splitting")
    m = prims[0]["material"]
    path = "pbrMetallicRoughness"
    a, b = old["materials"][m][path]["baseColorTexture"], new["materials"][m][path]["baseColorTexture"]
    if b["index"] != len(old["textures"]) or new["textures"][-1]["source"] != len(old["images"]):
        raise ValueError("Base Color must point at the newly embedded image")
    old_image = old["images"][old["textures"][a["index"]]["source"]]["bufferView"]
    new_image = new["images"][-1]["bufferView"]
    if new_image != len(old["bufferViews"]):
        raise ValueError("Expected one new embedded image view")
    old_view, new_view = old["bufferViews"][old_image], new["bufferViews"][new_image]
    def image_bytes(blob, view):
        start = view.get("byteOffset", 0)
        return blob[start:start+view["byteLength"]]
    if image_bytes(old_bin, old_view) == image_bytes(new_bin, new_view):
        raise ValueError("Base Color payload did not change")
    test["materials"][m][path]["baseColorTexture"]["index"] = a["index"]
    if test != old:
        raise ValueError("A changed property is outside the permitted Base Color transfer")
    return {"geometry_uv_rig_animation_and_non_color_channels_preserved": True,
            "original_binary_prefix_preserved": True,
            "clips": sorted(a["name"] for a in old.get("animations", []) if a.get("name")),
            "baseline_sha256": _digest(before), "candidate_sha256": _digest(after)}


def _stage(command, log, timeout):
    with log.open("w", encoding="utf-8") as file:
        subprocess.run(command, stdin=subprocess.DEVNULL, stdout=file, stderr=subprocess.STDOUT,
                       check=True, timeout=timeout)


def _paths_from_job(pipe, job, prepare_steps, candidate):
    state = pipe.status(job)
    if prepare_steps:
        state = pipe.run(job, prepare_steps)
    index = candidate if candidate is not None else state.get("accepted") or state.get("best")
    if type(index) is not int or not 1 <= index <= len(state["candidates"]):
        raise ValueError("No character candidate: prepare a job first or use --prepare-steps")
    c = state["candidates"][index - 1]
    if c.get("status") != "evaluated" or not c.get("checks") or not all(c["checks"].values()):
        raise ValueError("Candidate failed geometry, UV, rig or Godot checks; fix it before texturing")
    return Path(c["directory"]) / "asset.glb", Path(c["asset"]), index


def finish(output, reference, *, mesh=None, rigged=None, workspace="workspace", job=None,
           candidate=None, prepare_steps=0, comfy=None, models_yaml=None, painted_replay=None,
           texture_python=None, blender="blender", godot="godot", timeout=1800, scripts=None,
           extra_comparison=None, motion_capture=False, recipe_diagnosis="source_defect", animated=True,
           description=None, source=None, aligned_raw=None, origin="", license="", target_triangles=None):
    """Build a reviewable candidate. Never overwrite source assets or auto-promote a result."""
    if recipe_diagnosis != "source_defect":
        raise ValueError("For projection-only artifacts, use rebake on the approved UV target instead of UltraTex")
    if type(timeout) is not int or not 30 <= timeout <= 7200:
        raise ValueError("Invalid stage time limit")
    if type(prepare_steps) is not int or not 0 <= prepare_steps <= 6:
        raise ValueError("prepare_steps must be between zero and six")
    if Path(output).exists():
        raise FileExistsError('Finishing requires a new output directory')
    if not animated and (motion_capture or job is not None or description is not None):
        raise ValueError("Static mode takes one prepared mesh/target and cannot use the humanoid job or motion capture")
    if description is not None:
        if job is not None or mesh is not None or rigged is not None or candidate is not None:
            raise ValueError("A fresh character brief cannot be mixed with a job or prepared assets")
        pipe = CharacterPipeline(workspace, blender=Blender(blender), godot=godot)
        opts = {} if target_triangles is None else {"target_triangles": target_triangles}
        new = pipe.start(description, source, aligned_raw, [reference], opts, origin=origin, license=license)
        job, prepare_steps = new["id"], (prepare_steps or 4)
    elif any(x is not None for x in (source, aligned_raw, target_triangles)):
        raise ValueError("Source, aligned raw and target triangle budget require a fresh description")
    if job is not None:
        if mesh is not None or rigged is not None:
            raise ValueError("Use either a character job or one prepared mesh/rig pair")
        mesh, rigged, candidate = _paths_from_job(CharacterPipeline(workspace, blender=Blender(blender), godot=godot), job, prepare_steps, candidate)
    elif prepare_steps or candidate is not None or mesh is None or rigged is None:
        raise ValueError("Provide both a paint mesh and a matching pre-split rigged GLB")
    mesh = _local_file(mesh, {".glb"})
    rigged = _local_file(rigged, {".glb"})
    reference = _local_file(reference, {".png", ".jpg", ".jpeg", ".webp"})
    verify_glb(mesh)
    verify_glb(rigged)
    scripts = Path(scripts or Path(__file__).resolve().parents[1] / "scripts").resolve()
    for required in ("run_ultratex.py", "apply_ultratex.py", "texture_compare_blender.py", "run_texture_motion.py"):
        if not (scripts / required).is_file():
            raise ValueError("Run from the repository checkout or supply its trusted --scripts directory")
    if painted_replay is not None:
        if comfy is not None or models_yaml is not None:
            raise ValueError("Replay and live UltraTex are mutually exclusive")
        painted_replay = _local_file(painted_replay, {".glb"})
        verify_glb(painted_replay)
    else:
        if comfy is None or models_yaml is None or not (Path(comfy) / "main.py").is_file() or not Path(models_yaml).is_file():
            raise ValueError("Live UltraTex needs the installed ComfyUI runtime and its models.yaml")
    extra_comparison = extra_comparison or {}
    if set(extra_comparison) - {"raw", "projection", "low"}:
        raise ValueError("Optional renders are raw, projection or low only")
    for p in extra_comparison.values():
        verify_glb(_local_file(p, {".glb"}))
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    state = {"status": "working", "candidate": None, "selected": None, "baseline": str(rigged),
             "job": job, "job_candidate": candidate, "animated": animated, "runtime": "painted_replay" if painted_replay else "local_ultratex",
             "inputs": {name: {"path": str(path), "sha256": _digest(path)}
                        for name, path in (("paint_mesh", mesh), ("rigged_baseline", rigged), ("front_reference", reference))},
             "phases": [], "mandatory_head_stage": "after_color_review_before_final_delivery"}
    if painted_replay:
        state["inputs"]["painted_replay"] = {"path": str(painted_replay), "sha256": _digest(painted_replay)}

    def checkpoint():
        atomic(output / "finish-result.json", state)

    def stage(name, command):
        state["stage"] = name
        checkpoint()
        _stage(list(map(str, command)), output / (name + ".log"), timeout)
        state["phases"].append(name)
        checkpoint()

    checkpoint()
    try:
        # Run the existing strict correspondence check before model work.
        guard = ("import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); "
                 "from apply_ultratex import load_glb,surface_signature; "
                 "a,b=(Path(p) for p in sys.argv[2:]); "
                 "sys.exit(0 if surface_signature(*load_glb(a))==surface_signature(*load_glb(b)) else "
                 "'Paint mesh and rigged baseline have different geometry/UVs')")
        stage("verify_input_uv", [sys.executable, "-c", guard, scripts, mesh, rigged])
        result = output / "character.glb"
        if painted_replay:
            stage("apply_saved_base_color", [sys.executable, scripts / "apply_ultratex.py",
                                             rigged, painted_replay, result])
        else:
            flags = quality_route("animated_humanoid" if animated else "static", "good", "source_defect", True, True)["ultratex_flags"]
            generated = output / "ultratex"
            stage("ultratex", [texture_python or sys.executable, scripts / "run_ultratex.py",
                  "--comfy", Path(comfy).resolve(), "--models-yaml", Path(models_yaml).resolve(),
                  "--mesh", mesh, "--reference", reference, "--rigged", rigged,
                  "--output", generated, "--timeout", timeout - 15, *flags])
            result = generated / "character.glb"
        state["invariants"] = verify_color_only(rigged, result, animated=animated)
        state["candidate"] = str(result)
        checkpoint()
        render = output / "compare-request.json"
        stages = {"before": {"file": str(rigged), "modes": ["geometry", "base", "pbr"]},
                  "after": {"file": str(result), "modes": ["geometry", "base", "pbr"]}}
        for name, path in extra_comparison.items():
            stages[name] = {"file": str(Path(path).resolve()), "modes": ["geometry"] if name == "raw" else ["geometry", "base"]}
        atomic(render, {"output": str(output / "comparison"), "alignment": str(rigged), "stages": stages,
                        "views": ["front", "detail", "threequarter", "back"]})
        stage("blender_compare", [blender, "-b", "--factory-startup", "--disable-autoexec", "--python-exit-code",
                                   "1", "--python", scripts / "texture_compare_blender.py", "--", render])
        verify = ("import sys; from pathlib import Path; from stack3d.godot import verify; "
                  "print(verify(Path(sys.argv[1]), executable=sys.argv[2], timeout=int(sys.argv[3]), animated=(sys.argv[4]=='1')))")
        stage("godot_verify", [sys.executable, "-c", verify, result, godot, max(10, timeout - 10), int(animated)])
        if motion_capture:
            stage("godot_motion_capture", [sys.executable, scripts / "run_texture_motion.py", "--godot",
                  godot, "--asset", result, "--output", output / "motion"])
        state.update(status="needs_visual_review", stage=None)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        state.update(status="blocked", error=str(exc))
    checkpoint()
    return state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True, help="Clean unlit/evenly lit front view")
    for key in ("mesh", "rigged", "comfy", "models_yaml", "painted_replay", "scripts"):
        parser.add_argument("--" + key.replace("_", "-"), type=Path)
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    parser.add_argument("--job")
    parser.add_argument("--description", help="Start a fresh local humanoid preparation job")
    parser.add_argument("--source", type=Path, help="Reuse an approved high-poly projection GLB")
    parser.add_argument("--aligned-raw", type=Path, help="Optional aligned raw GLB to preserve and repair")
    parser.add_argument("--origin", default="")
    parser.add_argument("--license", default="")
    parser.add_argument("--target-triangles", type=int)
    parser.add_argument("--static", dest="animated", action="store_false",
                        help="Use prepared static target and only verify static Godot import")
    parser.add_argument("--candidate", type=int)
    parser.add_argument("--prepare-steps", type=int, default=0)
    parser.add_argument("--texture-python")
    parser.add_argument("--blender", default=os.environ.get("ASSET_BLENDER", "blender"))
    parser.add_argument("--godot", default=os.environ.get("ASSET_GODOT", "godot"))
    parser.add_argument("--timeout", type=int, default=1800)
    parser.add_argument("--motion-capture", action="store_true")
    for k in ("raw", "projection", "low"):
        parser.add_argument("--compare-" + k, type=Path)
    args = vars(parser.parse_args())
    args["extra_comparison"] = {k: v for k in ("raw", "projection", "low")
                                if (v := args.pop("compare_" + k)) is not None}
    state = finish(**args)
    print(json.dumps(state, indent=2))
    if state["status"] == "blocked":
        raise SystemExit(2)


if __name__ == "__main__":
    main()