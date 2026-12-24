import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw
from stack3d.platform import cli, flow, multiview
from stack3d.platform.queue import scheduler, plan, store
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

    def test_inferred_previews_resampled_preserving_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve(); cli.init(root); path=root/'candidate'; path.mkdir(); previous=root/'prior'; previous.mkdir()
            def image(p,n):
                im=Image.new('RGBA',(n,n)); ImageDraw.Draw(im).rectangle((n//4,n//4,3*n//4,3*n//4), fill='red'); im.save(p)
            image(root/'imports/front.png',1024)
            files={}
            for k in multiview.ANGLES:
                p=previous/(k+'.png'); image(p,512); files[k]=str(p)
            framing=previous/'framing.json'; atomic(framing,{}); files['framing']=str(framing)
            prior={'decision':'revise','index':0,'inputs_from':[],'files':files,'digests':{k:digest(Path(v)) for k,v in files.items()}}
            state={'history':[prior,{'stage':'generate','attempt':2,'index':0,'inputs_from':[]}]}
            inputs={'views':{'reason':'test','images':{'front':{'file':'front.png','origin':'observed'}},'infer_from':1}}
            result,_=multiview.prepare(root,path,state,inputs,{})
            from stack3d.storage import read
            row=read(result['reference_set'])['views']['side']
            self.assertEqual(row['origin'],'inferred'); self.assertEqual(row['original_sha256'],prior['digests']['side'])
            self.assertEqual(row['normalized_size'],[1024,1024]); self.assertTrue(row['resampled'])
            self.assertEqual(digest(Path(files['side'])),prior['digests']['side'])
            self.assertEqual(row['sha256'],digest(result['reference_side']))

    def test_scored_winner_must_have_complete_view_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve(); cli.init(root); (root/'imports/ref.png').write_bytes(b'fixture')
            job=flow.create(root,'fixture','ref.png',target='mesh')['id']; s=flow.load(root,job); i=next(i for i,x in enumerate(s['plan']) if x['stage']=='generate'); f=flow.folder(root,job)
            files={}
            for key in ('asset','front','back','side','threequarter','reference_set'):
                p=f/(key+'.txt'); p.write_text('fixture'); files[key]=str(p)
            a={**s['plan'][i],'attempt':1,'index':i,'decision':'pending','files':files,'digests':{k:digest(Path(v)) for k,v in files.items()},'inputs_from':[]}
            s.update(index=i,status='review',history=[a]); atomic(f/'project.json',s)
            scores={x:95 for x in ('identity','silhouette','surface','fit')}; flow.review(root,job,1,'revise','first',scores=scores,explore=True)
            s=flow.load(root,job); s['history'].append({**a,'attempt':2}); s['status']='review'; atomic(f/'project.json',s)
            views={k:{'pass':True,'geometry':'yes','texture':'yes'} for k in multiview.ANGLES}; views.update(joins='ok',unverified='none')
            flow.review(root,job,2,'approve','second',scores={k:90 for k in scores},views=views)
            self.assertEqual([x['decision'] for x in flow.load(root,job)['history']],['revise','approve'])

    def test_retry_repair_keeps_original_and_refreshes_authorization(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve(); cli.init(root); (root/'imports/ref.png').write_bytes(b'fixture')
            job=flow.create(root,'fixture','ref.png',target='mesh')['id']; s=flow.load(root,job); i=next(i for i,x in enumerate(s['plan']) if x['stage']=='generate'); f=flow.folder(root,job)
            p=f/'asset.glb'; p.write_bytes(b'fixture')
            earlier={**s['plan'][i],'attempt':1,'index':i,'decision':'revise','files':{'asset':str(p)},'digests':{'asset':digest(p)},'inputs_from':[],'queue_token':'old'}
            failed={**s['plan'][i],'attempt':2,'index':i,'decision':'failed','files':{},'inputs_from':[],'queue_token':'failed','repair_source':1}
            s.update(index=i,status='failed',history=[earlier,failed]); atomic(f/'project.json',s)
            t={'id':'body','job':job,'index':i,'stage':'generate','state':'failed','repair':{'method':'patch'},'repair_after':1,'token':'failed','before':2,'depends':[],'requires':[],'repairs':[],'resources':{'cpu':1,'ram_mib':1,'gpu':0,'vram_mib':0},'priority':0,'timeout_seconds':0}
            with store.transaction(root) as (state,event): state['queues']['q']={'mode':'running','tasks':[t]}
            q=plan.edit(root,'q','retry',task='body'); claim=q['tasks'][0]; claim['before']=2
            self.assertEqual((claim['repair_source'],claim['repair_after']),(1,2))
            with patch.object(flow.branches,'select'), patch('stack3d.platform.worker.work_once'):
                result=flow.start(root,job,repair=claim['repair'],claim=claim,sync=True)
            self.assertEqual(result['last_attempt']['repair_source'],1)

    def test_paused_queue_reconciles_pending_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            t={'id':'body','job':'fixture','index':0,'stage':'generate','state':'review','token':'tok','repair_cursor':0,'resources':{}}
            with store.transaction(root) as (state,event): state['queues']['q']={'mode':'paused','tasks':[t]}
            s={'status':'review','history':[{'index':0,'stage':'generate','decision':'pending','attempt':1,'queue_token':'tok','files':{'asset':'fixture'}}]}
            with patch.object(scheduler.flow,'reconcile',return_value=s),patch.object(scheduler.runtime,'capacity',return_value={}):
                self.assertTrue(scheduler.tick(root))
                s['history'][0]['decision']='approve'; s['status']='ready'
                self.assertFalse(scheduler.tick(root))
            self.assertEqual(store.status(root)['queues']['q']['tasks'][0]['state'],'done')

    def test_wtivo_final_limit_contract(self):
        from stack3d.adapters.pixelartistry.budget_policy import accepted_cap
        self.assertEqual(accepted_cap({'backend':'wtivo','target_triangles':2400,'final_triangle_limit':2520}),2520)
        self.assertEqual(accepted_cap({'backend':'cumesh','target_triangles':4500,'effective_triangle_budget':9000,'final_triangle_limit':9000}),9000)
        with self.assertRaises(ValueError):
            accepted_cap({'backend':'wtivo','target_triangles':2400,'final_triangle_limit':9999})
