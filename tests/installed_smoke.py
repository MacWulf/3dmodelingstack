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
        assert len(skills) == 9
    with tempfile.TemporaryDirectory() as tmp:
        params = StdioServerParameters(
            command=cfg["command"], args=cfg["args"], cwd=tmp
        )
        async with stdio_client(params) as channels, ClientSession(*channels) as client:
            await client.initialize()
            tools = {t.name for t in (await client.list_tools()).tools}
            assert {
                "get_status",
                "create_project",
                "create_asset",
                "compare_components",
                "export_project",
            } <= tools
            for name in skills:
                response = await client.call_tool("get_guidance", {"topic": name})
                assert not response.isError and name in response.content[0].text
            response = await client.call_tool("check_environment", {})
            assert not response.isError
            info = response.structuredContent or json.loads(response.content[0].text)
            assert Path(info["workspace"]) == home / "workspace"
            print(
                f"PASS: installed plugin, {len(tools)} tools and {len(skills)} skills outside checkout"
            )


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1]).resolve()))
