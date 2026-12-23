"""Optional MCP + offline browser test. Pass a provisioned archive and Chromium executable."""

import asyncio
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from mcp.shared.memory import create_connected_server_and_client_session
from playwright.async_api import async_playwright

from stack3d import server
from stack3d.platform import cli, three
from stack3d.platform.catalog import BASE


async def run(root, archive, chromium):
    cli.init(root)
    shutil.copyfile(archive, root / three.ARCHIVE)
    source = root / "imports/fixture.glb"
    await asyncio.to_thread(
        subprocess.run,
        [
            "blender",
            "-b",
            "--factory-startup",
            "--disable-autoexec",
            "--python-exit-code",
            "1",
            "--python",
            BASE / "diagnostics/make_coherent_fixture.py",
            "--",
            source,
        ],
        check=True,
    )
    async with create_connected_server_and_client_session(server.build(root)) as client:

        async def call(name, **args):
            result = await client.call_tool(name, args)
            assert not result.isError, result.content
            return result.structuredContent or json.loads(result.content[0].text)

        route = await call("recommend_tools", goal="preview", source_file=source.name)
        assert not route["missing"]
        result = await call(route["tools"][0], **route["arguments"])
        assert result["clips"] > 0
        existing = await call(
            "recommend_tools", goal="animated", source_file=source.name
        )
        assert [s["stage"] for s in existing["steps"]] == ["verify"]

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            executable_path=chromium, args=["--enable-unsafe-swiftshader"]
        )
        page = await browser.new_page(
            offline=True, viewport={"width": 640, "height": 480}
        )
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(Path(result["html"]).as_uri())
        await page.locator("#status").filter(has_text="triangles").wait_for()
        assert (await page.locator("#status").inner_text()).startswith("12 triangles")
        await page.locator("#play").click()
        assert await page.locator("#play").inner_text() == "Play"
        await page.locator("#wire").click()
        assert await page.locator("#wire").get_attribute("aria-pressed") == "true"
        await page.locator("#reset").click()
        assert not errors, errors
        print(
            "PASS: offline Three.js MCP preview",
            await page.locator("#status").inner_text(),
        )
        await browser.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        asyncio.run(run(Path(tmp).resolve(), *sys.argv[1:]))
