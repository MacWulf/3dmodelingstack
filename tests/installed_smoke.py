"""Check the generated per-machine plugin through its actual launch command."""

import asyncio
import json
import sys
import tempfile
import zipfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main(home):
    with zipfile.ZipFile(home / "stack3d-plugin.zip") as z:
        cfg = json.loads(z.read("mcp.json"))["mcpServers"]["stack3d"]
        skills = {
            Path(name).parent.name
            for name in z.namelist()
            if name.endswith("/SKILL.md")
        }
        assert len(skills) == 10 and "part-assembly" in skills
    with tempfile.TemporaryDirectory() as tmp:
        params = StdioServerParameters(
            command=cfg["command"], args=cfg["args"], cwd=tmp
        )
        async with stdio_client(params) as channels, ClientSession(*channels) as client:
            await client.initialize()
            tools = {t.name for t in (await client.list_tools()).tools}
            assert {
                "get_status",
                "queue_plan",
                "queue_resume",
                "queue_wait",
                "queue_abort",
                "queue_repair",
                "recommend_tools",
                "motion_capture",
                "inspect_reference",
                "plan_components",
                "measure_geometry",
                "preview_glb",
                "score_candidate",
                "revisit_part",
                "create_project",
                "create_asset",
                "compare_components",
                "export_project",
            } <= tools
            created = await client.call_tool("queue_create", {"name":"installed"})
            assert not created.isError and json.loads(created.content[0].text)["mode"] == "paused"
            caps = await client.call_tool("get_capabilities", {})
            info = caps.structuredContent or json.loads(caps.content[0].text)
            assert not caps.isError and info["remesh"]["selected"] == "cumesh"
            assert info["motion_capture"]["automatic_download"] is False
            assert not (home / "workspace/models/motion").exists()
            assert info["remesh"]["body_triangle_budget"] == 19000
            assert info["remesh"]["per_step_inputs"] == ["triangle_budget", "max_triangle_budget"]
            assert info["part_repair"]["queue"] == "queue_repair"
            assert info["multiview"]["input"] == "views"
            plan = await client.call_tool("plan_workflow", {"source":"image", "target":"animated", "parts":["head"], "quality":"high"})
            assert not plan.isError
            body = next(s for s in plan.structuredContent["result"] if s["stage"] == "generate")
            head = next(s for s in plan.structuredContent["result"] if s["stage"] == "part")
            assert (body["triangles"], body["max_triangle_budget"]) == (19000,19000)
            assert (head["triangles"], head["max_triangle_budget"]) == (4500,19000)
            for topic in ("character-guide", "baseline", "secondary-physics-guide", "low-poly-guide", "motion-design-guide", "motion-capture-guide", "ground", "fit"):
                response = await client.call_tool("get_guidance", {"topic": topic})
                assert not response.isError and response.content[0].text, topic
            for name in skills:
                response = await client.call_tool("get_guidance", {"topic": name})
                assert not response.isError and name in response.content[0].text, (name, response.content[0].text[:300])
            plan = await client.call_tool(
                "plan_workflow",
                {
                    "source": "mesh",
                    "target": "animated",
                    "parts": ["glasses", "hand"],
                    "extras": ["finish"],
                    "overrides": {"rig": "blender-humanoid"},
                },
            )
            assert not plan.isError
            assert [x["stage"] for x in plan.structuredContent["result"]] == [
                "part",
                "part",
                "assemble",
                "finish",
                "rig",
                "animate",
                "verify",
            ]
            response = await client.call_tool("check_environment", {})
            assert not response.isError
            info = response.structuredContent or json.loads(response.content[0].text)
            assert Path(info["workspace"]) == home / "workspace"
            print(
                f"PASS: installed plugin, {len(tools)} tools and {len(skills)} skills outside checkout"
            )


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1]).resolve()))
