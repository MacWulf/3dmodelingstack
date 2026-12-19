"""Resumable zero-cost character pipeline with independent, versioned candidates."""
from contextlib import contextmanager
from dataclasses import replace
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import time
import uuid

from .blender import Blender
from .godot import verify
from .orchestrator import atomic, glb
from .providers import choose, configured, run_local
from .quality_route import recipe_locator

CRITERIA = ("reference_fidelity", "anatomy", "visual_quality", "style", "topology",
            "textures", "animation", "engine", "resources")
STRATEGIES = {
    "solid-voxel": {"method": "solid_voxel", "voxel_fraction": .0025, "smooth_iterations": 2,
                    "trim_faces": 6, "fill_sides": 5, "cage_fraction": .007, "ray_fraction": .025},
    "adaptive": {"method": "solid_voxel", "voxel_fraction": .0045, "adaptivity": .30,
                 "smooth_iterations": 1, "cage_fraction": .01, "ray_fraction": .035},
    "voxel": {"method": "voxel_remesh", "voxel_fraction": .0035, "smooth_iterations": 2,
              "trim_faces": 6, "fill_sides": 5, "cage_fraction": .007, "ray_fraction": .025},
    "solid": {"method": "solid_remesh", "cage_fraction": .007, "ray_fraction": .025},
    "quad": {"method": "solid_voxel", "voxel_fraction": .004, "smooth_iterations": 2,
             "quadriflow": True, "cage_fraction": .007, "ray_fraction": .025},
    "decimate": {"method": "decimate", "cage_fraction": .007, "ray_fraction": .025},
}
DEFAULTS = {
    "target_triangles": 15000, "texture_size": 1024, "max_seconds": 1800, "max_candidates": 6,
    "source_triangles": 100000,
    "max_sources": 2, "stagnation": 3, "max_credits": 0, "vram_gb": 10, "pose": "A",
    "min_silhouette": .82, "min_coverage": .96, "max_strain_p95": .35, "review_threshold": 75,
    "render": True,
}


@contextmanager
def write_lock(path):
    """The OS releases the workspace writer lock after an interrupted process."""
    with path.open("a+b") as lock:
        if lock.tell() == 0:
            lock.write(b"\0")
            lock.flush()
        lock.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def settings(options):
    if set(options) - DEFAULTS.keys():
        raise ValueError("Unknown character setting")
    result = DEFAULTS | options
    if "source_triangles" not in options and type(result["target_triangles"]) is int:
        result["source_triangles"] = max(result["source_triangles"], result["target_triangles"])
    int_limits = {"target_triangles": (100, 200000), "texture_size": (256, 2048),
                  "max_seconds": (1, 86400), "max_candidates": (1, 30), "max_sources": (1, 5),
                  "stagnation": (1, 30), "max_credits": (0, 0), "review_threshold": (0, 100)}
    for name, (lo, hi) in int_limits.items():
        if type(result[name]) is not int or not lo <= result[name] <= hi:
            raise ValueError(f"Invalid {name}")
    source_triangles = result["source_triangles"]
    if type(source_triangles) is not int or (source_triangles != 0 and not
                                             result["target_triangles"] <= source_triangles <= 200000):
        raise ValueError("source_triangles must be zero or between target_triangles and 200000")
    for name, lo, hi in (("min_silhouette", 0, 1), ("min_coverage", 0, 1),
                         ("max_strain_p95", 0, 3), ("vram_gb", 0, 96)):
        if type(result[name]) not in (int, float) or not lo <= result[name] <= hi:
            raise ValueError(f"Invalid {name}")
    if result["pose"] not in ("A", "T") or type(result["render"]) is not bool:
        raise ValueError("Invalid pose or render setting")
    return result


def visual_review(document):
    expected = {"scores", "findings", "evidence"}
    if not isinstance(document, dict) or set(document) != expected:
        raise ValueError("Visual review must contain scores, findings and evidence")
    scores = document["scores"]
    if not isinstance(scores, dict) or set(scores) != set(CRITERIA) or any(
        type(n) not in (float, int) or not math.isfinite(n) or not 0 <= n <= 100 for n in scores.values()
    ):
        raise ValueError("Every review criterion requires a numeric score from 0 to 100")
    if not isinstance(document["findings"], str) or not document["findings"].strip():
        raise ValueError("Visual review requires specific findings")
    if not isinstance(document["evidence"], list) or not document["evidence"] or any(
        not isinstance(item, str) or not item.strip() for item in document["evidence"]
    ):
        raise ValueError("Visual review requires evidence references")
    return document


def mechanical_checks(candidate, config):
    geometry = candidate["analysis"]["geometry"]
    mesh = candidate["analysis"]["mesh"]
    rig = candidate["rig"]
    clips = rig["clips"]
    return {
        "topology": not any(geometry[x] for x in ("nonmanifold_edges", "boundary_edges",
                                                  "winding_edges", "degenerate_faces"))
                    and geometry["intersection_pairs"] == 0,
        "geometry_budget": 0 < mesh["triangles"] <= config["target_triangles"],
        "silhouette": min(candidate["analysis"]["silhouette_iou"]) >= config["min_silhouette"],
        "texture": mesh["meshes_without_uv"] == 0
                   and candidate["repair"]["texture_coverage"]["hit_fraction"] >= config["min_coverage"],
        "skinning": not any(rig[x] for x in ("unweighted_vertices", "unnormalized_vertices",
                                             "over_four_influences")),
        "animation": all(x["finite"] and x["max_displacement_height"] > .001
                         and x["max_strain_p95"] <= config["max_strain_p95"] for x in clips.values())
                     and set(clips) == {"Idle", "Walk", "Run"}
                     and set(clips) == set(rig["export_skin"]["animations"])
                     and rig["roundtrip"]["armatures"] == 1
                     and rig["export_skin"]["skins"] == 1 and rig["export_skin"]["weighted"]
                     and rig["export_skin"]["triangles"] == mesh["triangles"],
        "engine": candidate["engine"]["status"] == "pass",
    }


def rank(candidate):
    if candidate["status"] != "evaluated":
        return (-1, -1, -1, -1)
    geometry = candidate["analysis"]["geometry"]
    checks = candidate["checks"]
    return (int(all(checks.values())), sum(checks.values()),
            min(candidate.get("review", {}).get("scores", {"unknown": 0}).values()),
            -sum(geometry[name] for name in ("boundary_edges", "nonmanifold_edges", "degenerate_faces"))
            - (geometry["intersection_pairs"] or 0),
            min(candidate["analysis"]["silhouette_iou"]),
            candidate["repair"]["texture_coverage"]["hit_fraction"])


class CharacterPipeline:
    def __init__(self, workspace, blender=None, godot=None):
        self.workspace = Path(workspace).resolve()
        self.root = self.workspace / "character-jobs"
        self.root.mkdir(parents=True, exist_ok=True)
        self.blender = blender or Blender(os.environ.get("ASSET_BLENDER", "blender"))
        self.godot = godot or os.environ.get("ASSET_GODOT", "godot")
        self.adapter_config = self.workspace / "character-adapters.json"

    def folder(self, job):
        return self.root / str(uuid.UUID(job))

    def status(self, job):
        return read(self.folder(job) / "state.json")

    def save(self, state):
        atomic(self.folder(state["id"]) / "state.json", state)

    def start(self, description, source=None, geometry=None, references=(), options=None,
              landmarks=None, origin="", license=""):
        if not description.strip() or (geometry and not source):
            raise ValueError("Character description required; raw geometry needs a textured source")
        if source and (not origin.strip() or not license.strip()):
            raise ValueError("Provide provenance and license for the existing source")
        config = settings(options or {})
        landmarks = landmarks or {}
        for name, coordinates in landmarks.items():
            if (not isinstance(coordinates, (tuple, list)) or len(coordinates) != 3
                    or any(type(n) not in (float, int) or not math.isfinite(n) for n in coordinates)
                    or not -.5 <= coordinates[0] <= .5
                    or not all(0 <= n <= 1 for n in coordinates[1:])):
                raise ValueError(f"Invalid normalized landmark: {name}")
        job = str(uuid.uuid4())
        folder = self.folder(job)
        folder.mkdir()
        state = {"id": job, "status": "ready", "description": description.strip(), "options": config,
                 "landmarks": landmarks, "sources": [], "candidates": [], "events": [], "best": None,
                 "accepted": None, "no_progress": 0, "seconds": 0, "credits": 0, "references": [],
                 "quality_workflow": recipe_locator()}
        for index, src in enumerate(references):
            src = Path(src).resolve(strict=True)
            extension = src.suffix.lower()
            if extension not in {".png", ".jpg", ".jpeg", ".webp"}:
                raise ValueError("Unsupported reference format")
            target = folder / f"reference-{index}{extension}"
            shutil.copyfile(src, target)
            state["references"].append(str(target))
        if source:
            state["sources"].append(self.snapshot(folder / "source-001", source, geometry, origin, license))
        self.save(state)
        return state

    def snapshot(self, folder, source, geometry, origin, license):
        folder.mkdir(exist_ok=True)
        source = glb(Path(source).resolve(strict=True))
        geometry = glb(Path(geometry).resolve(strict=True)) if geometry else None
        high = folder / "source.glb"
        if source != high:
            shutil.copyfile(source, high)
        raw = None
        if geometry:
            raw = folder / "raw.glb"
            if geometry != raw:
                shutil.copyfile(geometry, raw)
        return {"source": str(high), "geometry": str(raw) if raw else None,
                "sha256": digest(high), "geometry_sha256": digest(raw) if raw else None,
                "origin": origin, "license": license}

    def adapter(self, stage, folder, request, timeout):
        config = read(self.adapter_config) if self.adapter_config.is_file() else {}
        entry = config.get(stage)
        if not entry:
            return None
        argv = entry.get("argv")
        if entry.get("network", False) or entry.get("paid", False) or not argv or not all(
            isinstance(part, str) for part in argv
        ):
            raise ValueError("Character adapters must be trusted, configured local zero-cost commands")
        folder.mkdir(exist_ok=True)
        source, result = folder / f"{stage}-input.json", folder / f"{stage}-output.json"
        atomic(source, request)
        with (folder / f"{stage}-adapter.log").open("w", encoding="utf-8") as log:
            subprocess.run([part.replace("{request}", str(source)).replace("{result}", str(result))
                            for part in argv], cwd=folder, stdout=log, stderr=subprocess.STDOUT,
                           stdin=subprocess.DEVNULL, check=True, timeout=timeout)
        return read(result)

    def stage(self, state, candidate, name, operation, limit):
        remaining = limit - state["seconds"]
        if remaining <= 0:
            raise TimeoutError("Character time budget exhausted")
        attempt = {"stage": name, "status": "running", "started_at": time.time()}
        candidate.setdefault("stages", []).append(attempt)
        self.save(state)
        start = time.monotonic()
        try:
            result = operation(remaining)
            attempt["status"] = "done"
            return result
        except Exception as error:
            attempt.update(status="failed", error=str(error))
            raise
        finally:
            elapsed = time.monotonic() - start
            attempt["seconds"] = elapsed
            state["seconds"] += elapsed
            self.save(state)

    def generate_source(self, state, timeout):
        index = 1 + len(state["sources"])
        folder = self.folder(state["id"]) / f"generated-{len(state['events']):03}"
        folder.mkdir()
        references = state["references"]
        if not references:
            for attempt in range(2):
                result = self.adapter("references", folder, {
                    "description": state["description"], "attempt": attempt + 1,
                    "feedback": state.get("reference_feedback"), "pose": state["options"]["pose"],
                    "requested_views": ["front", "side", "back"], "output_directory": str(folder),
                }, timeout())
                if result is None:
                    raise RuntimeError("Text-to-image requires a configured local references adapter or supplied reference images")
                if result.get("approved") is True and result.get("findings"):
                    files = [Path(folder, name).resolve(strict=True) for name in result["views"]]
                    if files and len(files) == len(set(files)) and all(path.is_relative_to(folder)
                            and path.is_file() and path.stat().st_size > 64
                            and path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"} for path in files):
                        references = state["references"] = [str(path) for path in files]
                        break
                state["reference_feedback"] = str(result.get("findings", "Reference QA rejected"))
            if not references:
                raise RuntimeError("Local reference QA did not approve any reference set")
        providers = choose(configured(self.workspace / "providers.json"), "character", "image",
                           state["options"]["vram_gb"], {}, {})
        providers.sort(key=lambda provider: provider.id != "trellis2-local")
        if not providers:
            raise RuntimeError("No compatible zero-cost local image-to-3D provider")
        provider = providers[(index - 1) % len(providers)]
        if provider.id == "trellis2-local" and "--timeout" not in provider.argv:
            provider = replace(provider, argv=provider.argv + ("--timeout", "{timeout}"))
        brief = folder / "brief.json"
        atomic(brief, {"kind": "character", "description": state["description"],
                       "references": references[:1], "target_triangles": state["options"]["source_triangles"],
                       "archive_raw": True, "notes": "Retain the high-poly source", "criteria": list(CRITERIA)})
        source = folder / "source.glb"
        run_local(provider, brief, source, timeout=timeout())
        raw = next(iter(sorted(folder.glob("raw_shape-*.glb"), reverse=not
                             (folder / "source.trellis-512.log").is_file())), None)
        return self.snapshot(folder, source, raw, provider.id, provider.license) | {"generated": True}

    def strategy_order(self, profile):
        history = self.root / "experience.json"
        statistics = read(history).get(profile, {}) if history.exists() else {}
        def evidence(name):
            entry = statistics.get(name, {})
            return (entry.get("gate_sum", 0) + 2) / (entry.get("runs", 0) + 1)
        return sorted(STRATEGIES, key=evidence, reverse=True)

    def learn(self, state, candidate):
        history = self.root / "experience.json"
        data = read(history) if history.exists() else {}
        profile = self.profile(state)
        group = data.setdefault(profile, {})
        entry = group.setdefault(candidate["strategy"], {"runs": 0, "gate_sum": 0, "seconds": 0})
        entry["runs"] += 1
        entry["gate_sum"] += sum(candidate.get("checks", {}).values())
        entry["seconds"] += sum(stage.get("seconds", 0) for stage in candidate["stages"])
        atomic(history, data)

    def profile(self, state):
        return f"humanoid-{state['options']['pose']}-{state['options']['target_triangles'] // 5000}"

    def evaluate(self, state, source, candidate, limit):
        options = state["options"]
        folder = Path(candidate["directory"])
        stage = lambda name, fn: self.stage(state, candidate, name, fn, limit)
        textured, raw = Path(source["source"]), source["geometry"]
        reference = textured.parent / "reference.json"
        if not reference.is_file():
            stage("source_silhouette", lambda timeout: self.blender.character(
                "reference", raw or textured, textured.parent, {}, timeout=timeout))
        repair = candidate["repair_options"]
        geometry = candidate.get("rebake_geometry") or raw
        candidate["repair"] = stage("geometry_and_texture", lambda timeout: self.blender.repair(
            textured, folder, repair, geometry=geometry, timeout=timeout))
        candidate["analysis"] = stage("diagnostics", lambda timeout: self.blender.character(
            "analyze", folder / "asset.glb", folder, {"reference_silhouette": str(reference)}, timeout=timeout))
        for method in ("distance", "heat", "hybrid", "refined"):
            initial = candidate.get("rig_attempts", {}).get("distance", {})
            heat = candidate.get("rig_attempts", {}).get("heat", {})
            if method == "hybrid" and not (0 < heat.get("unweighted_vertices", 0)
                                           < candidate["analysis"]["mesh"]["vertices"]):
                continue
            if method == "refined" and not initial.get("strain_vertices"):
                continue
            rig_dir = folder / method
            try:
                rig = stage("rig_" + method, lambda timeout: self.blender.character(
                    "rig", folder / "asset.glb", rig_dir,
                    {"method": method, "pose": options["pose"], "landmarks": state["landmarks"],
                     "face_limit": options["target_triangles"] * 2, "render": False}, timeout=timeout))
                candidate.setdefault("rig_attempts", {})[method] = rig
            except (RuntimeError, subprocess.SubprocessError) as error:
                candidate.setdefault("rig_errors", {})[method] = str(error)
        if not candidate.get("rig_attempts"):
            raise RuntimeError("Neither skinning strategy produced a rig")
        def rig_rank(method):
            rig = candidate["rig_attempts"][method]
            return (rig["unweighted_vertices"] + rig["unnormalized_vertices"] + rig["over_four_influences"],
                    -sum(clip["finite"] for clip in rig["clips"].values()),
                    max(clip["max_strain_p95"] for clip in rig["clips"].values()),
                    sum(clip["severely_strained_edges"] for clip in rig["clips"].values()))
        winner = min(candidate["rig_attempts"], key=rig_rank)
        candidate["rig_method"] = winner
        candidate["rig"] = candidate["rig_attempts"][winner]
        rig_dir = folder / winner
        if options["render"]:
            candidate["rig"] = stage("animation_previews", lambda timeout: self.blender.character(
                "rig", folder / "asset.glb", rig_dir,
                {"method": winner, "pose": options["pose"], "landmarks": state["landmarks"],
                 "face_limit": options["target_triangles"] * 2, "render": True}, timeout=timeout))
        candidate["asset"] = str(glb(rig_dir / "character.glb"))
        def engine(timeout):
            try:
                return {"status": "pass", "log": verify(Path(candidate["asset"]), self.godot, min(120, timeout),
                                                         animated=True)}
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
                return {"status": "blocked" if isinstance(error, OSError) else "fail", "log": str(error)}
        candidate["engine"] = stage("game_engine", engine)
        candidate["checks"] = mechanical_checks(candidate, options)
        review = stage("visual_review", lambda timeout: self.adapter("review", folder, {
            "description": state["description"], "criteria": CRITERIA, "references": state["references"],
            "directory": str(folder), "rig_directory": str(rig_dir), "metrics": candidate["checks"],
            "previous_best_directory": state["candidates"][state["best"] - 1]["directory"]
            if state["best"] else None,
        }, timeout)) if options["render"] else None
        if review is not None:
            candidate["review"] = visual_review(review)

    def run(self, job, steps=None):
        if steps is not None and (type(steps) is not int or steps < 1):
            raise ValueError("Steps must be a positive integer")
        with write_lock(self.root / ".writer"):
            state = self.status(job)
            if state["status"] in {"complete", "stopped"}:
                return state
            options = state["options"]
            for candidate in state["candidates"] + state["events"]:
                if candidate["status"] == "running":
                    candidate["status"] = "interrupted"
                    for attempt in candidate["stages"]:
                        if attempt["status"] == "running":
                            attempt["status"] = "interrupted"
                            # Count wall time since the interrupted stage started.
                            elapsed = max(0, time.time() - attempt["started_at"])
                            attempt["seconds"] = elapsed
                            state["seconds"] += elapsed
            state["status"] = "running"
            self.save(state)
            left = options["max_candidates"] if steps is None else steps
            while left > 0 and len(state["candidates"]) < options["max_candidates"]:
                if (state["seconds"] >= options["max_seconds"]
                        or state["no_progress"] >= options["stagnation"]):
                    break
                index = max(0, len(state["sources"]) - 1)
                tried = {c["strategy"] for c in state["candidates"] if c["source_index"] == index}
                plans = [name for name in self.strategy_order(self.profile(state)) if name not in tried]
                previous = state["candidates"][state["best"] - 1] if state["best"] else None
                if (previous and previous["source_index"] == index and "rebake" not in tried
                        and previous["checks"]["silhouette"] and (not previous["checks"]["texture"]
                        or previous.get("review", {}).get("scores", {}).get("textures", 100)
                        < options["review_threshold"])):
                    plans.insert(0, "rebake")
                if (previous and previous["source_index"] == index and "cleanup" not in tried
                        and previous["checks"]["silhouette"] and previous["checks"]["geometry_budget"]
                        and not previous["checks"]["topology"]):
                    plans.insert(0, "cleanup")
                if (previous and previous["strategy"] in {"cleanup", "cleanup-refine"}
                        and previous["source_index"] == index and not previous["checks"]["topology"]):
                    refine = "cleanup-refine" if previous["strategy"] == "cleanup" else "cleanup-final"
                    parent = next((c for c in state["candidates"] if c["number"] < previous["number"]
                                   and c["status"] == "evaluated" and c["source_index"] == index), None)
                    if refine not in tried and parent and previous["analysis"]["geometry"]["intersection_pairs"] < (
                            parent["analysis"]["geometry"]["intersection_pairs"] or 0):
                        plans.insert(0, refine)
                if not state["sources"] or not plans:
                    if state["sources"] and (not state["sources"][0].get("generated")
                            or len(state["sources"]) >= options["max_sources"]):
                        break
                    event = {"stage": "generation", "status": "running", "stages": []}
                    state["events"].append(event)
                    started = time.monotonic()
                    try:
                        source = self.stage(state, event, "generation", lambda remaining: self.generate_source(
                            state, lambda: max(.01, remaining - (time.monotonic() - started))),
                            options["max_seconds"])
                    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                        event.update(status="failed", error=str(error))
                        state["status"] = "blocked"
                        self.save(state)
                        return state
                    event["status"] = "done"
                    state["sources"].append(source)
                    self.save(state)
                    continue
                number = len(state["candidates"]) + 1
                strategy = plans[0]
                folder = self.folder(job) / f"candidate-{number:03}"
                candidate = {"number": number, "strategy": strategy, "source_index": index,
                             "directory": str(folder), "status": "running", "stages": []}
                params = {"target_triangles": options["target_triangles"], "texture_size": options["texture_size"],
                          "capture_diagnostics": True, "normal_map": True, "texture_padding": 5,
                          "normal_strength": .2, "despeckle": True}
                if strategy in {"rebake", "cleanup", "cleanup-refine", "cleanup-final"}:
                    candidate["rebake_geometry"] = str(Path(previous["directory"]) / "asset.glb")
                    params.update(method="rebake" if strategy == "rebake" else "cleanup",
                                  cage_fraction=.012, ray_fraction=.04)
                    if strategy != "rebake":
                        params.update(trim_faces=6, fill_sides=5, local_smooth=3 if strategy == "cleanup" else 6)
                    if strategy == "cleanup-final":
                        params["untangle"] = 3
                else:
                    params.update(STRATEGIES[strategy])
                candidate["repair_options"] = params
                state["candidates"].append(candidate)
                self.save(state)
                try:
                    self.evaluate(state, state["sources"][index], candidate, options["max_seconds"])
                    candidate["status"] = "evaluated"
                except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
                    candidate.update(status="failed", error=str(error))
                if rank(candidate) > (rank(previous) if previous else (-1, -1, -1, -1)):
                    state["best"] = number
                    state["no_progress"] = 0
                else:
                    state["no_progress"] += 1
                self.learn(state, candidate)
                if self.acceptable(state, candidate):
                    state.update(status="complete", accepted=number)
                    self.save(state)
                    return state
                self.save(state)
                left -= 1
            if left == 0 and len(state["candidates"]) < options["max_candidates"] and state["seconds"] < options["max_seconds"]:
                state["status"] = "paused"
            elif any(all(c.get("checks", {}).values()) and c.get("checks") and "review" not in c
                     for c in state["candidates"]):
                state["status"] = "needs_visual_review"
            else:
                state["status"] = "stopped"
                if state["seconds"] >= options["max_seconds"]:
                    state["stop_reason"] = "time_budget"
                elif len(state["candidates"]) >= options["max_candidates"]:
                    state["stop_reason"] = "candidate_budget"
                elif state["no_progress"] >= options["stagnation"]:
                    state["stop_reason"] = "no_progress"
                else:
                    state["stop_reason"] = "strategies_exhausted"
            self.save(state)
            return state

    def acceptable(self, state, candidate):
        return (candidate["status"] == "evaluated" and all(candidate["checks"].values())
                and "review" in candidate and min(candidate["review"]["scores"].values())
                >= state["options"]["review_threshold"])

    def review(self, job, number, document):
        with write_lock(self.root / ".writer"):
            state = self.status(job)
            if state["status"] == "complete" or type(number) is not int or not 1 <= number <= len(state["candidates"]):
                raise ValueError("Review an existing candidate on an open job")
            candidate = state["candidates"][number - 1]
            if candidate["status"] != "evaluated":
                raise ValueError("Only evaluated candidates can be reviewed")
            candidate["review"] = visual_review(document)
            state["best"] = max((c for c in state["candidates"] if c["status"] == "evaluated"),
                                key=rank)["number"]
            if self.acceptable(state, candidate):
                state.update(status="complete", accepted=number)
            elif state["status"] == "needs_visual_review" and all(
                    c.get("review") or not c.get("checks") or not all(c["checks"].values())
                    for c in state["candidates"]):
                state["status"] = "stopped"
            self.save(state)
            return state
