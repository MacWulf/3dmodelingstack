"""Operator-owned configuration. Tool arguments can select IDs, never commands."""

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

from filelock import FileLock

import baseline

from ..orchestrator import atomic
from ..providers import configured

BASE = Path(baseline.__file__).resolve().parent
VERSION = version("3d-asset-orchestrator")
BUILTIN = {
    "generate": "pixelartistry",
    "assemble": "blender-fit",
    "finish": "blender-finish",
    "cloth": "blender-cloth",
    "rig": "unirig",
    "animate": "retarget",
    "split": "coherent",
    "verify": "export-check",
    "physics": "godot-secondary",
    "contacts": "contact-check",
    "joint": "joint-check",
    "detail": "normal-detail",
}
OUTPUT = {
    "generate": "mesh.glb",
    "rig": "rig.glb",
    "animate": "motion.glb",
    "detail": "detail.glb",
    "split": "character.glb",
    "physics": "physics.json",
    "joint": "joint.json",
    "contacts": "contacts.json",
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fingerprint(spec):
    return hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()


def tools(root):
    path = root / "settings.json"
    cfg = read(path) if path.exists() else {}
    blender = shutil.which("blender")
    if os.name == "nt" and not blender:
        folder = (
            Path(os.getenv("ProgramFiles", "C:/Program Files")) / "Blender Foundation"
        )
        blender = next(
            (
                str(p)
                for p in sorted(folder.glob("Blender */blender.exe"), reverse=True)
            ),
            None,
        )
    return {
        "blender": blender or "blender",
        "godot": shutil.which("godot") or "godot",
        "install": str(root.parent / "models" / "character"),
        "distro": "Ubuntu-24.04",
        "unirig": "",
        "physics_projects": {},
        "previews": True,
        **cfg,
    }


def windows_env():
    # Windows PowerShell 5 must discover its own utility modules under PS7 hosts.
    env = os.environ.copy()
    if os.name == "nt":
        env["PSMODULEPATH"] = os.pathsep.join(
            [
                str(
                    Path(os.environ["SystemRoot"])
                    / "System32/WindowsPowerShell/v1.0/Modules"
                ),
                str(Path(os.environ["ProgramFiles"]) / "WindowsPowerShell/Modules"),
            ]
        )
    return env


def gpu():
    try:
        data = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.free",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=5,
            stderr=subprocess.DEVNULL,
        )
        return [
            {"name": name, "total_mib": int(total), "free_mib": int(free)}
            for name, total, free in (line.rsplit(",", 2) for line in data.splitlines())
        ]
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def catalog(root):
    result = {
        name: {"id": name, "stage": stage, "version": VERSION, "builtin": True}
        for stage, name in BUILTIN.items()
    }
    result["blender-humanoid"] = {
        "id": "blender-humanoid",
        "stage": "rig",
        "version": VERSION,
        "builtin": True,
    }
    result["import-part"] = {
        "id": "import-part",
        "stage": "generate",
        "version": VERSION,
        "builtin": True,
    }
    for p in configured(root / "providers.json"):
        if p.manual or "character" not in p.kinds or "image" not in p.modes:
            continue
        if p.id in result:
            raise ValueError("Reserved provider ID: " + p.id)
        result[p.id] = {
            "stage": "generate",
            "id": p.id,
            "argv": list(p.argv),
            "required_paths": list(p.required_paths),
            "min_vram_gb": p.min_vram_gb,
            "license": p.license,
            "version": "providers.json",
        }
    for path in sorted((root / "components").glob("*.json")):
        spec = read(path)
        validate(spec)
        if spec["id"] in result:
            raise ValueError("Duplicate component: " + spec["id"])
        result[spec["id"]] = spec
    return result


def validate(spec):
    if (
        spec.keys()
        - {
            "id",
            "version",
            "stage",
            "argv",
            "required_paths",
            "min_vram_gb",
            "license",
            "network",
            "paid",
        }
        or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,62}", spec.get("id", ""))
        or spec.get("stage") not in OUTPUT
        or not spec.get("version")
        or spec.get("network") is not False
        or spec.get("paid") is not False
        or not isinstance(spec.get("argv"), list)
        or not spec["argv"]
        or not all(isinstance(s, str) and s for s in spec["argv"])
        or not Path(spec["argv"][0]).is_absolute()
        or not all(x in spec["argv"] for x in ("{brief}", "{output}"))
        or not isinstance(spec.get("required_paths", []), list)
        or not all(Path(x).is_absolute() for x in spec.get("required_paths", []))
        or not 0 <= spec.get("min_vram_gb", 0) <= 10000
    ):
        raise ValueError(
            "Invalid local component manifest. See the bundled adapter contract."
        )


def missing(spec, cfg, gpus):
    errors = []
    if "argv" in spec:
        if not spec["argv"] or not shutil.which(spec["argv"][0]):
            errors.append("adapter executable")
        errors.extend(x for x in spec.get("required_paths", []) if not Path(x).exists())
        if spec.get("min_vram_gb", 0) > max(
            [g["total_mib"] / 1024 for g in gpus] or [0]
        ):
            errors.append("required GPU memory")
        return errors
    stage = spec["stage"]
    if spec["id"] == "import-part":
        return []
    if spec["id"] == "blender-humanoid" or stage in ("assemble", "finish", "cloth"):
        return [] if shutil.which(cfg["blender"]) else ["Blender"]
    if stage != "verify" and not shutil.which("powershell.exe"):
        errors.append("Windows PowerShell")
    if stage not in ("verify", "physics", "rig") and not shutil.which(cfg["blender"]):
        errors.append("Blender")
    if stage == "generate":
        install = Path(cfg["install"])
        if not gpus:
            errors.append("NVIDIA GPU")
        for p in (
            "venv/Scripts/python.exe",
            "ComfyUI/main.py",
            "PixelArtistry-Split-Character",
            "PixelArtistry-Animated-Characters",
        ):
            if not (install / p).exists():
                errors.append("character runtime: " + p)
        absent = sum(
            not (install / "ComfyUI/models" / p).is_file()
            for p in read(BASE / "models.json")
        )
        if absent:
            errors.append(f"{absent} model files (run provision character)")
    if stage == "rig" and (
        not shutil.which("wsl.exe") or not cfg["unirig"].startswith("/")
    ):
        errors.append("WSL UniRig installation (run provision unirig)")
    elif stage == "rig":
        try:
            subprocess.run(
                [
                    "wsl.exe",
                    "-d",
                    cfg["distro"],
                    "--",
                    "test",
                    "-x",
                    cfg["unirig"].rstrip("/") + "/.venv/bin/python",
                ],
                capture_output=True,
                check=True,
                timeout=8,
            )
        except (OSError, subprocess.SubprocessError):
            errors.append("WSL distribution or UniRig Python unavailable")
    if stage == "physics":
        if not shutil.which(cfg["godot"]):
            errors.append("Godot")
        if not cfg["physics_projects"]:
            errors.append("trusted Godot review scene in settings.json")
    return errors


def defaults(root):
    path = root / "selection.json"
    return read(path) if path.exists() else {"active": {}, "history": []}


def trellis_folder():
    local = (
        Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
        if os.name == "nt"
        else Path.home() / ".local/share"
    )
    return local / "3d-asset-orchestrator/local-models/trellis2"


def trellis_manifest(folder, resolution):
    from ..adapters import trellis2

    env = folder / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    repo = folder / "ComfyUI"
    return {
        "id": f"trellis-local-{resolution}",
        "stage": "generate",
        "version": VERSION,
        "argv": [
            str(env),
            str(Path(trellis2.__file__).resolve()),
            "--repo",
            str(repo),
            "--brief",
            "{brief}",
            "--output",
            "{output}",
            "--resolution",
            str(resolution),
        ],
        "required_paths": [
            str(repo / "main.py"),
            *[str(repo / "models" / name) for _, name in trellis2.MODEL_FILES],
        ],
        "paid": False,
        "network": False,
        "min_vram_gb": 8,
    }


def doctor(root):
    cfg = tools(root)
    gpus = gpu()
    selected = {**BUILTIN, **defaults(root)["active"]}
    components = []
    for name, spec in catalog(root).items():
        issues = missing(spec, cfg, gpus)
        components.append(
            {
                "id": name,
                "stage": spec["stage"],
                "version": spec["version"],
                "default": selected[spec["stage"]] == name,
                "missing": issues,
            }
        )
    return {
        "stack": VERSION,
        "system": platform.platform(),
        "python": sys.version.split()[0],
        "workspace": str(root),
        "imports": str(root / "imports"),
        "disk_free_gib": shutil.disk_usage(root).free // 2**30,
        "gpu": gpus,
        "tools": {k: shutil.which(cfg[k]) for k in ("blender", "godot")},
        "character_install": cfg["install"],
        "trellis_candidate": str(trellis_folder())
        if (trellis_folder() / "ComfyUI/main.py").is_file()
        else None,
        "trusted_scene_ids": list(cfg["physics_projects"]),
        "setup": {
            "generation": "provision character --python <Python 3.12>",
            "rig": "provision unirig",
            "existing_trellis": "register-trellis --install <runtime>",
            "external": "install-component <manifest.json>",
        },
        "wsl_distro": cfg["distro"],
        "components": components,
        "note": "Presence checks only. Run self-test and a sample before switching. Full character setup may need 100+ GiB.",
    }


def select(root, component=None, trial=None):
    """Switch only after an approved successful step with the exact installed configuration."""
    with FileLock(str(root / "selection.lock"), timeout=5):
        d = defaults(root)
        cat = catalog(root)
        if component == "import-part":
            raise ValueError("Part imports are not a model default")
        if component is None:
            if not d["history"]:
                raise ValueError("No previous selection")
            previous = d["history"].pop()
            for name in previous.values():
                if name not in cat:
                    raise ValueError("Restore component first: " + name)
            d["active"] = previous
        else:
            spec = cat[component]
            if (
                not trial
                or trial["status"] != "complete"
                or trial["settings"] != fingerprint(tools(root))
                or not any(
                    a["component"] == component
                    and a["decision"] == "approve"
                    and a["fingerprint"] == fingerprint(spec)
                    and a["stage"] == spec["stage"]
                    for a in trial["history"]
                )
            ):
                raise ValueError(
                    "First run and review a trial project with this exact component"
                )
            from .flow import export

            export(root, trial["id"])
            issues = missing(spec, tools(root), gpu())
            if issues:
                raise ValueError(str(issues))
            d["history"].append(d["active"].copy())
            d["active"][spec["stage"]] = component
        atomic(root / "selection.json", d)
        return {**BUILTIN, **d["active"]}
