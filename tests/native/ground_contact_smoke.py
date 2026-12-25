"""Native contact stress test; creates only disposable procedural geometry."""

import json
from pathlib import Path
import subprocess
import tempfile
import sys
from stack3d.blender import find_blender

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
            call(
                ROOT / "src/stack3d/engines/blender/correct-ground-contact.py",
                src,
                src.with_suffix(".json"),
                out,
            )
            result = json.loads((out / "report.json").read_text())
            assert result["status"] == "review", result
            row = result["attempts"][-1]
            assert row["reimport"]["pass"] and row["reimport"]["support_samples"] > 0
            assert row["metrics"]["before"]["whole_mesh_worst_penetration_pct"] > 0.3
            # The airborne stage retains height; correction is not unconditional snapping.
            if kind == "bird":
                assert row["metrics"]["after"]["swing_max_height_pct"] > 30
            print("PASS", kind, row["reimport"])


if __name__ == "__main__":
    run()
