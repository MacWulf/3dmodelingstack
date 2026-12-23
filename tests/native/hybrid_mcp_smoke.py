"""Exercise the installed stdio plugin, real Windows worker and offline Three.js viewer.

Use a disposable installed home; no model downloads or personal inputs are needed.
"""
import asyncio
import json
import shutil
import subprocess
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from playwright.async_api import async_playwright


async def run(home, archive, chromium, blender):
    root = home / "workspace"
    if any((root / "projects").iterdir()) or any((root / "imports").iterdir()):
        raise ValueError("Use a disposable, freshly installed workspace")
    shutil.copyfile(archive, root / "three-0.180.0.tgz")
    (root / "settings.json").write_text(json.dumps({"blender": str(blender), "previews": False}), encoding="utf-8")
    subprocess.run([str(blender), "-b", "--factory-startup", "--disable-autoexec",
                    "--python-exit-code", "1", "--python", str(Path(__file__).with_name("parts_smoke.py")),
                    "--", str(root / "imports")], check=True)
    config = json.loads((home / "plugin/mcp.json").read_text())["mcpServers"]["stack3d"]
    params = StdioServerParameters(command=config["command"], args=config["args"], cwd=str(home))
    async with stdio_client(params) as channels, ClientSession(*channels) as client:
        await client.initialize()

        async def call(name, **args):
            result = await client.call_tool(name, args)
            assert not result.isError, (name, result.content)
            if result.structuredContent is not None:
                return result.structuredContent
            if len(result.content) == 1 and result.content[0].type == "text":
                return json.loads(result.content[0].text)
            return result.content

        capabilities = await call("get_capabilities")
        print("Installed version:", capabilities["version"], flush=True)
        observations = [
            {"kind": "hand", "label": "hands", "detailed": True, "covered_seam": True,
             "count": 2, "evidence": "Synthetic mirrored cuffs"},
            {"kind": "glasses", "label": "frames", "regular": True, "evidence": "Synthetic frame"},
            {"kind": "button", "label": "buttons", "regular": True, "count": 3,
             "evidence": "Repeated discs along placket"},
        ]
        route = await call("plan_components", source_file="body.glb", observations=observations,
                           target="animated", prefer={"ornaments": []})
        assert not route["missing"], route["missing"]
        assert [d["selected"] for d in route["decisions"] if d["stage"] == "ornaments"] == ["three-fit"]
        job = (await call("create_project", brief="Synthetic assembly contract", **route["arguments"]))["id"]
        print("Project:", job, flush=True)
        await call("approve_project", job=job)

        async def step(stage, expected_status="review", **inputs):
            status = await call("run_next_step", job=job, inputs=inputs)
            for _ in range(150):
                if status["status"] != "running":
                    break
                await asyncio.sleep(2)
                status = await call("get_status", job=job)
            assert status["status"] == expected_status, status
            attempt = status["last_attempt"]
            assert attempt["stage"] == stage, attempt
            print("Completed", stage, attempt["attempt"], flush=True)
            return attempt

        async def review(attempt, decision="approve"):
            return await call("review_step", job=job, attempt=attempt["attempt"], decision=decision,
                              findings="Synthetic numerical contract; not an artistic acceptance")

        await review(await step("part", file="hand.glb"))
        status = await call("get_status", job=job)
        fit = status["templates"]["fit"]
        del fit["placements"]["glasses"]
        await review(await step("assemble", fit=fit))
        measurement = await call("measure_geometry", job=job)
        assert any(c.type == "image" for c in measurement), measurement
        assert any(c.type == "text" and "body" in c.text for c in measurement), measurement
        status = await call("get_status", job=job)
        assert "recipe_schema" in status
        recipes = status["templates"]["ornaments"]
        recipes[0]["host"] = "body"
        recipes[0]["bone"] = "head"  # Deliberate typo; recover at rig, not by regenerating geometry.
        first = await step("ornaments", ornaments=recipes)
        first_recipe = await call("get_evidence", job=job, key="recipes", attempt=first["attempt"])
        await review(first, "revise")
        recipes[1]["width"] *= 0.8
        second = await step("ornaments", ornaments=recipes)
        second_recipe = await call("get_evidence", job=job, key="recipes", attempt=second["attempt"])
        assert first_recipe != second_recipe
        report = await call("get_evidence", job=job, key="ornaments", attempt=second["attempt"])
        assert len(report["objects"]) == 4 and report["rigid"]["fit_frames_01"] == "head"
        assert all(o["triangle_pairs"] == 0 for n, o in report["objects"].items() if "buttons" in n)
        await review(second)
        failed = await step("rig", expected_status="failed")
        assert "Unknown carrier" in Path(failed["log"]).read_text(encoding="utf-8", errors="replace")
        corrected = await step("rig", humanoid={"rigid": {"fit_frames_01": "Head"}})
        effective = await call("get_evidence", job=job, key="attachment_bindings", attempt=corrected["attempt"])
        assert effective["rigid"]["fit_frames_01"] == "Head"
        await review(corrected)
        animation = await step("animate")
        motion = await call("get_evidence", job=job, key="deformation", attempt=animation["attempt"])
        assert motion["samples"] == 33
        for name in report["rigid"]:
            obj = motion["meshes"][name]
            assert obj["carrier"] == effective["rigid"][name]
            assert obj["peak_bone_drift"] < 1e-5 and not obj["unweighted"] and obj["max_stretch"] < 1.01, obj
        await review(animation)
        verification = await step("verify")
        final = await call("get_evidence", job=job, key="verify", attempt=verification["attempt"])
        assert final["animations"] and final["skinned_primitives"] >= 5
        assert (await review(verification))["status"] == "complete"
        export = await call("export_project", job=job)
        assert Path(export["asset"]).is_file() and Path(export["assembly_scene"]).is_file()
        preview = await call("preview_glb", job=job)
        assert preview["clips"] > 0
        print("Verified triangles:", final["triangles"], "animations:", final["animations"], flush=True)

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path=str(chromium), args=["--enable-unsafe-swiftshader"])
        page = await browser.new_page(offline=True, viewport={"width": 800, "height": 800})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(Path(preview["html"]).as_uri())
        status = page.locator("#status")
        await status.filter(has_text="triangles").wait_for()
        await page.locator("#play").click()
        assert await page.locator("#play").inner_text() == "Play"
        await page.locator("#wire").click()
        assert await page.locator("#wire").get_attribute("aria-pressed") == "true"
        await page.locator("#wire").click()
        await page.locator("#reset").click()
        assert not errors, errors
        await page.screenshot(path=str(home / "hybrid-mcp-preview.png"))
        await browser.close()
    print("PASS: installed MCP hybrid pipeline, real workers, revision, attachment motion, export and offline viewer", flush=True)


if __name__ == "__main__":
    asyncio.run(run(*(Path(p).resolve() for p in sys.argv[1:])))
