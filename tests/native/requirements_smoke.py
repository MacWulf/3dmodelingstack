"""End-to-end MCP exercise with actual Blender measurements and GLB export gates."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from stack3d.blender import blender_command, find_blender
from stack3d.platform import cli


async def run(root):
    cli.init(root)
    blender = find_blender()
    (root / "settings.json").write_text(json.dumps({"blender": blender, "previews": False}), encoding="utf-8")
    subprocess.run(blender_command(blender, Path(__file__).with_name("requirements_fixture.py"),
                                   root / "imports", threads=4), check=True)
    params = StdioServerParameters(command=sys.executable, args=["-I", "-m", "stack3d.server"],
                                  env={**os.environ, "ASSET_WORKSPACE": str(root)})
    async with stdio_client(params) as channels, ClientSession(*channels) as client:
        await client.initialize()

        async def call(tool, expect_error=False, **args):
            result = await client.call_tool(tool, args)
            assert result.isError == expect_error, (tool, result.content)
            if expect_error:
                return
            return result.structuredContent or json.loads(result.content[0].text)

        cap = await call("describe_capabilities")
        assert "symmetry" in cap["project_requirements"]["properties"]
        requirements = {"max_triangles": 12,
                        "texture": {"required_maps": ["base_color"], "min_size_px": 16},
                        "symmetry": {"axis": "X", "plane_offset": 0, "max_distance_ratio": .005, "min_coverage": .98},
                        "rig": {"required": True}, "animation": {"required_clips": ["Turn"]}}
        for name, expected in (("symmetric", "passed"), ("asymmetric", "failed")):
            job = (await call("create_project", brief="Native synthetic contract", source_file=name+".glb",
                              source="animated", target="animated", requirements=requirements))["id"]
            await call("approve_project", job=job)
            status = await call("run_next_step", job=job)
            for _ in range(120):
                if status["status"] != "running":
                    break
                await asyncio.sleep(.5)
                status = await call("get_status", job=job)
            assert status["status"] == "review", status
            report = status["requirements_report"]
            print(name, json.dumps(report), flush=True)
            assert report["status"] == expected, report
            assert len(report["checks"]) == 5
            assert {row["id"]: row["status"] for row in report["checks"] if row["id"] != "symmetry"} == {
                key: "passed" for key in ("max_triangles", "texture", "rig", "animation")}
            await call("review_step", expect_error=expected != "passed", job=job, attempt=1,
                       decision="approve", findings="Synthetic fixture, not artistic approval")
            result = await call("export_project", expect_error=expected != "passed", job=job)
            if result:
                assert Path(result["asset"]).exists()
        print("PASS: actual output requirements gate over installed MCP", flush=True)


if __name__ == "__main__":
    work = tempfile.TemporaryDirectory()
    try:
        asyncio.run(run(Path(work.name).resolve()))
    finally:
        # Windows worker shutdown can lag its committed review state briefly.
        # Retry disposable fixture cleanup, but never hide persistent locks.
        for retry in range(10):
            try:
                work.cleanup()
                break
            except PermissionError:
                if retry == 9:
                    raise
                time.sleep(.5)
