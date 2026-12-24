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
from stack3d.platform import catalog, cli, flow, worker, planning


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

    def test_auto_discovery_does_not_invalidate_saved_projects(self):
        path = self.root / "settings.json"
        atomic(path, {"blender": "blender", "previews": False})
        with patch.object(catalog, "find_blender", return_value="blender"):
            job = flow.create(self.root, "verify", "source.glb", "mesh", "mesh")["id"]
            flow.approve(self.root, job)
        with patch.object(catalog, "find_blender", return_value="new-install"):
            self.assertEqual(self.step(job)["status"], "review")
        other = self.create()
        flow.approve(self.root, other)
        atomic(path, {"blender": "explicit-path", "previews": False})
        with self.assertRaisesRegex(ValueError, "Runtime changed"):
            self.step(other)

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

    def test_repair_retry_bakes_from_original_rejected_generation(self):
        job = self.create()
        flow.approve(self.root, job)
        source = self.step(job)["last_attempt"]["files"]["asset"]
        self.review(job, 1, "revise")
        def repair(original, path, options):
            (path / "asset.glb").write_bytes(Path(original).read_bytes())
            atomic(path / "technical.json", {})
        with patch.object(worker.Blender, "repair", side_effect=repair) as mock:
            for n in (2, 3):
                result = flow.start(self.root, job, repair={"method":"solid_voxel"}, sync=True)
                self.assertEqual(result["status"], "review")
                self.assertEqual(mock.call_args.args[0], source)
                self.review(job, n, "revise")

    def test_default_and_optional_order(self):
        result = flow.plan(
            self.root,
            extras=["split", "joint", "contacts", "detail", "physics"],
            overrides={"rig": "unirig"},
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
        with patch.object(flow.dispatch, "launch", return_value=42):
            flow.start(self.root, job)
        with self.assertRaises(ValueError):
            flow.recover(self.root, job)
        with self.assertRaises(ValueError):
            self.step(job)
        s = flow.load(self.root, job)
        s["history"][0]["dispatched"] = time.time() - 60
        atomic(work / "project.json", s)
        with FileLock(str(work / "worker.lock")), self.assertRaises(ValueError):
            flow.recover(self.root, job)
        self.assertEqual(flow.recover(self.root, job)["status"], "failed")
        self.assertEqual(self.step(job)["attempts"], 2)

    def test_entered_worker_recovers_immediately_and_does_not_replay(self):
        job = self.create()
        flow.approve(self.root, job)
        with patch.object(flow.dispatch, "launch", return_value=42):
            flow.start(self.root, job)
        work = flow.folder(self.root, job)
        s = flow.load(self.root, job)
        s["history"][0]["worker_entered"] = time.time()
        atomic(work / "project.json", s)
        with FileLock(str(work / "worker.lock")):
            self.assertEqual(flow.status(self.root, job)["status"], "running")
        recovered = flow.status(self.root, job)
        self.assertEqual(recovered["status"], "failed")
        self.assertTrue(recovered["last_attempt"]["interrupted"])
        self.assertEqual(flow.recover(self.root, job)["attempts"], 1)

    def test_dispatch_error_is_a_finished_attempt(self):
        job = self.create()
        flow.approve(self.root, job)
        with patch.object(
            flow.dispatch, "launch", side_effect=OSError("test dispatch error")
        ):
            s = flow.start(self.root, job)
        self.assertEqual(s["status"], "failed")
        self.assertEqual(s["attempts"], 1)
        self.assertIn("test dispatch error", s["last_attempt"]["error"])

    def test_missing_dependency_no_charge(self):
        job = self.create()
        flow.approve(self.root, job)
        self.adapter.unlink()
        with self.assertRaises(ValueError):
            self.step(job)
        self.assertEqual(flow.status(self.root, job)["attempts"], 0)

    def test_part_order_and_swappable_generators(self):
        plan = flow.plan(
            self.root,
            target="mesh",
            parts=["glasses", "hand"],
            overrides={"part:hand": "alternate"},
            quality="high",
        )
        self.assertEqual(
            [x["stage"] for x in plan],
            [
                "prepare",
                "generate",
                "isolate",
                "part",
                "isolate",
                "part",
                "assemble",
                "verify",
            ],
        )
        self.assertEqual(plan[3]["quality"]["steps"], 25)
        self.assertEqual(plan[5]["component"], "alternate")
        for parts in (["hand", "hand"], ["../bad"], ["body"]):
            with self.assertRaises(ValueError):
                flow.plan(self.root, parts=parts)
        with self.assertRaises(ValueError):
            flow.plan(self.root, parts=["head"], extras=["split"])

    def test_fallback_is_planned_and_explicit_choice_wins(self):
        with patch.object(
            planning,
            "missing",
            side_effect=lambda spec, *_: ["no WSL"] if spec["id"] == "unirig" else [],
        ):
            auto = flow.plan(self.root, source="mesh")
            self.assertEqual(auto[0]["component"], "blender-humanoid")
            self.assertIn("no WSL", auto[0]["fallback_reasons"])
            self.assertEqual(auto[1]["required"], [])
            explicit = flow.plan(self.root, source="mesh", overrides={"rig": "unirig"})
            self.assertEqual(explicit[0]["stage"], "skeleton")

    def test_revisit_does_not_regenerate_sibling(self):
        with (
            patch.object(flow, "missing", return_value=[]),
            patch.object(worker, "missing", return_value=[]),
        ):
            job = flow.create(
                self.root,
                "test",
                "source.glb",
                "mesh",
                "mesh",
                parts=["glasses", "hand"],
            )["id"]
            flow.approve(self.root, job)
            for i in [1, 2]:
                s = flow.start(self.root, job, {"file": "source.glb"}, sync=True)
                self.assertEqual(s["asset"], s["file"])
                self.review(job, i)

            def fake(stage):
                file = stage.path / "assembly.glb"
                fixture(file)
                return {"asset": file}

            with patch.object(worker.Stage, "execute", autospec=True, side_effect=fake):
                flow.start(self.root, job, {"fit": {}}, sync=True)
            s = flow.reopen_part(self.root, job, 3, "glasses", "Wrong frame width")
            self.assertEqual(s["step"]["part"], "glasses")
            flow.start(self.root, job, {"file": "source.glb"}, sync=True)
            s = self.review(job, 4)
            self.assertEqual(s["step"]["stage"], "assemble")
            self.assertIn("v002", s["part_files"]["hand"])
            self.assertIn("v004", s["part_files"]["glasses"])

    def test_restore_better_scored_candidate(self):
        job = self.create()
        flow.approve(self.root, job)

        def synthetic(root, path, s):
            files = {}
            for key in ("front", "back", "side", "threequarter", "asset"):
                p = path / key
                p.write_bytes(b"synthetic evidence")
                files[key] = str(p)
            return files

        with patch.object(worker, "execute", side_effect=synthetic):
            self.step(job)
            score = dict.fromkeys(["identity", "silhouette", "surface", "fit"], 90)
            self.assertEqual(
                flow.review(
                    self.root,
                    job,
                    1,
                    "revise",
                    "Synthetic A",
                    scores=score,
                    explore=True,
                )["status"],
                "revise",
            )
            self.step(job)
            s = flow.review(
                self.root,
                job,
                2,
                "revise",
                "Synthetic B",
                scores=score,
                defects=["gap"],
            )
            self.assertEqual(s["last_attempt"]["restored"], 1)
            self.assertIn("v001", s["asset"])

    def test_adapter_receives_crop_and_never_promotes_a_part_to_body(self):
        folder = self.root / "piece"
        folder.mkdir()
        state = {
            "history": [
                {"files": {"crop_hand": "approved.png"}, "decision": "approve"},
                {"part": "hand", "decision": "pending"},
            ],
            "source": "image",
            "file": "original.png",
            "brief": "test",
        }
        with patch.object(worker, "run"):
            worker.adapter(self.spec, folder, state, {})
        brief = catalog.read(folder / "brief.json")
        self.assertEqual(brief["references"], ["approved.png"])
        self.assertIsNone(brief["source"])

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
