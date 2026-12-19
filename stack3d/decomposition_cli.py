"""CLI for the generic asset-decomposition stages exposed over MCP."""
import argparse
import json
from pathlib import Path

from .decomposition import IMAGES, infer_observations, local_input, plan_breakdown, run_decomposition, select_decomposition


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=Path("workspace"))
    commands = parser.add_subparsers(dest="action", required=True)
    plan = commands.add_parser("plan")
    plan.add_argument("brief", type=Path)
    observe = commands.add_parser("observe")
    observe.add_argument("description")
    observe.add_argument("usage")
    observe.add_argument("references", nargs="+")
    observe.add_argument("--model", required=True)
    observe.add_argument("--port", type=int, default=11434)
    run = commands.add_parser("run")
    run.add_argument("request", type=Path)
    run.add_argument("--blender", default="blender")
    review = commands.add_parser("review")
    review.add_argument("run_id")
    review.add_argument("evidence", type=Path)
    args = parser.parse_args()
    if args.action == "plan":
        result = plan_breakdown(load(args.brief))
    elif args.action == "observe":
        paths = [local_input(args.workspace, p, IMAGES) for p in args.references]
        result = infer_observations(args.description, args.usage, paths, args.model, args.port)
    elif args.action == "run":
        result = run_decomposition(args.workspace, **load(args.request), blender=args.blender)
    else:
        result = select_decomposition(args.workspace, args.run_id, load(args.evidence))
    print(json.dumps(result, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
