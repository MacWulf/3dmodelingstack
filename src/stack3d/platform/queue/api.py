"""Queue tools for the installed MCP server."""

import asyncio

from mcp.types import ToolAnnotations

from . import plan, scheduler, store


def register(mcp, root):
    if (root / "queues.sqlite3").is_file():
        saved = store.status(root)
        if any(
            t["state"] in plan.ACTIVE
            or t["state"] == "review"
            or (q["mode"] == "running" and t["state"] == "queued")
            for q in saved["queues"].values()
            for t in q["tasks"]
        ):
            try:
                scheduler.wake(root)
            except OSError as exc:
                with store.transaction(root) as (_, event):
                    for name in saved["queues"]:
                        event(name, "scheduler_unavailable", reason=str(exc))
    read = ToolAnnotations(
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    )
    write = ToolAnnotations(
        readOnlyHint=False,
        destructiveHint=True,
        idempotentHint=False,
        openWorldHint=False,
    )

    def edit(name, op, **kw):
        q = plan.edit(root, name, op, **kw)
        if q["mode"] == "running" or any(t["state"] in plan.ACTIVE | {"review"} for t in q["tasks"]):
            scheduler.wake(root)
        return q

    @mcp.tool(annotations=write)
    def queue_create(name: str) -> dict:
        """Create a durable, initially paused queue."""
        return edit(name, "create")

    @mcp.tool(annotations=write)
    def queue_plan(name: str, job: str, inputs: dict[str, dict] | None = None) -> dict:
        """Append remaining stages and export. Key inputs by zero-based index. Passing built-in verify, joint and contacts reports advance automatically. For a manual gate set require_review via queue_update before resume."""
        return edit(name, "add", items=plan.expand(root, job, inputs or {}))

    @mcp.tool(annotations=write)
    def queue_add(name: str, item: plan.Task) -> dict:
        """Append one pinned project step. Use plan length for export."""
        return edit(name, "add", items=[item.model_dump()])

    @mcp.tool(annotations=write)
    def queue_add_batch(name: str, items: list[plan.Task]) -> dict:
        """Atomically append tasks. depends contains IDs within this queue."""
        return edit(name, "add", items=[t.model_dump() for t in items])

    @mcp.tool(annotations=write)
    def queue_insert(name: str, position: int, item: plan.Task) -> dict:
        """Insert at a zero-based list position. Higher priority runs first."""
        return edit(name, "add", items=[item.model_dump()], position=position)

    @mcp.tool(annotations=write)
    def queue_move(name: str, task: str, position: int) -> dict:
        """Reorder an inactive task without changing approval prerequisites."""
        return edit(name, "move", task=task, position=position)

    @mcp.tool(annotations=write)
    def queue_update(name: str, task: str, changes: dict) -> dict:
        """Replace inputs, require_review, resources, priority, timeout_seconds, depends or repairs on an inactive task. Supply waiting_inputs via changes.inputs without retry."""
        return edit(name, "update", task=task, changes=changes)

    @mcp.tool(annotations=write)
    def queue_remove(name: str, task: str) -> dict:
        """Remove an inactive task. Resolve dependent tasks first."""
        return edit(name, "remove", task=task)

    @mcp.tool(annotations=write)
    def queue_pause(name: str, task: str | None = None) -> dict:
        """Prevent new starts for a queue or one waiting task. Active work drains."""
        return edit(name, "pause", task=task)

    @mcp.tool(annotations=write)
    def queue_resume(name: str, task: str | None = None) -> dict:
        """Enable dispatch or unpause a task. Also restart an interrupted scheduler."""
        return edit(name, "resume", task=task)

    @mcp.tool(annotations=write)
    def queue_stop(name: str) -> dict:
        """Stop after active workers finish. Keep the remaining plan."""
        return edit(name, "stop")

    @mcp.tool(annotations=write)
    def queue_abort(name: str) -> dict:
        """Stop dispatch and request immediate termination of owned workers."""
        return edit(name, "abort")

    @mcp.tool(annotations=write)
    def queue_cancel(name: str, task: str) -> dict:
        """Cancel one pending or active task. Preserve approved evidence."""
        return edit(name, "cancel", task=task)

    @mcp.tool(annotations=write)
    def queue_clear(name: str) -> dict:
        """Remove waiting and paused tasks without touching running work."""
        return edit(name, "clear")

    @mcp.tool(annotations=write)
    def queue_repair(name: str, task: str, attempt: int, options: dict) -> dict:
        """Queue a Blender repair or scoped part import after review_step revise. Retry the same task and keep dependencies."""
        return edit(
            name, "repair", task=task, changes={"attempt": attempt, "options": options}
        )

    @mcp.tool(annotations=write)
    def queue_retry(name: str, task: str, regenerate: bool = False) -> dict:
        """Requeue failed or cancelled work within the project attempt budget."""
        return edit(name, "retry", task=task, changes={"regenerate": regenerate})

    @mcp.tool(annotations=read)
    def queue_status(name: str | None = None) -> dict:
        """Read queues, blockers, review attempt numbers, scheduler heartbeat and event cursor."""
        return store.status(root, name)

    @mcp.tool(annotations=read)
    def queue_history(name: str, after: int = 0) -> dict:
        """Read up to 100 durable events after the supplied cursor."""
        return store.history(root, name, after)

    @mcp.tool(annotations=read)
    async def queue_wait(name: str, after: int, timeout: int = 30) -> dict:
        """Wait up to 60 seconds for events. Inspect review evidence using job and attempt."""
        return await asyncio.to_thread(store.history, root, name, after, timeout)
