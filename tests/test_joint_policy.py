import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).parent.parent/'src/stack3d/quality'))
from joint_policy import decide
from importlib import import_module
promoter=import_module("promote-joint")
promote=promoter.promote

def pose(n=0, affected=0, strain=.25):
    return {'pairs':n,'faces':200,'affected':affected,'strain':strain}

class JointTests(unittest.TestCase):
    def setUp(self):
        self.clear=[pose() for _ in range(7)]
        self.severe=[pose()] + [pose(28,22,.55)]*3 + self.clear[4:]

    def test_clean(self):
        self.assertEqual(decide(self.clear)[0],'keep')

    def test_single_pose_glitch(self):
        self.assertEqual(decide(self.clear[:6]+self.severe[2:3],self.clear)[0],'review')

    def test_severe_with_no_candidate(self):
        self.assertEqual(decide(self.severe)[0],'review')

    def test_severe_fixed(self):
        self.assertEqual(decide(self.severe,self.clear)[0],'eligible')

    def test_candidate_with_remaining_collision_or_stretch(self):
        for row in (pose(1,2),pose(strain=.80)):
            self.assertEqual(decide(self.severe,self.clear[:5]+[row]+self.clear[6:])[0],'review')

    def test_already_intersecting_at_rest(self):
        self.assertEqual(decide(self.severe[1:2]+self.severe[1:],self.clear)[0],'review')

    def test_candidate_promotion_checks_engine_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as d:
            src,cand,report,out=[Path(d)/x for x in ('ref.glb','cand.glb','report.json','out.glb')]
            src.write_bytes(b'original')
            cand.write_bytes(b'candidate')
            doc=dict(schema=1,status='eligible',source_sha256=hashlib.sha256(src.read_bytes()).hexdigest(),
                     candidate_sha256=hashlib.sha256(cand.read_bytes()).hexdigest())
            report.write_text(json.dumps(doc))
            with patch.object(promoter,'compare_files',return_value={'status':'failed'}):
                with self.assertRaises(ValueError):
                    promote(src,cand,report,out,'godot')
            self.assertFalse(out.exists())
            with patch.object(promoter,'compare_files',return_value={'status':'passed'}):
                self.assertTrue(promote(src,cand,report,out,'godot'))
                with self.assertRaises(FileExistsError):
                    promote(src,cand,report,out,'godot')
                cand.write_bytes(b'changed')
                with self.assertRaises(ValueError):
                    promote(src,cand,report,out,'godot')
            self.assertEqual(out.read_bytes(),b'candidate')
            self.assertEqual(src.read_bytes(),b'original')
