from pathlib import Path
import json
import subprocess
import math
import os
import shutil

SCRIPT = Path(__file__).parent / "engines/blender/blender_worker.py"


def find_blender(workspace=None):
    """Honor explicit workspace executables and recheck the auto-detection default."""
    if workspace is not None:
        settings = Path(workspace) / "settings.json"
        if settings.is_file():
            configured = json.loads(settings.read_text(encoding="utf-8-sig")).get(
                "blender"
            )
            if configured and configured != "blender":
                return configured
    return shutil.which("blender") or _windows_blender() or "blender"


def _windows_blender():
    if os.name != "nt":
        return None
    for key in ("ProgramFiles", "ProgramFiles(x86)"):
        root = os.getenv(key, "C:/Program Files" if key == "ProgramFiles" else "")
        if root:
            directory = Path(root) / "Blender Foundation"
            candidates = (
                p for p in directory.glob("Blender */blender.exe") if p.is_file()
            )
            latest = max(candidates, default=None)
            if latest:
                return str(latest)
    return None


class Blender:
    def __init__(self, executable="blender", timeout=600):
        self.executable, self.timeout = executable, timeout

    def process(self, source, output_dir, options):
        output_dir.mkdir(parents=True, exist_ok=True)
        request = output_dir / "blender-request.json"
        request.write_text(
            json.dumps({"input": str(source), "output": str(output_dir), **options}),
            encoding="utf-8",
        )
        proc = subprocess.run(
            [
                self.executable,
                "-b",
                "--factory-startup",
                "--disable-autoexec",
                "--python-exit-code",
                "1",
                "--python",
                str(SCRIPT),
                "--",
                str(request),
            ],
            capture_output=True,
            text=True,
            timeout=self.timeout,
            stdin=subprocess.DEVNULL,
        )
        (output_dir / "blender.log").write_text(
            proc.stdout + proc.stderr, encoding="utf-8"
        )
        if proc.returncode:
            raise RuntimeError(
                f"Blender failed ({proc.returncode}); see {output_dir / 'blender.log'}"
            )
        return json.loads((output_dir / "technical.json").read_text(encoding="utf-8"))

    def repair(self, source, output_dir, options, geometry=None):
        """Generate a separate static repair candidate. No automatic acceptance."""
        from .adapters.pixelartistry.budget_policy import BODY_REPAIR_TARGET, MAX_TRIANGLES
        settings = {
            "method": "solid_remesh",
            "target_triangles": BODY_REPAIR_TARGET,
            "depth": 8,
            "voxel_fraction": 0.0035,
            "texture_size": 1024,
            "cage_fraction": 0.025,
            "ray_fraction": 0.07,
        }
        if set(options) - set(settings):
            raise ValueError("Unknown repair option")
        settings.update(options)
        if settings["method"] not in {"solid_remesh", "voxel_remesh", "solid_voxel", "decimate"}:
            raise ValueError("Unknown repair strategy")
        for key, lo, hi in (
            ("target_triangles", 100, MAX_TRIANGLES),
            ("depth", 6, 9),
            ("texture_size", 256, 2048),
        ):
            if type(settings[key]) is not int or not lo <= settings[key] <= hi:
                raise ValueError(f"Invalid {key}")
        for key, lo, hi in (
            ("voxel_fraction", 0.001, 0.03),
            ("cage_fraction", 0.001, 0.1),
            ("ray_fraction", 0.005, 0.2),
        ):
            if (
                type(settings[key]) not in (int, float)
                or not math.isfinite(settings[key])
                or not lo <= settings[key] <= hi
            ):
                raise ValueError(f"Invalid {key}")
        if settings["ray_fraction"] < settings["cage_fraction"]:
            raise ValueError("Ray distance must be at least cage extrusion")
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        request = output_dir / "repair-request.json"
        request.write_text(
            json.dumps(
                {
                    "input": str(source),
                    "geometry": str(geometry) if geometry else None,
                    "output": str(output_dir),
                    **settings,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        proc = subprocess.run(
            [
                self.executable,
                "-b",
                "--factory-startup",
                "--disable-autoexec",
                "--python-exit-code",
                "1",
                "--python",
                str(SCRIPT.with_name("repair_worker.py")),
                "--",
                str(request),
            ],
            capture_output=True,
            text=True,
            timeout=max(self.timeout, 1200),
            stdin=subprocess.DEVNULL,
        )
        (output_dir / "repair.log").write_text(
            proc.stdout + proc.stderr, encoding="utf-8"
        )
        if proc.returncode:
            raise RuntimeError(
                f"Blender repair failed ({proc.returncode}); see {output_dir / 'repair.log'}"
            )
        return json.loads((output_dir / "technical.json").read_text(encoding="utf-8"))
