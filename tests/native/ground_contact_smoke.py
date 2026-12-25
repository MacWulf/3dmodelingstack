"""Native contact stress test; creates only disposable procedural geometry."""

import json
from pathlib import Path
import subprocess
import tempfile
import sys
from stack3d.blender import find_blender
from stack3d.platform.stages import Stage

ROOT = Path(__file__).resolve().parents[2]


def run():
    blender = sys.argv[1] if len(sys.argv) > 1 else find_blender()

    def call(script, *args):
        subprocess.run(
            [
                blender,
                "-b",
                "--factory-startup",
                "--disable-autoexec",
                "--threads",
                "4",
                "--python-exit-code",
                "1",
                "--python",
                str(script),
                "--",
                *map(str, args),
            ],
            check=True,
            timeout=240,
        )

    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        call(ROOT / "tests/native/create_ground_fixtures.py", folder)
        for kind in ("insect", "bird"):
            src = folder / f"fixture-{kind}.glb"
            out = folder / kind
            out.mkdir()
            stage = Stage(
                folder, out, {"source": "animated", "file": src, "history": []},
                "ground", {"ground": json.loads(src.with_suffix(".json").read_text())},
                {"blender": blender},
                lambda cmd: subprocess.run(cmd, check=True, timeout=240),
            )
            files = stage.ground()
            assert json.loads(files["deformation"].read_text())["samples"] == 33
            result = json.loads(files["ground"].read_text())
            assert result["status"] == "review", result
            row = result["attempts"][-1]
            assert row["reimport"]["pass"] and row["reimport"]["support_samples"] > 0
            assert row["metrics"]["before"]["whole_mesh_worst_penetration_pct"] > 0.3
            # The airborne stage retains height; correction is not unconditional snapping.
            if kind == "bird":
                assert row["metrics"]["after"]["swing_max_height_pct"] > 30
            print("PASS", kind, row["reimport"])
        # A second short window lies between base-rate keys. Do not lose it
        # merely because another foot already has valid support samples.
        spec = src.with_suffix(".json")
        cfg = json.loads(spec.read_text())
        foot = next(iter(cfg["chains"]))
        cfg["support_windows"][foot] = [[1.625, 1.75], [2.019, 2.023]]
        spec.write_text(json.dumps(cfg))
        out = folder / "short-window"
        call(ROOT / "src/stack3d/engines/blender/correct-ground-contact.py", src, spec, out)
        result = json.loads((out / "report.json").read_text())
        assert "skipped" in result["attempts"][0] and result["status"] == "review", result
        print("PASS short support window", result["attempts"][-1]["factor"])
        # The imported scene uses 24 fps. A 30 fps source label between
        # its frames must be represented at its exact half-frame boundary.
        cfg["source_fps"] = 30
        cfg["sample_factors"] = [2]
        cfg["support_windows"][foot] = [[1.75, 2.25], [2.35, 2.45]]
        spec.write_text(json.dumps(cfg))
        out = folder / "source-rate"
        call(ROOT / "src/stack3d/engines/blender/correct-ground-contact.py", src, spec, out)
        result = json.loads((out / "report.json").read_text())
        row = result["attempts"][-1]
        assert result["status"] == "review" and row["metrics"]["frames"] == 151, result
        assert row["reimport"]["duration_delta_s"] < 1e-5
        print("PASS source cadence", row["metrics"]["sample_rate"])


if __name__ == "__main__":
    run()
