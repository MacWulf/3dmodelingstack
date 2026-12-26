"""Built-in stage handlers. Only registered handlers can be dispatched."""

from dataclasses import dataclass
from pathlib import Path
from collections.abc import Callable
import sys
import shutil
import subprocess
from ..blender import blender_command
from ..quality.animation import check_clip
from ..quality.appearance import verify_appearance
from ..quality.glb_data import BinaryGLB
from ..quality.requirements import evaluate as evaluate_requirements
from ..quality.symmetry_spec import METHOD
from ..storage import atomic, digest, read
from .catalog import BASE
from .flow import incoming
from .evidence import current_asset, latest
from .requirements import state_contract


@dataclass(frozen=True)
class Stage:
    root: Path
    path: Path
    state: dict
    stage: str
    inputs: dict
    cfg: dict
    run: Callable

    @property
    def attempt(self):
        return self.state["history"][-1]

    @property
    def part_name(self):
        return self.attempt["part"]

    def spec(self, name):
        target = self.path / (name + ".json")
        atomic(target, self.inputs[name])
        return target

    def invoke(self, action, *args):
        self.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "RemoteSigned",
                "-File",
                BASE / "launchers/run-character.ps1",
                "-Stage",
                action,
                "-Install",
                self.cfg["install"],
                "-RunDirectory",
                self.path,
                "-Blender",
                self.cfg["blender"],
                "-Godot",
                self.cfg["godot"],
                "-Label",
                "asset",
                "-RemeshBackend",
                self.cfg.get("remesh_backend", "cumesh"),
                "-WTiVoCPULimit",
                self.cfg.get("wtivo_cpu_limit", 8),
                *args,
            ]
        )

    def blender(self, script, *args):
        self.run(
            blender_command(self.cfg["blender"], BASE / "engines/blender" / script, *args)
        )

    def cloth(self):
        self.blender(
            "cloth.py", current_asset(self.state), self.spec("cloth"), self.path
        )
        return {
            "cloth_scene": self.path / "cloth.blend",
            "simulation": self.path / "simulation.json",
        }

    def isolate(self):
        row = self.inputs["isolation"]
        if not row.get("prompt", "").strip() or not row.get("join", "").strip():
            raise ValueError("Describe identity and seam cover or attachment")
        design = self.state.get("components") or {}
        for decision in design.get("decisions", []):
            if decision["part"] == self.part_name:
                row = {**row, "prompt": row["prompt"] + " Isolate the " + decision["label"] + "."}
        for recipe in design.get("recipes", []):
            row = {**row, "prompt": row["prompt"] + " Remove " + recipe["label"] + " and restore the surface beneath it."}
        if self.part_name == "head" and any(
            step.get("part") == "glasses" for step in self.state["plan"]
        ):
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
        atomic(self.path / "isolation.json", {self.part_name: row})
        self.invoke(
            "generate",
            "-Image",
            self.state["file"],
            "-SplitSpec",
            self.path / "isolation.json",
            "-OnlyPart",
            self.part_name,
        )
        return {
            "crop_" + self.part_name: one(
                self.path / "asset-qwen/output/split_parts",
                self.part_name + "_*.png",
            ),
            "isolation_" + self.part_name: self.path / "isolation.json",
        }

    def budget_args(self):
        return ["-TriangleBudget", self.attempt["triangles"], "-MaxTriangleBudget", self.attempt["max_triangle_budget"]] if "max_triangle_budget" in self.attempt else []

    def part(self):
        if self.attempt["component"] == "import-part":
            file = incoming(self.root, self.inputs["file"], {".glb"})
            shutil.copyfile(file, self.path / "piece.glb")
            return {"piece": self.path / "piece.glb"}
        out = self.path / "asset-qwen/output/split_parts"
        out.mkdir(parents=True)
        shutil.copyfile(
            latest(self.state, "crop_" + self.part_name),
            out / (self.part_name + "_00001.png"),
        )
        q = self.attempt["quality"]
        self.invoke(
            "generate",
            "-Image",
            self.state["file"],
            "-SplitSpec",
            latest(self.state, "isolation_" + self.part_name),
            "-ApprovedSplit",
            "-OnlyPart",
            self.part_name,
            "-Profile",
            q["profile"],
            "-Quality",
            q["name"],
            "-Variation",
            self.attempt["variation"],
            *self.budget_args(),
        )
        return {
            "piece": one(
                self.path / "asset-08/output/3d",
                "asset_" + self.part_name + "_final_*.glb",
            ),
            "remesh": one(self.path / "asset-08", "*/remesh.json"),
        }

    def assemble(self):
        pieces = {
            a["part"]: a["files"]["piece"]
            for a in self.state["history"]
            if a["stage"] == "part" and a["decision"] == "approve"
        }
        fit = self.inputs["fit"]
        if set(fit["placements"]) != set(pieces) or set(fit) - {
            "placements",
            "body_cuts",
            "midline_x",
        }:
            raise ValueError(
                "Fit exactly the reviewed parts without filename overrides"
            )
        atomic(
            self.path / "sources.json", {"body": current_asset(self.state), **pieces}
        )
        self.blender("fit.py", self.spec("fit"), self.path / "sources.json")
        return {
            "asset": self.path / "asset-fitted.glb",
            "fit": self.path / "fit.json",
            "alignment": self.path / "alignment.json",
        }

    def ornaments(self):
        from .ornaments import build
        return build(self, current_asset(self.state))

    def finish(self):
        atomic(
            self.path / "controls.json",
            self.inputs["finish"]
            if self.stage == "finish"
            else self.inputs.get("humanoid", {}),
        )
        attachment_bindings = None
        if self.stage == "rig" and latest(self.state, "ornaments"):
            controls = read(self.path / "controls.json")
            attachments = read(Path(latest(self.state, "ornaments")))["rigid"]
            # A reviewed rig retry may correct a carrier without changing the approved mesh.
            controls["rigid"] = {**attachments, **controls.get("rigid", {})}
            atomic(self.path / "controls.json", controls)
            attachment_bindings = self.path / "attachment-bindings.json"
            atomic(attachment_bindings, {"rigid": {name: controls["rigid"][name] for name in attachments}})
        self.blender("refine.py", current_asset(self.state), self.path, self.stage)
        files = {
            "asset": self.path / "result.glb",
            "metrics": self.path / "metrics.json",
        }
        if self.stage == "rig":
            files["mapping"] = self.path / "mapping.json"
        if attachment_bindings is not None:
            files["attachment_bindings"] = attachment_bindings
        return files

    def prepare(self):
        split = self.inputs["split"]
        requested = [
            step["part"] for step in self.state["plan"] if step["stage"] == "part"
        ]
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
        recipes = (self.state.get("components") or {}).get("recipes", [])
        if recipes:
            strip = ", ".join(r["label"] for r in recipes)
            for section in split.values():
                section["prompt"] += f" Remove {strip}. Restore the unobstructed surfaces behind them."
        atomic(self.path / "split.json", split)
        self.invoke(
            "generate",
            "-Image",
            self.state["file"],
            "-SplitSpec",
            self.path / "split.json",
        )
        out = self.path / "asset-qwen/output/split_parts"
        return {
            "split": self.path / "split.json",
            "body": one(out, "body_*.png"),
            **({"head_crop": one(out, "head_*.png")} if "head" in split else {}),
        }

    def generate(self):
        out = self.path / "asset-qwen/output/split_parts"
        out.mkdir(parents=True)
        shutil.copyfile(latest(self.state, "body"), out / "body_00001.png")
        self.invoke(
            "generate",
            "-Image",
            self.state["file"],
            "-SplitSpec",
            latest(self.state, "split"),
            "-ApprovedSplit",
            "-Profile",
            self.attempt["quality"]["profile"],
            "-Quality",
            self.attempt["quality"]["name"],
            "-Variation",
            self.attempt["variation"],
            *self.budget_args(),
        )
        return {
            "asset": one(self.path / "asset-08/output/3d", "asset_body_final_*.glb"),
            "remesh": one(self.path / "asset-08", "*/remesh.json"),
        }

    def rig(self):
        extra = (
            ["-ReviewSkeleton"]
            if self.stage == "skeleton"
            else [
                "-EditedSkeleton",
                incoming(self.root, self.inputs["edited"], {".fbx"})
                if "edited" in self.inputs
                else latest(self.state, "skeleton"),
            ]
        )
        self.invoke(
            "rig",
            "-Source",
            current_asset(self.state),
            "-UniRigHome",
            self.cfg["unirig"],
            *extra,
        )
        return (
            {"skeleton": self.path / "unirig/01-predicted-skeleton.fbx"}
            if self.stage == "skeleton"
            else {"asset": self.path / "unirig/03-unirig-native.glb"}
        )

    def animate(self):
        motion = (
            self.spec("motion")
            if "motion" in self.inputs
            else BASE / "resources/templates/quaternius-walk-in-place.json"
        )
        if "expressions" in self.inputs:
            atomic(
                self.path / "clip.json",
                {**read(motion), "expressions": self.inputs["expressions"]},
            )
            motion = self.path / "clip.json"
        out = self.path / "motion.glb"
        mapping = (
            self.spec("bone_map")
            if "bone_map" in self.inputs
            else latest(self.state, "mapping")
        )
        if out.exists():
            raise FileExistsError(out)
        self.blender("retarget.py", current_asset(self.state), motion, mapping, out)
        candidate = BinaryGLB(out)
        clip = read(motion)
        audit = self.path / "animation.json"
        atomic(audit, {
            "appearance": verify_appearance(current_asset(self.state), candidate),
            "channels": check_clip(candidate, read(Path(mapping))["map"], clip.get("expressions", []), clip["fps"]),
        })
        fit = latest(self.state, "attachment_bindings") or latest(self.state, "ornaments")
        self.blender("check_motion.py", out, self.path / "deformation.json", *([fit] if fit else []))
        return {"asset": out, "deformation": self.path / "deformation.json", "animation": audit}

    def split(self):
        for filename in ("character.glb", "head.glb", "seam.json"):
            target = self.path / "coherent" / filename
            if target.exists():
                raise FileExistsError(target)
        self.blender(
            "split_coherent.py",
            current_asset(self.state),
            self.spec("plane"),
            self.path / "coherent",
        )
        return {
            "asset": self.path / "coherent/character.glb",
            "head": self.path / "coherent/head.glb",
            "seam": self.path / "coherent/seam.json",
        }

    def detail(self):
        out = self.path / "detail.glb"
        self.invoke(
            "normal-detail",
            "-Source",
            current_asset(self.state),
            "-DenseSource",
            incoming(self.root, self.inputs["dense"], {".glb"}),
            "-RayDistance",
            float(self.inputs["ray_distance"]),
            "-Candidate",
            out,
        )
        return {"asset": out}

    def ground(self):
        output = self.path / "contact"
        self.run(blender_command(
            self.cfg["blender"], BASE / "engines/blender/correct-ground-contact.py",
            current_asset(self.state), self.spec("ground"), output, threads=4,
        ))
        report = output / "report.json"
        result = read(report)
        if result.get("status") != "review" or not result.get("candidate"):
            raise ValueError("Ground correction failed geometric QA; inspect contact/report.json and revise support timing")
        candidate = Path(result["candidate"]).resolve(strict=True)
        if not candidate.is_relative_to(output.resolve()):
            raise ValueError("Invalid ground correction output")
        result["appearance"] = verify_appearance(current_asset(self.state), BinaryGLB(candidate))
        atomic(report, result)
        deformation = self.path / "deformation.json"
        self.blender("check_motion.py", candidate, deformation)
        return {"asset": candidate, "ground": report, "deformation": deformation}

    def joint(self):
        report = self.path / "report.json"
        self.invoke(
            "joint-check" if self.stage == "joint" else "contacts",
            "-Source",
            current_asset(self.state),
            "-JointSpec" if self.stage == "joint" else "-ContactSpec",
            self.spec(self.stage),
            "-ReviewEvidence",
            report,
        )
        return {self.stage: report}

    def physics(self):
        project = self.cfg["physics_projects"][self.inputs["scene"]]
        if digest(Path(project["asset"])) != digest(Path(current_asset(self.state))):
            raise ValueError(
                "Update the trusted review project's asset to match the reviewed GLB"
            )
        report = self.path / "physics.json"
        self.invoke(
            "secondary-physics",
            "-PhysicsProject",
            project["project"],
            "-PhysicsScene",
            project["scene"],
            "-PhysicsHz",
            int(self.inputs.get("hz", 60)),
            "-ReviewEvidence",
            report,
        )
        return {"physics": report}

    def _requirement_measurements(self, asset, requirements):
        symmetry = requirements.get("symmetry")
        measured = None
        if symmetry:
            spec = self.path / "symmetry-spec.json"
            evidence = self.path / "symmetry-measurement.json"
            atomic(spec, symmetry)
            try:
                self.blender("measure_symmetry.py", asset, spec, evidence)
                measured = read(evidence)
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                measured = {"method": METHOD, "status": "unverified",
                            "spec": symmetry, "reason": str(exc)[:500]}
        return evaluate_requirements(asset, requirements, measured)

    def verify(self):
        report = self.path / "verify.json"
        requirements = state_contract(self.state)
        asset = Path(current_asset(self.state))
        asset_sha = digest(asset) if requirements else None
        flags = []
        if self.state["target"] == "rigged":
            flags = ["--rigged"]
        if self.state["target"] == "animated":
            preserve = latest(self.state, "before_split")
            flags = ["--animated"] + (
                ["--preserve-from", preserve, "--godot", self.cfg["godot"], "--strict-tangents"]
                if preserve
                else ["--new-clip"]
            )
        self.run(
            [
                sys.executable,
                BASE / "quality/verify-glb.py",
                asset,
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
        if requirements:
            result = read(report)
            result["requirements"] = self._requirement_measurements(asset, requirements)
            if result["requirements"]["asset_sha256"] != asset_sha or digest(asset) != asset_sha:
                raise ValueError("Asset changed during project requirement verification")
            atomic(report, result)
        return {"verify": report}

    def execute(self):
        state_contract(self.state)
        handler = HANDLERS.get(self.stage)
        if self.stage == "rig" and self.attempt["component"] == "blender-humanoid":
            handler = Stage.finish
        if handler is None:
            raise ValueError("Unsupported stage")
        return handler(self)


HANDLERS = {
    "ornaments": Stage.ornaments,
    "cloth": Stage.cloth,
    "isolate": Stage.isolate,
    "part": Stage.part,
    "assemble": Stage.assemble,
    "finish": Stage.finish,
    "prepare": Stage.prepare,
    "generate": Stage.generate,
    "rig": Stage.rig,
    "animate": Stage.animate,
    "split": Stage.split,
    "detail": Stage.detail,
    "joint": Stage.joint,
    "physics": Stage.physics,
    "verify": Stage.verify,
    "contacts": Stage.joint,
    "ground": Stage.ground,
    "skeleton": Stage.rig,
}


def one(directory, pattern):
    found = list(directory.glob(pattern))
    if len(found) != 1:
        raise RuntimeError("Expected exactly one output " + pattern)
    return found[0]
