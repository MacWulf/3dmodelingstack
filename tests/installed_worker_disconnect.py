import asyncio
import json
import sys
import tempfile
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from test_platform import fixture

from stack3d.orchestrator import atomic
from stack3d.platform import cli, dispatch


@asynccontextmanager
async def connect(home, cwd):
    with zipfile.ZipFile(home / "stack3d-plugin.zip") as archive:
        cfg = json.loads(archive.read("mcp.json"))["mcpServers"]["stack3d"]
    params = StdioServerParameters(command=cfg["command"], args=cfg["args"], cwd=cwd)
    async with stdio_client(params) as channels, ClientSession(*channels) as client:
        await client.initialize()

        async def call(name, **kwargs):
            result = await client.call_tool(name, kwargs)
            assert not result.isError, result.content
            return result.structuredContent or json.loads(result.content[0].text)

        yield call


async def wait(call, job, check):
    for _ in range(150):
        s = await call("get_status", job=job)
        if check(s):
            return s
        assert s["status"] == "running", s
        await asyncio.sleep(0.2)
    raise AssertionError(("Timed out", s))


async def main(home):
    root = home / "workspace"
    atomic(root / "settings.json", {"previews": False})
    (root / "imports/ref.png").write_bytes(b"synthetic adapter input")
    mesh = root / "imports/fixture.glb"
    fixture(mesh)
    adapter = root / "adapter test.py"
    adapter.write_text(
        "import shutil,sys,time\n"
        "print('mock adapter started', flush=True)\n"
        "time.sleep(float(sys.argv[3]))\n"
        "shutil.copyfile(sys.argv[2],sys.argv[1])\n"
        "print('mock adapter finished', flush=True)\n"
    )
    for name, seconds in (("slowfixture", 8), ("killfixture", 90)):
        cli.manage(
            root,
            "install-component",
            {
                "id": name,
                "stage": "generate",
                "version": "1",
                "network": False,
                "paid": False,
                "argv": [
                    sys.executable,
                    str(adapter),
                    "{output}",
                    str(mesh),
                    str(seconds),
                    "{brief}",
                ],
                "required_paths": [str(adapter)],
            },
        )

    async def create_start(call, adapter_id):
        job = (
            await call(
                "create_project",
                brief=adapter_id,
                source_file="ref.png",
                target="mesh",
                overrides={"generate": adapter_id},
            )
        )["id"]
        await call("approve_project", job=job)
        s = await call("run_next_step", job=job)
        assert s["status"] == "running", s
        return job, s["last_attempt"]["scheduler_id"]

    def task_deleted(token):
        _, tasks = dispatch._scheduler()
        name = dispatch._task_name(token)
        return all(task.Name != name for task in tasks.GetTasks(0))

    with tempfile.TemporaryDirectory() as cwd:
        async with connect(home, cwd) as call:
            job, token = await create_start(call, "slowfixture")
        # No client is connected during this interval.
        await asyncio.sleep(10)
        async with connect(home, cwd) as call:
            s = await wait(call, job, lambda item: item["status"] == "review")
            assert s["attempts"] == 1 and task_deleted(token), s
            a = s["last_attempt"]
            log = Path(a["log"]).read_text()
            assert (
                log.count("mock adapter started")
                == log.count("mock adapter finished")
                == 1
            ), log
            assert Path(a["files"]["asset"]).read_bytes() == mesh.read_bytes()
            print(
                "PASS: stdio exited immediately; attempt completed unattended exactly once; task removed."
            )
            job, token = await create_start(call, "killfixture")
            s = await wait(
                call, job, lambda item: "worker_entered" in item["last_attempt"]
            )
        _, tasks = dispatch._scheduler()
        tasks.GetTask(dispatch._task_name(token)).Stop(0)
        async with connect(home, cwd) as call:
            s = await wait(call, job, lambda item: item["status"] == "failed")
            assert (
                s["attempts"] == 1
                and s["last_attempt"]["interrupted"]
                and task_deleted(token)
            )
            assert (await call("recover_project", job=job))["status"] == "failed"
            print(
                "PASS: actual worker stop reconciles to failed; explicit recovery is idempotent and does not replay."
            )


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1]).resolve()))
