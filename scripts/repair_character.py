"""Generate one static low-poly repair candidate from existing GLB files."""

import argparse
import json
import os
from pathlib import Path
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from stack3d.blender import Blender, find_blender


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path, help="Textured high-resolution GLB")
    p.add_argument("--geometry", type=Path, help="Optional aligned raw geometry GLB")
    p.add_argument("--target", type=int, default=15000)
    p.add_argument(
        "--method",
        choices=("solid_remesh", "voxel_remesh", "decimate"),
        default="solid_remesh",
    )
    p.add_argument("--depth", type=int, default=8)
    p.add_argument("--texture-size", type=int, default=1024)
    p.add_argument("--output", type=Path)
    p.add_argument(
        "--workspace",
        type=Path,
        default=Path(os.environ.get("ASSET_WORKSPACE", ROOT / "workspace")),
    )
    p.add_argument("--blender", help="Override the workspace Blender executable")
    a = p.parse_args()
    source = a.source.resolve(strict=True)
    geometry = a.geometry.resolve(strict=True) if a.geometry else None
    out = (a.output or a.workspace / "repairs" / str(uuid.uuid4())).resolve()
    if out.exists():
        raise FileExistsError(
            "Choose a new output directory to retain earlier candidates"
        )
    print(f"OUTPUT: {out}", flush=True)
    result = Blender(executable=a.blender or find_blender(a.workspace)).repair(
        source,
        out,
        {
            "target_triangles": a.target,
            "method": a.method,
            "depth": a.depth,
            "texture_size": a.texture_size,
        },
        geometry=geometry,
    )
    print(json.dumps(result, indent=2))
    print("Candidate created. Visual QA required; no acceptance claimed.")


if __name__ == "__main__":
    main()
