"""Single dispatcher per workspace. Commit the claim before launching a worker."""

import os
import sys
import time
import traceback
import uuid
from pathlib import Path

from filelock import FileLock, Timeout

from .. import dispatch, flow
from . import branches, runtime
from .plan import ACTIVE
from .store import transaction


def change(event, name, t, state, reason=None, **extra):
    if (t["state"], t.get("reason")) != (state, reason) or extra:
        t.update(state=state, reason=reason, **extra)
        event(
            name,
            state,
            task=t["id"],
            reason=reason,
            attempt=t.get("attempt"),
            token=t.get("token"),
            automatic_report=t.get("automatic_report"),
            operation="repair" if t.get("repair") is not None else t.get("stage"),
            repair_after=t.get("repair_after"),
        )


def reconcile(root, name, t, event, s):
    # A repair or a restored earlier winner can supersede the dispatched attempt.
    if t["stage"] != "export":
        winner = next(
            (
                x
                for x in reversed(s["history"])
                if x["index"] == t["index"] and x["decision"] == "approve"
            ),
            None,
        )
        if winner:
            if t["state"] != "done" or t.get("attempt") != winner["attempt"]:
                change(
                    event,
                    name,
                    t,
                    "done",
                    attempt=winner["attempt"],
                    token=winner.get("queue_token"),
                    approved_stage=winner["stage"],
                    automatic_report=winner.get("automatic_report"),
                )
            return
        if t["state"] == "done":
            change(event, name, t, "failed", "Approval superseded. Inspect and retry")
            return
    if t["state"] not in ACTIVE | {"review"}:
        return
    a = next(
        (x for x in reversed(s["history"]) if x.get("queue_token") == t["token"]), None
    )
    if a is None:
        change(
            event,
            name,
            t,
            "cancelled" if t["state"] == "cancelling" else "failed",
            "Interrupted reservation. Inspect and retry",
        )
        return
    t["attempt"] = a["attempt"]
    decision = a["decision"]
    cursor = t.get("repair_cursor", 0)
    if (
        decision == "revise"
        and s["status"] != "stopped"
        and cursor < len(t.get("repairs", []))
    ):
        source = flow.repair_source(s, t["index"], a.get("repair_source"))
        if not source:
            change(event, name, t, "failed", "No rejected original for planned repair")
            return
        t.update(
            repair_source=source["attempt"],
            repair=t["repairs"][cursor],
            repair_cursor=cursor + 1,
            repair_after=a["attempt"],
        )
        change(event, name, t, "queued", "Rejected. Next planned repair")
        return
    if decision == "pending" and a.get("files"):
        change(event, name, t, "review", a.get("checks"))
    elif decision == "pending":
        stamp = flow.folder(root, t["job"]) / f"v{a['attempt']:03}" / "worker.heartbeat"
        if stamp.exists():
            t["worker_heartbeat"] = stamp.stat().st_mtime
        elif a.get("worker_entered"):
            t["worker_heartbeat"] = a["worker_entered"]
        if t["state"] == "cancelling" or (
            t["timeout_seconds"] and time.time() - a["started"] >= t["timeout_seconds"]
        ):
            change(event, name, t, "cancelling", "Cancellation requested")
            runtime.interrupt(root, t["job"], t["token"])
        else:
            stale = time.time() - t.get("worker_heartbeat", time.time()) > 15
            change(
                event,
                name,
                t,
                "running",
                "Worker heartbeat stale. Inspect the log" if stale else None,
            )
    else:
        change(
            event,
            name,
            t,
            "cancelled" if t["state"] == "cancelling" else "failed",
            a.get("error") or a.get("findings") or decision,
        )


def blocker(t, s, items, active, limits):
    if s["status"] in ("stopped", "draft"):
        return "Project " + s["status"]
    if s["status"] == "running" or any(a["job"] == t["job"] for a in active):
        return "Project worker active"
    waiting = [
        x["id"] for x in items if x["id"] in t["depends"] and x["state"] != "done"
    ]
    if waiting:
        return f"Waiting for {waiting}"
    needed = set(t["requires"]) - branches.approved(s)
    if needed:
        return f"Unapproved project steps {sorted(needed)}"
    previous = branches.latest(s, t["index"])
    if previous and previous["decision"] == "pending":
        return f"Review attempt {previous['attempt']}"
    return t.get("waiting_inputs") or runtime.shortage(t["resources"], active, limits)


def tick(root):
    limits = runtime.capacity()
    claim = None
    with transaction(root) as (state, event):
        if time.time() - state["heartbeat"] >= 2:
            state["heartbeat"] = time.time()
        jobs = {}
        active = []
        candidates = []
        live = False
        for name, q in state["queues"].items():
            for t in q["tasks"]:
                if t["state"] in ("paused", "cancelled"):
                    continue
                job = t["job"]
                try:
                    if job not in jobs:
                        jobs[job] = flow.reconcile(root, job)
                    s = jobs[job]
                    reconcile(root, name, t, event, s)
                    if t["state"] == "queued" and q["mode"] == "running":
                        candidates.append((name, t, q["tasks"]))
                except Exception as exc:  # noqa: BLE001 - contain a single project failure
                    change(
                        event,
                        name,
                        t,
                        t["state"] if t["state"] in ACTIVE else "failed",
                        str(exc),
                    )
                if t["state"] in ACTIVE:
                    active.append(t)
                if t["state"] == "review":
                    live = True
        for name, t, items in sorted(candidates, key=lambda x: -x[1]["priority"]):
            s = jobs[t["job"]]
            why = blocker(t, s, items, active, limits)
            if why:
                change(event, name, t, "queued", why)
                continue
            t.pop("worker_heartbeat", None)
            change(
                event,
                name,
                t,
                "starting",
                token=uuid.uuid4().hex,
                before=len(s["history"]),
                attempt=None,
                started=time.time(),
            )
            claim = name, t
            break
    if claim:
        launch(root, *claim)
    return bool(active or candidates or live)


def launch(root, name, task):
    try:
        if task["stage"] == "export":
            result = flow.export(root, task["job"])
        else:
            flow.start(
                root, task["job"], {} if task.get("repair") is not None else task["inputs"],
                repair=task.get("repair"), claim=task
            )
            return
    except flow.MissingInputs as exc:
        # Keep the task editable. Do not repeatedly reserve or require retry.
        with transaction(root) as (state, event):
            t = next(t for t in state["queues"][name]["tasks"] if t.get("token") == task["token"])
            if t["state"] == "cancelling":
                change(event, name, t, "cancelled")
            else:
                change(event, name, t, "queued", str(exc), waiting_inputs=str(exc))
        return
    except Exception as exc:  # noqa: BLE001 - contain a single project failure
        # A dispatch may already have persisted the attempt. Reconcile by token.
        try:
            if any(
                a.get("queue_token") == task["token"]
                for a in flow.load(root, task["job"])["history"]
            ):
                return
        except OSError:
            pass
        error = str(exc)
    else:
        error = None
    with transaction(root) as (state, event):
        t = next(
            t for t in state["queues"][name]["tasks"] if t.get("token") == task["token"]
        )
        if error:
            change(event, name, t, "failed", error)
        else:
            change(event, name, t, "done", result=result)


def lease(root):
    return FileLock(root / "queue.lock", timeout=0)


def wake(root):
    with FileLock(root / "queue-launch.lock", timeout=15):
        try:
            with lease(root):
                pass
        except Timeout:
            return
        token = uuid.uuid4().hex
        dispatch.background(
            root,
            ["-I", "-m", "stack3d.platform.queue.scheduler", str(root)],
            root / "queue.log",
            token,
        )


def serve(root, token=None):
    try:
        owner = lease(root)
        try:
            owner.acquire()
        except Timeout:
            return
        try:
            with transaction(root) as (state, event):
                previous = state.get("owner")
                state.update(owner=token, pid=os.getpid(), heartbeat=time.time())
                if previous and previous != token:
                    dispatch.discard(previous)
                for name, q in state["queues"].items():
                    if q["mode"] == "running":
                        event(name, "scheduler_started", recovered=bool(previous))
            while True:
                if tick(root):
                    time.sleep(0.4)
                    continue
                # Serialize the last idle check with wake so a concurrent edit
                # cannot be lost between the last tick and releasing ownership.
                with FileLock(root / "queue-launch.lock", timeout=15):
                    if tick(root):
                        continue
                    with transaction(root) as (state, event):
                        state.update(heartbeat=0, owner=None, pid=None)
                    owner.release()
                    return
        finally:
            if owner.is_locked:
                owner.release()
    except Exception:
        with (root / "scheduler-error.log").open("a", encoding="utf-8") as log:
            traceback.print_exc(file=log)
        raise
    finally:
        if os.name == "nt":
            dispatch.discard(token)


if __name__ == "__main__":
    serve(Path(sys.argv[1]), *sys.argv[2:])
