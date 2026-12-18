"""CLI for the same character jobs exposed over MCP."""
import argparse
import json
from pathlib import Path

from .blender import Blender
from .character_pipeline import CharacterPipeline


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    parser.add_argument("--blender")
    parser.add_argument("--godot")
    commands = parser.add_subparsers(dest="action", required=True)
    start = commands.add_parser("start")
    start.add_argument("description")
    start.add_argument("--source", type=Path)
    start.add_argument("--geometry", type=Path)
    start.add_argument("--reference", type=Path, action="append", default=[])
    start.add_argument("--origin", default="")
    start.add_argument("--license", default="")
    start.add_argument("--options", type=Path)
    start.add_argument("--landmarks", type=Path)
    start.add_argument("--run", action="store_true")
    native = commands.add_parser("stage")
    native.add_argument("name", choices=("reference", "analyze", "repair", "rig"))
    native.add_argument("source", type=Path)
    native.add_argument("output", type=Path)
    native.add_argument("--geometry", type=Path)
    native.add_argument("--options", type=Path)
    for action in ("run", "status", "review"):
        command = commands.add_parser(action)
        command.add_argument("job")
        if action == "run":
            command.add_argument("--steps", type=int)
        if action == "review":
            command.add_argument("candidate", type=int)
            command.add_argument("report", type=Path)
    args = parser.parse_args()
    pipeline = CharacterPipeline(args.workspace, Blender(args.blender) if args.blender else None, args.godot)
    if args.action == "stage":
        if args.output.exists():
            raise FileExistsError("Use a new directory for the stage result")
        options = json.loads(args.options.read_text(encoding="utf-8-sig")) if args.options else {}
        if args.name == "repair":
            state = pipeline.blender.repair(args.source.resolve(), args.output.resolve(), options,
                                            args.geometry.resolve() if args.geometry else None)
        else:
            if args.name == "rig":
                options = {"method": "distance", "pose": "A", "face_limit": 30000} | options
            state = pipeline.blender.character(args.name, args.source.resolve(), args.output.resolve(), options)
    elif args.action == "start":
        state = pipeline.start(args.description, args.source, args.geometry, args.reference,
                               json.loads(args.options.read_text(encoding="utf-8-sig")) if args.options else None,
                               json.loads(args.landmarks.read_text(encoding="utf-8-sig")) if args.landmarks else None,
                               args.origin, args.license)
        if args.run:
            state = pipeline.run(state["id"])
    elif args.action == "run":
        state = pipeline.run(args.job, args.steps)
    elif args.action == "review":
        state = pipeline.review(args.job, args.candidate, json.loads(args.report.read_text(encoding="utf-8-sig")))
    else:
        state = pipeline.status(args.job)
    print(json.dumps(state, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
