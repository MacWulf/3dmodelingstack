"""Offline contract, recovery and model substitution tests. No GPU or network."""

import json
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from filelock import FileLock

from stack3d.orchestrator import atomic
from stack3d.platform import catalog, cli, flow, worker


def fixture(path, external=False):
    # Minimal metadata for the structural gate. Native geometry is tested by self-test --native.
    doc = {
        "asset": {"version": "2.0"},
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "material": 0}]}],
        "accessors": [{"count": 3}],
        "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
    }
    if external:
        doc["images"] = [{"uri": "../outside.png"}]
    data = json.dumps(doc).encode()
    data += b" " * (-len(data) % 4)
    path.write_bytes(
        struct.pack("<4sIII4s", b"glTF", 2, 20 + len(data), len(data), b"JSON") + data
    )


class Platform(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        cli.init(self.root)
        atomic(self.root / "settings.json", {"previews": False})
        for module in (flow, catalog, worker):
            stub = patch.object(module, "gpu", return_value=[])
            stub.start()
            self.addCleanup(stub.stop)
        self.image = self.root / "imports/ref.png"
        self.image.write_bytes(b"synthetic adapter input")
        self.mesh = self.root / "imports/source.glb"
        fixture(self.mesh)
        self.adapter = self.root / "adapter test.py"
        self.adapter.write_text(
            "import sys,shutil,json\nassert json.load(open(sys.argv[1]))['stage']=='generate'\nshutil.copyfile(sys.argv[3],sys.argv[2])"
        )
        self.spec = {
            "id": "alternate",
            "stage": "generate",
            "version": "1",
            "network": False,
            "paid": False,
            "argv": [
                sys.executable,
                str(self.adapter),
                "{brief}",
                "{output}",
                str(self.mesh),
            ],
            "required_paths": [str(self.adapter)],
        }
        self.manifest = self.root / "adapter.json"
        atomic(self.manifest, self.spec)
        cli.manage(self.root, "install-component", self.manifest)

    def create(self, **kwargs):
        return flow.create(
            self.root,
            "fixture",
            "ref.png",
            target="mesh",
            overrides={"generate": "alternate"},
            **kwargs,
        )["id"]

    def step(self, job):
        return flow.start(self.root, job, sync=True)

    def review(self, job, n, decision="approve"):
        return flow.review(self.root, job, n, decision, "Synthetic fixture")

    def test_default_and_optional_order(self):
        result = flow.plan(
            self.root, extras=["split", "joint", "contacts", "detail", "physics"]
        )
        self.assertEqual(
            [x["stage"] for x in result],
            [
                "prepare",
                "generate",
                "detail",
                "skeleton",
                "rig",
                "animate",
                "split",
                "joint",
                "contacts",
                "physics",
                "verify",
            ],
        )
        self.assertEqual(flow.plan(self.root, "rigged")[0]["required"], ["bone_map"])
        with self.assertRaises(ValueError):
            flow.plan(self.root, "rigged", "mesh")
        with self.assertRaises(ValueError):
            flow.plan(self.root, overrides={"rig": "alternate"})
        with self.assertRaises(ValueError):
            flow.plan(self.root, "image", "mesh", ["physics"])

    def test_swap_pinning_and_rollback(self):
        pinned = flow.create(self.root, "old", "ref.png")["id"]
        job = self.create()
        with self.assertRaises(ValueError):
            self.step(job)
        flow.approve(self.root, job)
        self.assertEqual(self.step(job)["status"], "review")
        with self.assertRaises(ValueError):
            self.review(job, 2)
        with self.assertRaises(ValueError):
            flow.export(self.root, job)
        self.review(job, 1)
        with self.assertRaises(ValueError):
            catalog.select(self.root, "alternate", flow.load(self.root, job))
        self.assertEqual(self.step(job)["status"], "review")
        self.assertEqual(self.review(job, 2)["status"], "complete")
        self.assertTrue(Path(flow.export(self.root, job)["asset"]).is_file())
        catalog.select(self.root, "alternate", flow.load(self.root, job))
        self.assertEqual(flow.plan(self.root)[0]["component"], "alternate")
        self.assertEqual(
            flow.status(self.root, pinned)["step"]["component"], "pixelartistry"
        )
        with self.assertRaises(ValueError):
            cli.manage(self.root, "remove-component", "alternate")
        catalog.select(self.root)
        self.assertEqual(flow.plan(self.root)[0]["stage"], "prepare")
        cli.manage(self.root, "remove-component", "alternate")
        self.assertNotIn("alternate", catalog.catalog(self.root))
        self.assertTrue(self.adapter.exists())

    def test_retry_preserves_prior_version(self):
        job = self.create(max_attempts=2)
        flow.approve(self.root, job)
        previous = self.step(job)["last_attempt"]["files"]["asset"]
        self.assertEqual(self.review(job, 1, "revise")["status"], "revise")
        current = self.step(job)["last_attempt"]["files"]["asset"]
        self.assertNotEqual(previous, current)
        self.assertTrue(Path(previous).is_file())
        self.assertEqual(self.review(job, 2, "revise")["status"], "stopped")
        with self.assertRaises(ValueError):
            self.step(job)

    def test_fail_closed(self):
        for bad in (
            {"paid": True},
            {"network": True},
            {"id": "../x"},
            {"argv": ["sh", "{brief}", "{output}"]},
            {"builtin": True},
            {"stage": "verify"},
        ):
            with self.assertRaises(ValueError):
                catalog.validate({**self.spec, **bad})
        with self.assertRaises(ValueError):
            flow.create(self.root, "outside", "../adapter.json")
        fixture(self.mesh, True)
        with self.assertRaises(ValueError):
            flow.create(self.root, "external", "source.glb", "mesh", "mesh")
        with self.assertRaises(ValueError):
            flow.folder(self.root, "../outside")

    def test_changed_component_and_changed_evidence(self):
        job = self.create()
        flow.approve(self.root, job)
        atomic(self.root / "components/alternate.json", {**self.spec, "version": "2"})
        with self.assertRaises(ValueError):
            self.step(job)
        atomic(self.root / "components/alternate.json", self.spec)
        path = self.step(job)["last_attempt"]["files"]["asset"]
        Path(path).write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.review(job, 1)

    def test_running_worker_guard(self):
        job = self.create()
        flow.approve(self.root, job)
        work = flow.folder(self.root, job)
        with patch.object(flow.subprocess, "Popen") as proc:
            proc.return_value.pid = 42
            flow.start(self.root, job)
        with self.assertRaises(ValueError):
            flow.recover(self.root, job)
        with self.assertRaises(ValueError):
            self.step(job)
        s = flow.load(self.root, job)
        s["history"][0]["started"] = time.time() - 60
        atomic(work / "project.json", s)
        with FileLock(str(work / "worker.lock")), self.assertRaises(ValueError):
            flow.recover(self.root, job)
        self.assertEqual(flow.recover(self.root, job)["status"], "failed")
        self.assertEqual(self.step(job)["attempts"], 2)

    def test_missing_dependency_no_charge(self):
        job = self.create()
        flow.approve(self.root, job)
        self.adapter.unlink()
        with self.assertRaises(ValueError):
            self.step(job)
        self.assertEqual(flow.status(self.root, job)["attempts"], 0)

    def test_existing_provider_bridge(self):
        atomic(
            self.root / "providers.json",
            [
                {
                    **self.spec,
                    "id": "existing",
                    "kinds": ["character"],
                    "modes": ["image"],
                }
            ],
        )
        self.assertEqual(
            flow.plan(self.root, overrides={"generate": "existing"})[0]["component"],
            "existing",
        )

    def test_failing_adapter_never_promoted(self):
        job = self.create(max_attempts=1)
        flow.approve(self.root, job)
        self.adapter.write_text("raise SystemExit(3)")
        with patch.object(worker.traceback, "print_exc"):
            self.assertEqual(self.step(job)["status"], "stopped")
        with self.assertRaises(ValueError):
            catalog.select(self.root, "alternate", flow.load(self.root, job))

    def test_reject_wrong_input_type(self):
        job = flow.create(self.root, "start", "ref.png")["id"]
        flow.approve(self.root, job)
        with self.assertRaisesRegex(ValueError, "Supply inputs"):
            self.step(job)
        with self.assertRaises(ValueError):
            flow.start(self.root, job, repair={})
        self.assertEqual(flow.status(self.root, job)["attempts"], 0)
