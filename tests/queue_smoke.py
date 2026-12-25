"""Run a real detached scheduler through stdio disconnect. Review decisions are fixtures."""

import asyncio
import json
import os
import subprocess
import shutil
import sys
import tempfile
import time
from contextlib import asynccontextmanager
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from stack3d.platform import cli, flow
from stack3d.platform.queue import store
from stack3d.storage import atomic


@asynccontextmanager
async def connect(root):
    args = StdioServerParameters(
        command=sys.executable,
        args=["-I", "-m", "stack3d.server"],
        env={**os.environ, "ASSET_WORKSPACE": str(root)},
    )
    async with stdio_client(args) as channels, ClientSession(*channels) as client:
        await client.initialize()

        async def call(tool, **kw):
            result = await client.call_tool(tool, kw)
            assert not result.isError, (tool, result.content)
            return result.structuredContent or json.loads(result.content[0].text)

        yield call


async def main(root):
    cli.init(root)
    atomic(
        root / "settings.json", {"previews": False, "blender": shutil.which("blender")}
    )
    texture = """
import bpy,sys
for m in bpy.data.materials:
    if m.use_nodes:
        node=m.node_tree.nodes.new('ShaderNodeTexImage')
        node.image=bpy.data.images.new('swatch',width=8,height=8)
        node.image.generated_color=m.diffuse_color
        node.image.pack()
        m.node_tree.links.new(node.outputs['Color'],m.node_tree.nodes['Principled BSDF'].inputs['Base Color'])
bpy.ops.export_scene.gltf(filepath=sys.argv[-1],export_apply=True)
"""
    await asyncio.to_thread(
        subprocess.run,
        [
            "blender",
            "-b",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "--python",
            str(Path(__file__).parent / "native/create_fixture.py"),
            "--python-expr",
            texture,
            "--",
            str(root / "imports/beacon.glb"),
        ],
        check=True,
        capture_output=True,
    )
    start = time.monotonic()
    async with connect(root) as call:
        job = (
            await call(
                "create_project",
                brief="Verify beacon",
                source_file="beacon.glb",
                source="mesh",
                target="mesh",
                extras=["finish"],
            )
        )["id"]
        await call("approve_project", job=job)
        await call("queue_create", name="main")
        region = {
            "object": "Base",
            "name": "Matte base",
            "bounds": [[-1, -1, -1], [1, 1, 1]],
            "roughness": 0.8,
            "metallic": 0.2,
        }
        await call(
            "queue_plan",
            name="main",
            job=job,
            inputs={"0": {"finish": {"materials": [region]}}},
        )
        await call("queue_resume", name="main")
    for _ in range(120):
        if flow.load(root, job)["status"] == "failed":
            raise AssertionError(
                (flow.folder(root, job) / "v001/worker.log").read_text()[-2200:]
            )
        if flow.load(root, job)["status"] == "review":
            break
        await asyncio.sleep(0.25)
    else:
        raise AssertionError((store.status(root), flow.load(root, job)))
    async with connect(root) as call:
        cursor = 0
        for expected in ["review", "failed", "review", "done"]:
            for _ in range(30):
                events = await call("queue_wait", name="main", after=cursor, timeout=1)
                cursor = events["cursor"]
                print(events, flush=True)
                if any(
                    e["action"] == expected
                    and (expected != "done" or e["task"].endswith(":2"))
                    for e in events["events"]
                ):
                    break
            else:
                raise AssertionError(store.status(root))
            if expected == "review":
                n = len(flow.load(root, job)["history"])
                await call(
                    "get_evidence",
                    job=job,
                    key="metrics",
                    attempt=n,
                )
                await call(
                    "review_step",
                    job=job,
                    attempt=n,
                    decision="revise" if n == 1 else "approve",
                    findings="Synthetic rejection and approval for scheduler test",
                )
            if expected == "failed":
                await call("queue_retry", name="main", task=job + ":0")
        history = flow.load(root, job)["history"]
        assert len(history) == 3 and history[-1]["automatic_report"]
        assert history[-1]["stage"] == "verify"
        assert (await call("export_project", job=job))["asset"]
    print("PASS disconnect, rejection, retry, export", time.monotonic() - start)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        try:
            asyncio.run(main(root))
        finally:
            from stack3d.platform.queue import plan

            if (root / "queues.sqlite3").exists():
                plan.edit(root, "main", "abort")
                for _ in range(100):
                    if not store.status(root)["scheduler_recent"]:
                        break
                    time.sleep(0.1)
                time.sleep(0.5)
            error = root / "scheduler-error.log"
            if error.exists():
                print(error.read_text())
