"""Opt-in native CLI/MCP end-to-end. Builds procedural test inputs in a temp workspace."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from datetime import timedelta

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]


async def run():
    scratch = ROOT / "workspace"
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="native-character-", dir=scratch) as temp:
        workspace = Path(temp)
        imports = workspace / "imports"
        blender = os.environ.get("ASSET_BLENDER", "blender")
        result = subprocess.run([blender, "-b", "--factory-startup", "--python-exit-code", "1",
                                 "--python", str(ROOT / "tests/create_humanoid_fixtures.py"), "--", str(imports)],
                                text=True, capture_output=True)
        assert not result.returncode, result.stdout + result.stderr
        config = StdioServerParameters(command=sys.executable, args=["-m", "stack3d.server"],
                                       cwd=str(ROOT), env={**os.environ, "ASSET_WORKSPACE": str(workspace)})
        async with stdio_client(config) as (receiver, sender):
            async with ClientSession(receiver, sender, read_timeout_seconds=timedelta(seconds=240)) as session:
                await session.initialize()
                async def call(name, kwargs):
                    response = await session.call_tool(name, kwargs)
                    assert not response.isError, (name, response.content)
                    return response.structuredContent or json.loads(response.content[0].text)
                for shape in ("mechanic", "courier"):
                    state = await call("create_character_job", {
                        "description": f"Original humanoid {shape}, A pose", "source": f"{shape}/source.glb",
                        "references": [f"{shape}/front.png"], "origin": "procedural QA fixture",
                        "license": "project fixture", "options": {"target_triangles": 6500,
                            "texture_size": 512, "max_candidates": 1, "max_seconds": 200,
                            "render": True}})
                    job = state["id"]
                    result = await call("run_character_job", {"job": job, "steps": 1})
                    if result["status"] != "needs_visual_review":
                        for log in workspace.glob("character-jobs/*/**/*.log"):
                            print(log.name, log.read_text(encoding="utf-8", errors="replace")[-1200:])
                        raise AssertionError(result)
                    candidate = result["candidates"][0]
                    assert all(candidate["checks"].values()), candidate["checks"]
                    assert "GODOT_BONES=19" in candidate["engine"]["log"], candidate["engine"]
                    for view in ("geometry-mask", "normal", "run-1"):
                        preview = await session.call_tool("get_character_preview", {
                            "job": job, "candidate": 1, "view": view})
                        assert not preview.isError and any(item.type == "image" for item in preview.content)
                    assert Path(candidate["asset"]).exists()
                    assert result["accepted"] is None
                    print(f"PASS: {shape}, MCP to Blender and Godot, visual evidence retained")


if __name__ == "__main__":
    asyncio.run(run())
