import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw
from stack3d.platform import cli, flow, multiview
from stack3d.platform.queue import scheduler
from stack3d.storage import atomic, digest


class IntegratedRepairs(unittest.TestCase):
    def test_selected_recovery_budget_survives_part_repair(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work).resolve()
            cli.init(root)
            (root / 'imports/ref.png').write_bytes(b'fixture')
            job = flow.create(root, 'fixture', 'ref.png', target='mesh', parts=['head'])['id']
            state = flow.load(root, job)
            index = next(i for i, step in enumerate(state['plan']) if step['stage'] == 'part')
            folder = flow.folder(root, job)
            prior = folder / 'v001'
            prior.mkdir()
            piece = prior / 'piece.glb'; piece.write_bytes(b'fixture')
            remesh = prior / 'remesh.json'; atomic(remesh, {'effective_triangle_budget': 17000})
            state.update(index=index, status='revise', history=[{
                **state['plan'][index], 'attempt': 1, 'index': index, 'decision': 'revise',
                'triangles': 8500, 'max_triangle_budget': 17000,
                'files': {'piece': str(piece), 'remesh': str(remesh)},
                'digests': {'piece': digest(piece), 'remesh': digest(remesh)}, 'inputs_from': []
            }])
            atomic(folder / 'project.json', state)
            with patch.object(flow, 'reconcile', side_effect=lambda r,j,**kw: flow.load(r,j)), patch.object(flow, 'check_files'), patch('stack3d.platform.worker.work_once'):
                result = flow.start(root, job, repair={'method':'patch'}, sync=True)
            self.assertEqual(result['last_attempt']['triangles'], 17000)
            self.assertEqual(result['last_attempt']['repair_source'], 1)

    def test_queue_dispatch_does_not_replay_generation_budget_on_repair(self):
        task = {'stage':'part', 'job':'j', 'inputs':{'triangle_budget':19000}, 'repair':{'method':'patch'}}
        with patch.object(flow, 'start') as start:
            scheduler.launch(Path('.'), 'q', task)
        start.assert_called_once_with(Path('.'), 'j', {}, repair=task['repair'], claim=task)

    def test_view_gate_requires_all_geometry_texture_and_join_findings(self):
        a = {'stage':'part', 'repair_source':1, 'files':{k:k for k in multiview.ANGLES}}
        with self.assertRaisesRegex(ValueError,'geometry'):
            multiview.approval_gate(a)
        a['view_findings'] = {k: {'pass': True,'geometry':'valid','texture':'valid'} for k in multiview.ANGLES}
        with self.assertRaisesRegex(ValueError,'joins'):
            multiview.approval_gate(a)
        a['view_findings'].update(joins='unchanged', unverified='hidden surface')
        multiview.approval_gate(a)
        a['view_findings']['side']['pass'] = False
        with self.assertRaisesRegex(ValueError,'side'):
            multiview.approval_gate(a)

    def test_calibration_rejects_misaligned_views(self):
        spec = multiview.ViewSet.model_validate({'reason':'depth','images':{
            'front':{'file':'f.png','origin':'observed','landmarks':{'join':[.2,.3]}},
            'back':{'file':'b.png','origin':'observed','landmarks':{'join':[.2,.3]}}
        }})
        with self.assertRaisesRegex(ValueError,'handedness'):
            multiview.calibration(spec)
        spec.images['back'].landmarks['join'] = (.8,.3)
        multiview.calibration(spec)

    def test_multiview_strategy_never_silently_claims_native_synthesis(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve(); cli.init(root); path=root/'candidate'; path.mkdir()
            for k in ('front','side'):
                im=Image.new('RGBA',(64,64)); ImageDraw.Draw(im).rectangle((10,10,50,50),fill='red'); im.save(root/'imports'/f'{k}.png')
            views={'reason':'depth', 'strategy':'auto', 'images':{k:{'file':k+'.png','origin':'observed','landmarks':{'center':[.5,.5]}} for k in ('front','side')}}
            state={'history':[{'stage':'part','attempt':1}]}
            files, route=multiview.prepare(root,path,state,{'views':views},{'builtin':True,'traits':[]})
            self.assertIsNone(route)
            self.assertIn('reference_set',files)
            views['strategy']='synthesis'
            with self.assertRaisesRegex(ValueError,'multiview adapter'):
                multiview.prepare(root,path,state,{'views':views},{'builtin':True,'traits':[]})

    def test_bundled_agent_guidance_utf8(self):
        from stack3d.platform.catalog import BASE
        for path in (BASE / "platform/skills").glob("*/SKILL.md"):
            self.assertIn("name: " + path.parent.name, path.read_text(encoding="utf-8-sig"))
