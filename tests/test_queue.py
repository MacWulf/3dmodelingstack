"""Queue invariants with real project state and controlled adapter execution."""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from test_platform import fixture

from stack3d.platform import cli, flow
from stack3d.platform.queue import plan, runtime, scheduler, store
from stack3d.storage import atomic


class Queue(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        cli.init(self.root)
        atomic(self.root / "settings.json", {"previews": False})
        fixture(self.root / "imports/item.glb")
        for module in ("flow", "catalog", "worker"):
            p = patch("stack3d.platform." + module + ".gpu", return_value=[])
            p.start()
            self.addCleanup(p.stop)
        self.edit("create")
        self.job = self.project()

    def project(self, **kw):
        job = flow.create(self.root, "test", "item.glb", "mesh", "mesh", **kw)["id"]
        flow.approve(self.root, job)
        return job

    def edit(self, op, **kw):
        return plan.edit(self.root, "q", op, **kw)

    def state(self):
        return store.status(self.root, "q")["queues"]["q"]["tasks"]

    def test_approved_repair_replaces_rejected_attempt_in_status(self):
        state = {
            "history": [
                {
                    "stage": "generate",
                    "decision": "revise",
                    "attempt": 2,
                    "index": 1,
                    "queue_token": "old",
                },
                {"stage": "repair", "decision": "approve", "attempt": 6, "index": 1},
            ]
        }
        for previous in ("failed", "queued", "done", "review"):
            events = []

            def record(*args, **kw):
                events.append(kw)

            t = {
                "id": "body",
                "state": previous,
                "index": 1,
                "stage": "generate",
                "attempt": 2,
                "token": "old",
            }
            for _ in range(2):
                scheduler.reconcile(self.root, "q", t, record, state)
            self.assertEqual(
                (t["state"], t["approved_stage"], t["attempt"]), ("done", "repair", 6)
            )
            self.assertEqual([x["attempt"] for x in events], [6])
            self.assertIsNone(t["token"])

    def test_atomic_cycle_rollback_and_missing_dependencies(self):
        items = plan.expand(self.root, self.job, {})
        items[0]["depends"] = [items[1]["id"]]
        with self.assertRaises(ValueError):
            self.edit("add", items=items)
        self.assertEqual(self.state(), [])
        self.edit("add", items=plan.expand(self.root, self.job, {}))
        with self.assertRaisesRegex(ValueError, "Pinned"):
            self.edit("remove", task=items[0]["id"])
        with self.assertRaisesRegex(ValueError, "requires"):
            self.edit("update", task=items[1]["id"], changes={"depends": ["absent"]})
        self.assertEqual(len(store.history(self.root, "q")["events"]), 2)

    def test_concurrent_edits_and_replay(self):
        jobs = [self.project() for _ in range(6)]

        def submit(job):
            self.edit("add", items=plan.expand(self.root, job, {}))

        with ThreadPoolExecutor(4) as pool:
            list(pool.map(submit, jobs))
        self.assertEqual(len(self.state()), 12)
        plan.edit(self.root, "other", "create")
        with self.assertRaisesRegex(ValueError, "elsewhere"):
            plan.edit(
                self.root, "other", "add", items=plan.expand(self.root, jobs[0], {})
            )

    def test_crash_before_launch_stale_claim_and_no_replay(self):
        self.edit("add", items=plan.expand(self.root, self.job, {}))
        self.edit("resume")
        with patch.object(scheduler, "launch") as launch:
            scheduler.tick(self.root)
            scheduler.tick(self.root)
            scheduler.tick(self.root)
            launch.assert_called_once()
        self.assertEqual(self.state()[0]["state"], "failed")
        self.assertFalse(flow.load(self.root, self.job)["history"])

    def test_independent_parts_and_approval_barrier(self):
        job = self.project(parts=["hand", "head"])
        items = plan.expand(
            self.root, job, {"0": {"file": "item.glb"}, "1": {"file": "item.glb"}}
        )
        items[1]["priority"] = 3
        self.edit("add", items=items)
        self.edit("resume")

        def sync(root, name, t):
            flow.start(root, job, t["inputs"], claim=t, sync=True)

        with patch.object(scheduler, "launch", side_effect=sync):
            for _ in range(3):
                scheduler.tick(self.root)
            self.assertEqual(
                [t["state"] for t in self.state()][:3], ["review", "review", "queued"]
            )
            self.assertEqual(
                [a["index"] for a in flow.load(self.root, job)["history"]], [1, 0]
            )
            flow.review(self.root, job, 1, "revise", "Synthetic rejection")
            flow.review(self.root, job, 2, "approve", "Synthetic approval")
            scheduler.tick(self.root)
            self.assertEqual(
                [t["state"] for t in self.state()][:3], ["done", "failed", "queued"]
            )
            self.edit("retry", task=items[1]["id"])
            scheduler.tick(self.root)
            a = flow.load(self.root, job)["history"][-1]
            self.assertEqual(a["inputs_from"], [])
            path = Path(a["files"]["piece"])
            path.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "Changed evidence"):
                flow.review(self.root, job, 3, "approve", "Synthetic approval")

    def test_waiting_input_does_not_consume_attempt_or_block_another_export(self):
        missing = self.project(parts=["hand"])
        first = plan.expand(self.root, missing, {})
        self.edit("add", items=first + plan.expand(self.root, self.job, {}))
        self.edit("resume")
        real = scheduler.launch

        def sync(root, name, task):
            if task["stage"] == "export" or not task["inputs"] and task["job"] == missing:
                return real(root, name, task)
            flow.start(root, task["job"], task["inputs"], claim=task, sync=True)

        with patch.object(scheduler, "launch", side_effect=sync):
            for _ in range(5):
                scheduler.tick(self.root)
            tasks = self.state()
            self.assertIn("file", tasks[0]["waiting_inputs"])
            self.assertEqual(flow.load(self.root, missing)["history"], [])
            self.assertEqual([t["state"] for t in tasks[-2:]], ["done", "done"])
            self.assertIn("verified", tasks[-2]["automatic_report"])
            self.edit("update", task=first[0]["id"], changes={"inputs": {"file": "item.glb"}})
            scheduler.tick(self.root)
            scheduler.tick(self.root)
            self.assertEqual(self.state()[0]["state"], "review")
            self.assertEqual(len(flow.load(self.root, missing)["history"]), 1)

    def test_explicit_report_review_holds_export(self):
        tasks = plan.expand(self.root, self.job, {})
        self.edit("add", items=tasks)
        self.edit("update", task=tasks[0]["id"], changes={"require_review": True})
        self.edit("resume")
        def sync(root, name, task):
            flow.start(root, self.job, task["inputs"], claim=task, sync=True)
        with patch.object(scheduler, "launch", side_effect=sync):
            scheduler.tick(self.root)
            scheduler.tick(self.root)
        self.assertEqual([t["state"] for t in self.state()], ["review", "queued"])

    def test_non_mutating_reports_only(self):
        from stack3d.platform.queue.reports import passing_report
        s = {"history": []}
        self.assertIsNone(passing_report(s, "ground", {"status": "review"}))
        self.assertIsNone(passing_report(s, "joint", {"status": "review"}))
        self.assertTrue(passing_report(s, "joint", {"status": "keep", "source": [1]}))
        contact = {"contacts": {"surface": "flat",
                    "limits": {"slide_speed": .01, "hover": .01, "penetration": .01},
                    "windows": [{"contact": "left", "floor_y": 0,
                                 "samples": [[0,0,0,0], [1,0,0,0]]}]}}
        self.assertTrue(passing_report(s, "contacts", contact))
        contact["contacts"]["windows"][0]["samples"][1][1] = 2
        self.assertIsNone(passing_report(s, "contacts", contact))
        self.assertIsNone(passing_report(s, "contacts", {}))

    def test_routing_limits(self):
        request = {"cpu": 1, "ram_mib": 1, "gpu": 1, "vram_mib": 4}
        limits = {
            "cpu": 3,
            "ram_mib": 16,
            "available": 4,
            "gpu": 1,
            "vram_mib": 8,
            "free": 6,
        }
        self.assertEqual(
            runtime.shortage(request, [{"resources": request}], limits),
            "waiting for gpu",
        )
        for key in ("cpu", "ram_mib", "vram_mib"):
            self.assertIn(key, runtime.shortage(dict(request, **{key: 99}), [], limits))
        self.assertEqual(
            runtime.shortage(request, [], dict(limits, free=2)), "waiting for free VRAM"
        )
        self.assertIsNone(runtime.shortage(request, [], limits))

    def test_interrupted_attempt_recovery(self):
        self.edit("add", items=plan.expand(self.root, self.job, {}))
        self.edit("resume")
        with (
            patch.object(flow.dispatch, "launch", return_value=None),
            patch.object(flow.dispatch, "discard", return_value=True),
        ):
            scheduler.tick(self.root)
            s = flow.load(self.root, self.job)
            s["history"][-1]["worker_entered"] = 1
            atomic(flow.folder(self.root, self.job) / "project.json", s)
            scheduler.tick(self.root)
            self.assertEqual(self.state()[0]["state"], "failed")
            self.assertIn("interrupted", self.state()[0]["reason"])
            self.assertEqual(len(flow.load(self.root, self.job)["history"]), 1)

    def generation_for_repair(self, repairs=None):
        """Create a real queue entry and pin a synthetic rejected attempt."""
        (self.root / "imports/ref.png").write_bytes(b"synthetic adapter input")
        job = flow.create(self.root, "repair fixture", "ref.png", target="mesh")["id"]
        flow.approve(self.root, job)
        project = flow.load(self.root, job)
        index = next(i for i, stage in enumerate(project["plan"]) if stage["stage"] == "generate")
        item = {"id": "generation", "job": job, "index": index, "repairs": repairs or []}
        self.edit("add", items=[item])
        original = {"stage": "generate", "index": index, "attempt": 1,
                    "decision": "revise", "queue_token": "first"}
        project.update(status="revise", index=index, history=[original])
        atomic(flow.folder(self.root, job) / "project.json", project)
        self.set_task(state="review", token="first", attempt=1)
        return job, project

    def set_task(self, **fields):
        with store.transaction(self.root) as (state, _):
            state["queues"]["q"]["tasks"][0].update(fields)

    def test_manual_and_planned_repair_keep_original_source(self):
        options = {"method": "solid_voxel"}
        job, project = self.generation_for_repair(repairs=[options])
        task = self.state()[0]
        events = []
        scheduler.reconcile(self.root, "q", task, lambda *a, **k: events.append(k), project)
        self.assertEqual(task["state"], "queued")
        self.assertEqual(task["repair_cursor"], 1)
        self.assertEqual((task["repair_source"], task["repair_after"], task["repair"]), (1, 1, options))
        self.edit("repair", task="generation", changes={"attempt": 1, "options": options})
        manual = self.state()[0]
        self.assertEqual((manual["repair_source"], manual["repair_after"], manual["repair"]), (1, 1, options))
        self.assertEqual(manual["requires"], task["requires"])
        # A failed repair must retry from the original generation, never yesterday's repair.
        project["history"].append({"stage": "repair", "index": manual["index"], "attempt": 2,
                                   "decision": "failed", "queue_token": "second", "repair_source": 1})
        project["status"] = "failed"
        atomic(flow.folder(self.root, job) / "project.json", project)
        self.set_task(state="failed", token="second", attempt=2)
        self.edit("retry", task="generation")
        retry = self.state()[0]
        self.assertEqual((retry["repair_source"], retry["repair_after"], retry["repair"]), (1, 2, options))
        self.assertEqual(retry["state"], "queued")

    def test_repair_token_and_stopped_project_rejected_atomically(self):
        job, project = self.generation_for_repair()
        options = {"method": "solid_voxel"}
        self.set_task(token="stale")
        snapshot = store.status(self.root, "q")
        with self.assertRaisesRegex(ValueError, "current attempt"):
            self.edit("repair", task="generation", changes={"attempt": 1, "options": options})
        self.assertEqual(store.status(self.root, "q"), snapshot)
        self.set_task(token="first")
        project["status"] = "stopped"
        atomic(flow.folder(self.root, job) / "project.json", project)
        snapshot = store.status(self.root, "q")
        with self.assertRaisesRegex(ValueError, "current attempt"):
            self.edit("repair", task="generation", changes={"attempt": 1, "options": options})
        self.assertEqual(store.status(self.root, "q"), snapshot)

    def test_repair_retry_skips_superseded_but_manual_does_not(self):
        job, project = self.generation_for_repair()
        options = {"method": "solid_voxel"}
        self.edit("repair", task="generation", changes={"attempt": 1, "options": options})
        index = self.state()[0]["index"]
        project.update(status="failed")
        project["history"].extend([
            {"stage": "repair", "index": index, "attempt": 2, "decision": "failed",
             "queue_token": "current", "repair_source": 1},
            {"stage": "repair", "index": index, "attempt": 3, "decision": "superseded",
             "queue_token": "later", "repair_source": 1},
        ])
        atomic(flow.folder(self.root, job) / "project.json", project)
        self.set_task(state="failed", token="current", attempt=2)
        snapshot = store.status(self.root, "q")
        with self.assertRaisesRegex(ValueError, "current attempt"):
            self.edit("repair", task="generation", changes={"attempt": 2, "options": options})
        self.assertEqual(store.status(self.root, "q"), snapshot)
        self.edit("retry", task="generation")
        self.assertEqual((self.state()[0]["repair_source"], self.state()[0]["repair_after"]), (1, 2))

    def test_stale_repair_retry_and_regeneration(self):
        job, project = self.generation_for_repair()
        options = {"method": "solid_voxel"}
        self.edit("repair", task="generation", changes={"attempt": 1, "options": options})
        project["history"].append({"stage": "repair", "index": self.state()[0]["index"],
                                   "attempt": 2, "decision": "failed", "queue_token": "other",
                                   "repair_source": 1})
        atomic(flow.folder(self.root, job) / "project.json", project)
        self.set_task(state="failed", token="stale")
        snapshot = store.status(self.root, "q")
        with self.assertRaisesRegex(ValueError, "no longer matches"):
            self.edit("retry", task="generation")
        self.assertEqual(store.status(self.root, "q"), snapshot)
        self.edit("retry", task="generation", changes={"regenerate": True})
        task = self.state()[0]
        self.assertEqual(task["state"], "queued")
        self.assertTrue({"repair", "repair_source", "repair_after"}.isdisjoint(task))

    def test_legacy_review_default_and_update_waiting_inputs(self):
        item = plan.expand(self.root, self.job, {})[0]
        self.edit("add", items=[item])
        self.assertFalse(self.state()[0]["require_review"])
        with store.transaction(self.root) as (state, _):
            task = state["queues"]["q"]["tasks"][0]
            del task["require_review"]
            task.update(waiting_inputs="file", repair_cursor=5)
        self.edit("update", task=item["id"], changes={"priority": 2})
        self.assertTrue(self.state()[0]["require_review"])
        self.assertEqual(self.state()[0]["waiting_inputs"], "file")
        self.edit("update", task=item["id"], changes={"inputs": {}, "require_review": False, "repairs": []})
        task = self.state()[0]
        self.assertFalse(task["require_review"])
        self.assertNotIn("waiting_inputs", task)
        self.assertEqual(task["repair_cursor"], 0)

    def test_update_graph_failure_rolls_back_snapshot_and_log(self):
        items = plan.expand(self.root, self.job, {})
        self.edit("add", items=items)
        snapshot = store.status(self.root, "q")
        events = store.history(self.root, "q")
        with self.assertRaisesRegex(ValueError, "requires"):
            self.edit("update", task=items[0]["id"], changes={"depends": ["absent"], "priority": 100})
        self.assertEqual(store.status(self.root, "q"), snapshot)
        self.assertEqual(store.history(self.root, "q"), events)

    def test_approval_superseded_invalidates_done(self):
        task = {"id": "part", "state": "done", "stage": "generate", "index": 1, "attempt": 2}
        events = []
        scheduler.reconcile(self.root, "q", task, lambda *a, **k: events.append(k),
                            {"history": [{"index": 1, "attempt": 2, "decision": "superseded"}]})
        self.assertEqual(task["state"], "failed")
        self.assertIn("Approval superseded", task["reason"])
        self.assertEqual(len(events), 1)
