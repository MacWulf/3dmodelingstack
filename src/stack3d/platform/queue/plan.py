"""Validate live edits against pinned Stack3D projects."""

from graphlib import TopologicalSorter
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .. import catalog, flow
from .store import transaction

Count = Annotated[int, Field(strict=True, ge=0)]
Key = Annotated[str, Field(min_length=1, max_length=150)]


class Resources(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cpu: Annotated[int, Field(strict=True, ge=1)] = 1
    ram_mib: Annotated[int, Field(strict=True, ge=1)] = 512
    gpu: Annotated[int, Field(strict=True, ge=0, le=1)] = 0
    vram_mib: Count = 0


class Task(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Key
    job: str
    index: Count
    inputs: dict = Field(default_factory=dict)
    depends: list[Key] = Field(default_factory=list)
    require_review: bool = False
    priority: int = 0
    resources: Resources = Field(default_factory=Resources)
    timeout_seconds: Count = 0
    repairs: list[dict] = Field(default_factory=list, max_length=15)


def prerequisites(plan, index):
    if index == len(plan) or not plan[index].get("part"):
        return list(range(index))
    return [
        i
        for i, p in enumerate(plan[:index])
        if not p.get("part") or p["part"] == plan[index]["part"]
    ]


def prepare(root, data):
    t = Task.model_validate(data).model_dump()
    t["job"] = str(UUID(t["job"]))
    s = flow.load(root, t["job"])
    i = t["index"]
    if i > len(s["plan"]) or s["status"] in ("draft", "stopped"):
        raise ValueError("Use an approved project and valid step index")
    step = (s["plan"] + [{"stage": "export", "component": "export"}])[i]
    if t["repairs"] and step["stage"] not in ("generate", "part"):
        raise ValueError("Repair plans require a generation or part")
    spec = catalog.catalog(root).get(step["component"], {})
    r = t["resources"]
    minimum = int(spec.get("min_vram_gb", 0) * 1024)
    if (
        step["component"] in ("pixelartistry", "unirig", "partcrafter")
        or minimum
        or r["vram_mib"]
    ):
        r["gpu"] = 1
    r["vram_mib"] = max(r["vram_mib"], minimum)
    return dict(
        **t,
        state="queued",
        stage=step["stage"],
        part=step.get("part"),
        requires=prerequisites(s["plan"], i),
    )


def expand(root, job, inputs):
    s = flow.load(root, job)
    if set(inputs) - {str(i) for i in range(len(s["plan"]))}:
        raise ValueError("Unknown stage input index")
    done = {a["index"] for a in s["history"] if a["decision"] == "approve"}
    return [
        {
            "id": f"{s['id']}:{i}",
            "job": job,
            "index": i,
            "inputs": inputs.get(str(i), {}),
        }
        for i in range(len(s["plan"]) + 1)
        if i not in done
    ]


def check(queues):
    owners = {}
    for name, q in queues.items():
        tasks = q["tasks"]
        ids = {t["id"] for t in tasks}
        by_step = {(t["job"], t["index"]): t["id"] for t in tasks}
        if len(ids) != len(tasks) or len(by_step) != len(tasks):
            raise ValueError("Duplicate task ID or project step")
        graph = {}
        for t in tasks:
            if (
                t["state"] not in ("done", "cancelled")
                and owners.setdefault(t["job"], name) != name
            ):
                raise ValueError("Project already queued elsewhere")
            missing = set(t["depends"]) - ids
            if missing:
                raise ValueError(f"{t['id']} requires {sorted(missing)}")
            graph[t["id"]] = t["depends"] + [
                by_step[t["job"], i] for i in t["requires"] if (t["job"], i) in by_step
            ]
        tuple(TopologicalSorter(graph).static_order())


ACTIVE = {"starting", "running", "cancelling"}
EDITABLE = {"queued", "paused", "failed", "cancelled"}


def edit(root, name, op, task=None, items=None, position=None, changes=None):
    if not name.strip():
        raise ValueError("Name required")
    with transaction(root) as (state, event):
        queues = state["queues"]
        if op == "create":
            if name in queues:
                raise ValueError("Queue already exists")
            queues[name] = {"mode": "paused", "tasks": []}
        q = queues[name]
        tasks = q["tasks"]
        if position is not None and not 0 <= position <= len(tasks):
            raise ValueError("Position outside queue")
        if task is not None:
            t = next((x for x in tasks if x["id"] == task), None)
            if not t:
                raise ValueError("Unknown task")
            current = t["state"]
            if op == "repair":
                if current not in ("failed", "review", "queued", "running", "starting") or t["stage"] not in (
                    "part",
                    "generate",
                ):
                    raise ValueError("Select rejected generation or part")
                s = flow.load(root, t["job"])
                prior = next(
                    (x for x in reversed(s["history"]) if x["index"] == t["index"]),
                    None,
                )
                if (
                    not prior
                    or prior["attempt"] != changes["attempt"]
                    or prior["decision"] not in ("revise", "failed")
                    or s["status"] == "stopped"
                    or prior.get("queue_token") != t.get("token")
                ):
                    raise ValueError(
                        "Review and reject the current attempt before repair"
                    )
                source = flow.repair_source(s, t["index"], prior.get("repair_source"))
                if not source:
                    raise ValueError("No immutable rejected generation to repair")
                t.update(
                    state="queued",
                    reason=None,
                    repair=changes["options"],
                    repair_source=source["attempt"],
                    repair_after=prior["attempt"],
                )
            elif op == "cancel" and current in ACTIVE:
                t["state"] = "cancelling"
            elif current not in EDITABLE:
                raise ValueError("Active work or evidence is immutable")
            elif op == "remove":
                affected = [
                    x["id"]
                    for x in tasks
                    if x["job"] == t["job"] and t["index"] in x["requires"]
                ]
                if affected:
                    raise ValueError(f"Pinned prerequisites for {affected}")
                tasks.remove(t)
            elif op == "move" and position is not None:
                tasks.remove(t)
                tasks.insert(position, t)
            elif op == "update" and not set(changes) - {
                "inputs",
                "require_review",
                "priority",
                "resources",
                "depends",
                "timeout_seconds",
                "repairs",
            }:
                spec = {k: t[k] for k in Task.model_fields if k in t}
                if "require_review" not in t:
                    spec["require_review"] = True  # Preserve older queued work.
                if "inputs" in changes:
                    t.pop("waiting_inputs", None)
                t.update(prepare(root, {**spec, **changes}))
                if "repairs" in changes:
                    t["repair_cursor"] = 0
                t["state"] = current
            elif op == "retry" and current in ("failed", "cancelled"):
                if changes and changes.get("regenerate"):
                    t.pop("repair", None)
                    t.pop("repair_after", None)
                    t.pop("repair_source", None)
                elif t.get("repair") is not None:
                    from . import branches
                    s = flow.load(root, t["job"])
                    prior = branches.latest(s, t["index"])
                    source = flow.repair_source(s, t["index"], t.get("repair_source"))
                    if (not source or not prior or prior["decision"] not in ("failed", "revise")
                            or (prior["attempt"] != t.get("repair_after")
                                and prior.get("queue_token") != t.get("token"))):
                        raise ValueError("Repair retry no longer matches this task; inspect current evidence")
                    t.update(repair_source=source["attempt"], repair_after=prior["attempt"])
                t.update(state="queued", reason=None)
            elif op == "pause" and current == "queued":
                t["state"] = "paused"
            elif op == "resume" and current == "paused":
                t["state"] = "queued"
            elif op == "cancel":
                t["state"] = "cancelled"
            else:
                raise ValueError("Invalid task operation or state")
        elif op == "add" and items:
            pos = len(tasks) if position is None else position
            tasks[pos:pos] = [prepare(root, x) for x in items]
        elif op == "clear":
            tasks[:] = [t for t in tasks if t["state"] not in ("paused", "queued")]

        elif op in ("pause", "resume", "stop", "abort"):
            q["mode"] = {
                "pause": "paused",
                "resume": "running",
                "stop": "stopped",
                "abort": "stopped",
            }[op]
            if op == "abort":
                for t in tasks:
                    if t["state"] in ACTIVE:
                        t["state"] = "cancelling"
        elif op != "create":
            raise ValueError("Invalid queue operation")
        check(queues)
        event(
            name,
            op,
            task=task,
            position=position,
            items=[x["id"] for x in items or []],
            fields=list(changes or {}),
        )
        return q
