"""Opt-in native test: python tests/native/native_smoke.py (Blender, Godot, MCP needed)."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT=Path(__file__).resolve().parents[2]
async def run():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        imports=root/"imports"
        imports.mkdir()
        if len(sys.argv) > 1:
            (root / "settings.json").write_text(json.dumps({"godot": str(Path(sys.argv[1]).resolve())}), encoding="utf-8")
        subprocess.run(["blender","-b","--factory-startup","--python-exit-code","1","--python",
                         str(ROOT/"tests/native/create_fixture.py"),"--",str(imports/"beacon.glb")],
                       check=True,capture_output=True)
        args=StdioServerParameters(command=sys.executable,args=["-m","stack3d.server"],
                                  cwd=str(ROOT),env={**os.environ,"ASSET_WORKSPACE":str(root)})
        async with stdio_client(args) as (read,write):
            async with ClientSession(read,write) as s:
                await s.initialize()
                async def call(name, kwargs):
                    r=await s.call_tool(name,kwargs)
                    assert not r.isError, (name,r.content)
                    return r.structuredContent if r.structuredContent is not None else json.loads(r.content[0].text)
                draft=await call("create_asset",{"description":"Sci-fi beacon","kind":"environment",
                    "criteria":["silhouette","material contrast"],"lod_ratios":[.5,.2],
                    "technical_limits":{"triangles":{"max":50000}}})
                job=draft["id"]
                await call("approve_asset",{"job":job})
                state=await call("generate_version",{"job":job,"source":"beacon.glb"})
                if state["status"] != "review":
                    log=Path(state["versions"][-1]["folder"])/"blender.log"
                    print(log.read_text(encoding="utf-8",errors="replace")[-4000:] if log.exists() else state)
                assert state["status"]=="review",state
                v=state["versions"][0]; t=v["technical"]
                assert all(v["checks"].values()) and t["source"]["triangles"]==t["roundtrip"]["triangles"]
                assert len(t["lods"])==2 and all((Path(v["folder"])/p).exists() for p in t["lods"])
                assert all(0 < m["triangles"] < t["roundtrip"]["triangles"] for m in t["lod_metrics"].values()),t["lod_metrics"]
                # Actual reopen, not just output-file existence.
                subprocess.run(["blender","-b",str(Path(v["folder"])/"asset.blend"),
                    "--disable-autoexec","--python-exit-code","1","--python-expr",
                    "import bpy;assert any(o.type=='MESH' for o in bpy.data.objects)"],check=True,capture_output=True)
                for view in t["render_views"]:
                    image=await s.call_tool("get_preview",{"job":job,"version":1,"view":view.removesuffix(".png")})
                    assert not image.isError and any(x.type=="image" for x in image.content)
                route=await call("recommend_tools", {"goal":"godot"})
                assert not route["missing"], route
                godot=await call("verify_godot_import",{"job":job,"version":1})
                assert godot["status"]=="pass",godot
                # This checks protocol/state transitions, NOT aesthetic quality.
                result=await call("submit_review",{"job":job,"scores":{"silhouette":90,"material contrast":90},
                    "findings":"Synthetic test scores for protocol-only test; manual review separately."})
                assert result["status"]=="complete"
                print("PASS: stdio MCP -> Blender generation/import/render/GLB roundtrip/LOD -> blend reopen -> Godot import -> review state")
                print("Metrics:", t["roundtrip"], "LOD triangles:",[m["triangles"] for m in t["lod_metrics"].values()])
                subprocess.run(["blender","-b","--factory-startup","--python-exit-code","1","--python",
                                str(ROOT/"tests/native/create_rig_fixture.py"),"--",str(imports/"rig.glb")],
                               check=True,capture_output=True)
                rig=await call("create_asset",{"description":"Animated block fixture","kind":"character",
                    "criteria":["shape"],"technical_limits":{"bones":{"min":1}}})
                await call("approve_asset",{"job":rig["id"]})
                state=await call("generate_version",{"job":rig["id"],"source":"rig.glb"})
                assert state["status"]=="review",state
                metrics=state["versions"][0]["technical"]["roundtrip"]
                assert metrics["armatures"]>=1 and metrics["bones"]>=1 and metrics["animations"],metrics
                print("PASS: existing rig and animation survive GLB roundtrip:",metrics)
if __name__=="__main__":asyncio.run(run())
