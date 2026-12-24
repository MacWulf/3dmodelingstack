"""Keep a single writer per project while allowing independent part reviews."""


def approved(s):
    return {a["index"] for a in s["history"] if a["decision"] == "approve"}


def latest(s, index):
    return next(
        (
            a
            for a in reversed(s["history"])
            if a["index"] == index and a["decision"] != "superseded"
        ),
        None,
    )


def focus(s, index):
    s["index"] = index
    a = latest(s, index)
    s["status"] = {"pending": "review", "revise": "revise", "failed": "failed"}.get(
        a and a["decision"], "ready"
    )


def advance(s):
    done = approved(s)
    for i in range(len(s["plan"])):
        if i not in done:
            focus(s, i)
            return
    s.update(index=len(s["plan"]), status="complete")


def select(s, index):
    from .plan import prerequisites

    if s["status"] in ("running", "draft", "complete", "stopped"):
        raise ValueError("Project unavailable")
    if index != s["index"] and not (
        s["plan"][index].get("part") and s["plan"][s["index"]].get("part")
    ):
        raise ValueError("Only independent parts may run out of order")
    done = approved(s)
    if index in done or set(prerequisites(s["plan"], index)) - done:
        raise ValueError("Step approved or waiting on prerequisites")
    focus(s, index)
