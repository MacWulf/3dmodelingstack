"""Characterize the integrity and approval boundaries split out of the workflow."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from stack3d.platform import evidence, multiview, worker
from stack3d.storage import digest, read


class ReviewEvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.scores = dict.fromkeys(('identity', 'silhouette', 'surface', 'fit'), 90)

    def candidate(self, number, *, reference='same', score=90):
        path = self.root / str(number)
        path.mkdir()
        files = {}
        for name in (*multiview.REVIEW_VIEWS, 'reference_set'):
            item = path / name
            item.write_text(reference if name == 'reference_set' else name)
            files[name] = str(item)
        views = {name: {'pass': True, 'geometry': 'seen', 'texture': 'seen'} for name in multiview.ANGLES}
        views.update(joins='seen', unverified='none')
        return {'attempt': number, 'stage': 'generate', 'index': 0, 'decision': 'revise',
                'inputs_from': ['source'], 'scores': dict.fromkeys(self.scores, score), 'defects': [],
                'files': files, 'digests': {k: digest(Path(v)) for k, v in files.items()},
                'view_findings': views}

    def test_scoring_requires_all_views(self):
        self.assertEqual(set(multiview.REVIEW_VIEWS), set(multiview.ANGLES))
        a = self.candidate(1)
        evidence.validate_visual_scores(a, self.scores)
        del a['files']['back']
        with self.assertRaisesRegex(ValueError, 'Enable previews'):
            evidence.validate_visual_scores(a, self.scores)

    def test_reference_input_and_repair_boundaries(self):
        a = self.candidate(1)
        different_ref = self.candidate(2, reference='different', score=99)
        different_input = self.candidate(3, score=99)
        different_input['inputs_from'] = ['different']
        different_repair = self.candidate(4, score=99)
        different_repair['repair_source'] = 1
        self.assertEqual(evidence.comparable_candidates([a,different_ref,different_input,different_repair], a), [a])

    def test_exploration_and_failed_evidence_never_win(self):
        good = self.candidate(1)
        corrupted = self.candidate(2, score=99)
        Path(corrupted['files']['front']).write_text('tampered')
        incomplete = self.candidate(3, score=99)
        del incomplete['view_findings']['side']
        missing = self.candidate(4, score=99)
        del missing['files']['side']
        history = [good,corrupted,incomplete,missing]
        self.assertIsNone(evidence.select_scored_candidate(history,good,False))
        self.assertIs(evidence.select_scored_candidate(history,good,True),good)

    def test_rank_minimum_first_then_sum(self):
        a = self.candidate(1)
        b = self.candidate(2,score=95)
        b['scores']['fit'] = 89
        c = self.candidate(3)
        c['scores']['identity'] = 91
        self.assertIs(evidence.select_scored_candidate([a,b,c],a,True),c)


class WorkerEvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.attempt = self.root/'attempt'
        self.attempt.mkdir()

    def test_output_must_be_contained(self):
        outside = self.root/'not-an-output.json'
        outside.write_text('{}')
        with self.assertRaisesRegex(ValueError,'Invalid output'):
            worker._validate_outputs(self.attempt,'generate',{'asset':outside})

    def test_anatomy_failure_requires_explicit_review(self):
        files = {'asset':self.attempt/'rig.glb'}
        state = {'index':0,'plan':[{'stage':'rig'},{'stage':'animate'}]}
        with patch.object(worker.shutil,'which',return_value='/fixture/blender'), patch.object(worker,'run',side_effect=RuntimeError('bad anatomy')):
            worker._collect_anatomy(self.attempt,state,'rig',{'blender':'blender'},files)
        report = read(files['anatomy'])
        for key in ('bone_map','plane'):
            self.assertEqual(report[key]['status'],'review')
            self.assertIsNone(report[key]['value'])
            self.assertIn('bad anatomy',report[key]['reason'])
