"""Opt-in real CLI and stdio MCP smoke using Blender 4.x."""
import asyncio
from datetime import timedelta
import json
import os
from pathlib import Path
import subprocess
import shutil
import sys
import tempfile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
BLENDER = os.environ.get("ASSET_BLENDER", "blender")


def request(tag, signal):
    names = {"portrait": "visor", "robot": "inspection panel", "case": "handle"}
    label = names[tag]
    return {"brief": {"description": tag, "usage": "Real-time asset with configurable parts", "observations": [
        {"id": "attachment", "label": label, "signals": [signal], "confidence": "observed",
         "evidence": "Known fixture design calls for an independently replaceable component.",
         "attachment": "Attach over the front face in common scene coordinates."}]},
        "baseline": tag + "-control.glb", "assets": {"base": {"glb": tag + "-base.glb"},
        "attachment": {"glb": tag + "-part.glb", "transform": {
            "translation": {"portrait": [0, -.77, .35], "robot": [0, -.42, .12], "case": [0, -.54, .12]}[tag]}}}}


def check(state):
    assert state["status"] == "needs_review", (state, (Path(state["folder"]) / "blender.log").read_text()[-2500:])
    assert state["selected"] == state["baseline"], state
    assert state["comparison"]["exported_meshes_by_part"] == {"base": 1, "attachment": 1}, state
    assert Path(state["candidate"]).stat().st_size > 20
    assert len(list(Path(state["folder"]).glob("*.png"))) == 8


def payload_json(response):
    return response.structuredContent or json.loads(response.content[0].text)


async def run():
    scratch = ROOT / "workspace"
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="decompose-smoke-", dir=scratch) as name:
        work = Path(name)
        subprocess.run([BLENDER, "-b", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1",
                        "-P", str(ROOT / "tests/create_decomposition_fixtures.py"), "--", str(work / "imports")],
                       check=True, stdout=subprocess.DEVNULL)
        # Exercise the provider subprocess without spending credits or claiming model inference.
        shutil.copyfile(ROOT / "examples/fixtures/librarian-reference.jpg", work / "imports" / "provider-fixture.jpg")
        adapter = work / "fixture_adapter.py"
        adapter.write_text("import json, shutil, sys\n"
            "brief=json.load(open(sys.argv[1]))\n"
            "assert len(brief['references']) == 1 and brief['kind'] == 'prop'\n"
            "shutil.copyfile(sys.argv[3], sys.argv[2])\n", encoding="utf-8")
        (work / "providers.json").write_text(json.dumps([{"id": "test-provider", "kinds": ["prop"],
            "modes": ["image"], "argv": [sys.executable, str(adapter), "{brief}", "{output}",
                str(work / "imports" / "robot-part.glb")]}]), encoding="utf-8")
        req = work / "request.json"
        req.write_text(json.dumps(request("portrait", "removable")), encoding="utf-8")
        raw = subprocess.check_output([sys.executable, "-m", "stack3d.decomposition_cli",
             "--workspace", str(work), "run", str(req), "--blender", BLENDER], cwd=ROOT, text=True)
        check(json.loads(raw))
        print("PASS portrait: real CLI + Blender GLB round-trip + eight matching renders", flush=True)
        cfg = StdioServerParameters(command=sys.executable, args=["-m", "stack3d.server"], cwd=str(ROOT),
              env={**os.environ, "ASSET_WORKSPACE": str(work), "ASSET_BLENDER": BLENDER, "HOME": str(work / "test-home"), "LOCALAPPDATA": str(work / "test-home")})
        async with stdio_client(cfg) as (rx, tx):
            async with ClientSession(rx, tx, read_timeout_seconds=timedelta(seconds=150)) as session:
                await session.initialize()
                async def call(tool, values):
                    result = await session.call_tool(tool, values)
                    assert not result.isError, (tool, result.content)
                    return result

                for tag, signal in [("robot", "independent_motion"), ("case", "removable")]:
                    payload = request(tag, signal)
                    if tag == "robot":
                        transform = payload["assets"]["attachment"]["transform"]
                        payload["assets"]["attachment"] = {"references": ["provider-fixture.jpg"],
                            "description": "Fixture robot inspection panel", "transform": transform}
                        payload["provider"] = "test-provider"
                    plan = payload_json(await call("plan_asset_breakdown", {"brief": payload["brief"]}))
                    assert plan["parts"][0]["decision"] == "separate"
                    state = payload_json(await call("assemble_asset_parts", payload))
                    check(state)
                    if tag == "robot":
                        assert state["provider"] == "test-provider" and Path(state["folder"], "attachment-generated.glb").is_file()
                    image = await call("get_decomposition_preview", {"run_id": state["run_id"], "variant": "candidate",
                                       "view": "side"})
                    assert any(x.type == "image" for x in image.content)
                    # Verify both branches of the review gate with test-owned evidence, not live model judgments.
                    for yes in (False, True):
                        evidence = {"improves_quality": yes, "joins_ok": True, "usage_preserved": True,
                                    "views": ["front", "threequarter"], "findings": "Native smoke gate fixture"}
                        r = payload_json(await call("review_asset_breakdown", {"run_id": state["run_id"], "review": evidence}))
                        assert r["selected"] == state["candidate" if yes else "baseline"], r
                    print(f"PASS {tag}: real MCP stdio + Blender + preview + control/candidate review gates", flush=True)


if __name__ == "__main__":
    asyncio.run(run())
