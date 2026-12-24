"""One atomic snapshot per workspace, append-only transition log."""

import json
import sqlite3
import time
from contextlib import closing, contextmanager


@contextmanager
def database(root):
    with closing(
        sqlite3.connect(root / "queues.sqlite3", timeout=15, isolation_level=None)
    ) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute(
            "CREATE TABLE IF NOT EXISTS snapshot(id INTEGER PRIMARY KEY, body TEXT)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY, name TEXT, body TEXT)"
        )
        yield db


def snapshot(db):
    row = db.execute("SELECT body FROM snapshot WHERE id=1").fetchone()
    return json.loads(row[0]) if row else {"queues": {}, "heartbeat": 0}


@contextmanager
def transaction(root):
    with database(root) as db, db:
        db.execute("BEGIN IMMEDIATE")
        state = snapshot(db)
        before = json.dumps(state)

        def event(name, action, **data):
            body = dict(time=time.time(), action=action, **data)
            db.execute(
                "INSERT INTO events(name,body) VALUES(?,?)", (name, json.dumps(body))
            )

        yield state, event
        if before == json.dumps(state, allow_nan=False):
            return
        db.execute(
            "INSERT OR REPLACE INTO snapshot VALUES(1,?)",
            (json.dumps(state, allow_nan=False),),
        )


def status(root, name=None):
    with database(root) as db, db:
        db.execute("BEGIN")
        state = snapshot(db)
        queues = state["queues"]
        cursor = db.execute("SELECT COALESCE(MAX(seq),0) FROM events").fetchone()[0]
        return {
            "cursor": cursor,
            "heartbeat": state["heartbeat"],
            "scheduler_pid": state.get("pid"),
            "scheduler_recent": time.time() - state["heartbeat"] < 15,
            "queues": queues if name is None else {name: queues[name]},
        }


def history(root, name, after=0, timeout=0):
    deadline = time.monotonic() + max(0, min(timeout, 60))
    with database(root) as db:
        while True:
            rows = db.execute(
                "SELECT seq,body FROM events WHERE name=? AND seq>? ORDER BY seq LIMIT 100",
                (name, after),
            ).fetchall()
            if rows or time.monotonic() >= deadline:
                return {
                    "cursor": rows[-1][0] if rows else after,
                    "events": [dict(seq=k, **json.loads(v)) for k, v in rows],
                }
            time.sleep(0.15)
