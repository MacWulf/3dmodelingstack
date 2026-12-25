"""Regression for the source-ground versus neutral-rest coordinate conversion."""

import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import numpy as np
from stack3d.blender import find_blender

ROOT = Path(__file__).resolve().parents[2]


def run():
    blender = sys.argv[1] if len(sys.argv) > 1 else find_blender()

    def call(script, *args, check=True):
        return subprocess.run(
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
            check=check,
            timeout=120,
        )

    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        call(ROOT / "tests/native/create_ground_fixtures.py", folder)
        # Reuse a synthetic two-leg rig as a numerical test only, not a human motion benchmark.
        raw = (folder / "fixture-bird.glb").read_bytes()
        n, k = struct.unpack_from("<I4s", raw, 12)
        assert k == b"JSON"
        doc = json.loads(raw[20 : 20 + n])
        doc.pop("animations")
        js = json.dumps(doc, separators=(",", ":")).encode()
        js += b" " * (-len(js) % 4)
        rest = raw[20 + n :]
        rig = folder / "static.glb"
        rig.write_bytes(
            struct.pack("<4sII", b"glTF", 2, 20 + len(js) + len(rest))
            + struct.pack("<I4s", len(js), b"JSON")
            + js
            + rest
        )
        names = ["Hips", "LeftToeBase", "RightToeBase"] + [
            f"Joint{i}" for i in range(27)
        ]
        neutral = np.zeros((30, 3))
        neutral[1:3, 1] = -1
        joints = np.repeat(neutral[None], 2, axis=0)
        joints[:, :, 1] += 1
        rotations = np.tile(np.eye(3), (2, 30, 1, 1))
        np.savez(
            folder / "source.npz",
            names=names,
            neutral_joints=neutral,
            posed_joints=joints,
            global_rot_mats=rotations,
            fps=30,
        )
        mapping = folder / "map.json"
        mapping.write_text(json.dumps({"map": {"Root": "Hips"}}), encoding="utf-8")
        clip = folder / "clip.json"
        call(
            ROOT / "src/stack3d/engines/blender/soma-motion-to-clip.py",
            rig,
            folder / "source.npz",
            mapping,
            clip,
        )
        data = json.loads(clip.read_text())
        assert len(data["frames"]) == 2 and all(
            abs(f["pelvis_displacement_by_height"][2]) < 1e-6 for f in data["frames"]
        ), data
        companion = clip.with_suffix(".bone-map.json")
        clip.unlink()
        companion.write_text("protected")
        proc = call(ROOT / "src/stack3d/engines/blender/soma-motion-to-clip.py",
                    rig, folder / "source.npz", mapping, clip, check=False)
        assert proc.returncode and not clip.exists() and companion.read_text() == "protected"
        print("PASS: source absolute hip height is not counted twice")


if __name__ == "__main__":
    run()
