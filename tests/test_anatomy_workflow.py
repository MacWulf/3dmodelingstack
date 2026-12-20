from pathlib import Path
import tempfile
import unittest

from stack3d.orchestrator import atomic
from stack3d.platform import flow


class TestAnatomyWorkflow(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.rig = str(self.root / "character.glb")
        Path(self.rig).write_bytes(b"fixture")
        self.report = self.root / "anatomy.json"
        self.map = {"bone_a": "pelvis", **{f"bone_{i}": f"joint_{i}" for i in range(21)}}
        self.plane = {"point": [0, 0, 1], "normal": [0, 0, 1], "tolerance": 1e-5}
        self.rig_attempt = {
            "decision": "approve", "index": 0,
            "files": {"asset": self.rig, "anatomy": str(self.report)}, "digests": {},
        }
        self.state = {"index": 1, "history": [self.rig_attempt]}
        self.write_report()
        self.animate = {"stage": "animate", "component": "retarget", "required": ["bone_map"]}
        self.split = {"stage": "split", "component": "coherent", "required": ["plane"]}

    def write_report(self, confidence=0.91):
        atomic(self.report, {"schema_version": 1, "bone_map": {
            "status": "candidate", "confidence": confidence, "value": {"map": self.map},
            "reason": "Biped symmetry and chain topology",
        }, "plane": {
            "status": "candidate", "confidence": confidence, "value": self.plane,
            "reason": "Single closed section",
        }})
        self.rig_attempt["digests"] = {k:flow.digest(Path(v)) for k,v in self.rig_attempt["files"].items()}

    def test_only_high_confidence_on_approved_current_asset(self):
        self.assertEqual(flow.anatomy_input(self.state, self.animate)[1]["value"]["map"], self.map)
        self.assertEqual(flow.anatomy_input(self.state, self.split)[1]["value"], self.plane)
        self.write_report(0.65)
        self.assertEqual(flow.anatomy_input(self.state, self.animate)[1]["status"], "review")

    def test_rejected_automatic_attempt_demands_manual_and_evidence_hash_is_checked(self):
        self.state["history"].append({"decision":"revise","index":1,"automatic_inputs_used":["bone_map"]})
        self.assertEqual(flow.anatomy_input(self.state, self.animate)[1]["status"], "review")
        self.report.write_text('{"tampered": true}')
        with self.assertRaisesRegex(ValueError, "Changed evidence"):
            flow.anatomy_input(self.state, self.split)

    def test_source_change_never_reuses_previous_plane(self):
        self.state["history"].append({"decision":"approve","index":1,"files":{"asset":"second.glb"}})
        self.assertEqual(flow.anatomy_input(self.state, self.split)[1]["status"], "review")

    def test_auto_motion_requires_real_motion_and_clean_metrics(self):
        p = self.root / "deformation.json"
        step = {"stage":"animate","automatic_inputs_used":["bone_map"],"files":{"deformation":str(p)}}
        for warning, motion, stretch, should_block in [
            ([],0.1,0,False),([],0,0,True),([],0.1,3,True),(["body"],0.1,0,True),
        ]:
            atomic(p,{"warnings":warning,"meshes":{"body":{
                "peak_motion_by_height":motion,"edges_above_2x":stretch,"unweighted":0}}})
            self.assertEqual(bool(flow.automatic_review_block(step)),should_block)
        step["automatic_inputs_used"] = []
        self.assertIsNone(flow.automatic_review_block(step))
