"""Exercise process cancellation and recovery with a slow local test adapter."""

import sys
import tempfile
import time
from pathlib import Path

import psutil
from test_platform import fixture

from stack3d.platform import cli, flow
from stack3d.platform.queue import plan, scheduler, store
from stack3d.storage import atomic


def run(root):
    cli.init(root)
    atomic(root / "settings.json", {"previews": False})
    fixture(root / "imports/mesh.glb")
    (root / "imports/ref.png").write_bytes(b"fixture")
    adapter = root / "adapter.py"
    adapter.write_text(
        "import sys,shutil,time,pathlib,os\np=pathlib.Path(sys.argv[1])\np.with_suffix('.pid').write_text(str(os.getpid()))\ntime.sleep(60)\nshutil.copyfile(sys.argv[2],p)"
    )
    manifest = root / "adapter.json"
    atomic(
        manifest,
        {
            "id": "slow",
            "version": "1",
            "stage": "generate",
            "network": False,
            "paid": False,
            "argv": [
                sys.executable,
                str(adapter),
                "{output}",
                str(root / "imports/mesh.glb"),
                "{brief}",
            ],
            "required_paths": [str(adapter)],
        },
    )
    cli.manage(root, "install-component", manifest)

    def create():
        job = flow.create(
            root, "fixture", "ref.png", target="mesh", overrides={"generate": "slow"}
        )["id"]
        flow.approve(root, job)
        return job

    def edit(op, **kw):
        return plan.edit(root, "q", op, **kw)

    def state():
        return {t["id"]: t for t in store.status(root, "q")["queues"]["q"]["tasks"]}

    def wait(predicate):
        for _ in range(150):
            if predicate():
                return
            time.sleep(0.2)
        raise AssertionError((state(), store.history(root, "q")))

    one, two, three = create(), create(), create()

    def child(job):
        files = list(flow.folder(root, job).glob("v*/*.pid"))
        return psutil.Process(int(files[0].read_text())) if files else None

    edit("create")
    try:
        edit("add", items=[{"id": "one", "job": one, "index": 0}])
        edit("resume")
        scheduler.wake(root)
        wait(lambda: child(one))
        first = child(one)
        # Kill only this disposable workspace's scheduler, leaving its worker alive.
        pid = store.status(root)["scheduler_pid"]
        proc = psutil.Process(pid)
        assert (
            str(root) in proc.cmdline()
            and "stack3d.platform.queue.scheduler" in proc.cmdline()
        )
        proc.kill()
        proc.wait(timeout=10)
        from stack3d.server import build

        build(root)
        wait(lambda: store.status(root)["scheduler_pid"] != pid)
        wait(lambda: state()["one"].get("worker_heartbeat"))
        assert first.is_running() and len(flow.load(root, one)["history"]) == 1
        edit("pause")
        edit(
            "add",
            items=[
                {"id": "two", "job": two, "index": 0},
                {"id": "three", "job": three, "index": 0},
            ],
        )
        edit("move", task="three", position=1)
        edit("remove", task="three")
        edit("update", task="two", changes={"priority": 5})
        assert first.is_running() and not flow.load(root, two)["history"]
        edit("resume")
        scheduler.wake(root)
        wait(lambda: child(two))
        second = child(two)
        assert first.is_running()
        edit("cancel", task="one")
        wait(lambda: state()["one"]["state"] == "cancelled")
        assert not first.is_running() and second.is_running()
        edit("abort")
        wait(lambda: state()["two"]["state"] == "cancelled")
        assert not second.is_running()
        assert (
            len(flow.load(root, one)["history"])
            == len(flow.load(root, two)["history"])
            == 1
        )
        print("PASS live edits, parallel workers, selective cancellation and abort")
    finally:
        edit("abort")
        wait(lambda: not store.status(root)["scheduler_recent"])
        time.sleep(1)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp))
