"""Run a real zero-credit character generation through the installed local stack."""

import argparse
import json
from pathlib import Path
import shutil
import sys
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from stack3d.blender import Blender
from stack3d.orchestrator import Orchestrator

from stack3d.platform.catalog import tools

DESCRIPTION = "Reconstruct the full character from the supplied image. Target about 3500 triangles before UV and PBR texture baking."
CRITERIA = [
    "Reference silhouette",
    "Surface detail and texture fidelity",
    "Complete geometry",
]


def run(reference, workspace, blender=None, no_decimation=False):
    if not reference.is_file():
        raise FileNotFoundError(reference)
    orch = Orchestrator(
        workspace, Blender(executable=blender or tools(workspace)["blender"])
    )
    # Unique import avoids overwriting existing user assets.
    filename = f"character-{uuid.uuid4().hex[:8]}{reference.suffix.lower()}"
    shutil.copyfile(reference, orch.root / "imports" / filename)
    description = (
        DESCRIPTION
        if not no_decimation
        else DESCRIPTION.replace(
            "Target about 3500 triangles before UV and PBR texture baking.",
            "Diagnostic run: preserve original generated geometry; no decimation.",
        )
    )
    draft = orch.create(
        description,
        "character",
        [filename],
        CRITERIA,
        threshold=80,
        max_versions=5,
        lod_ratios=[] if no_decimation else [0.6, 0.3],
        vram_gb=10,
        target_triangles=0 if no_decimation else 3500,
    )
    job = draft["id"]
    orch.approve(job)
    if "trellis2-local" not in orch.providers(job):
        raise RuntimeError(
            "TRELLIS.2 not eligible. Verify providers.json and installed model files."
        )
    print(
        f"JOB: {job}\nGenerating on local GPU; this may take several minutes.",
        flush=True,
    )
    state = orch.generate(job, provider="trellis2-local")
    if state.get("blocked"):
        raise RuntimeError(state["blocked"])
    version = state["versions"][-1]
    folder = Path(version["folder"])
    print(f"STATUS: {state['status']}\nOUTPUT: {folder}", flush=True)
    for raw in sorted(folder.glob("raw_shape-*.glb")):
        print(f"RAW SHAPE: {raw}", flush=True)
    if version["status"] != "review":
        print(version.get("error", "Generation failed"), file=sys.stderr)
        if (folder / "source.glb").exists():
            print(
                f"Local model produced GLB: {folder / 'source.glb'}; downstream Blender processing failed.",
                file=sys.stderr,
            )
        return 1
    print(json.dumps(version["technical"]["roundtrip"], indent=2))
    print(
        "PASS: Real local generation and Blender processing. Visual review still pending."
    )
    print(
        "Review: front.png, back.png, side.png, threequarter.png. Model: asset.glb.",
        flush=True,
    )
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "reference",
        type=Path,
        nargs="?",
        default=ROOT / "examples" / "fixtures" / "character-reference.jpg",
    )
    parser.add_argument("--workspace", type=Path, default=ROOT / "workspace")
    parser.add_argument(
        "--blender", help="Optional absolute path to Blender executable"
    )
    parser.add_argument(
        "--no-decimation",
        action="store_true",
        help="Preserve raw geometry and skip all polygon reduction, including LODs",
    )
    args = parser.parse_args()
    raise SystemExit(
        run(
            args.reference.resolve(),
            args.workspace.resolve(),
            args.blender,
            args.no_decimation,
        )
    )


if __name__ == "__main__":
    main()
