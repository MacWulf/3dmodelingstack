import unittest
from stack3d.adapters.pixelartistry.budget_policy import resolve_budget, trial_budgets, severe, improves
from stack3d.adapters.pixelartistry.graph_compile import substitute_remesh
from test_remesh import fixture


class BudgetPolicyTests(unittest.TestCase):
    def test_default_and_explicit(self):
        self.assertEqual(resolve_budget("head", "cumesh"), (4500, 19000))
        self.assertEqual(resolve_budget("body", "cumesh"), (19000, 19000))
        self.assertEqual(resolve_budget("head", "cumesh", 12000), (12000, 12000))
        self.assertEqual(resolve_budget("head", "cumesh", 9000, 20000), (9000, 20000))
        self.assertEqual(resolve_budget("head", "cgal", 15000), (15000, 15000))
        self.assertEqual(resolve_budget("hand", "wtivo", 3500), (3500, 3500))
        self.assertEqual(trial_budgets(4500, 19000), [4500, 9000, 19000])
        self.assertEqual(trial_budgets(9000, 10000), [9000, 10000])
        self.assertEqual(trial_budgets(9000, 9000), [9000])

    def test_invalid_budget(self):
        for target, cap in [(True, None), (1, None), (9000, 5000), (1000, 500001), (2500.5, None)]:
            with self.assertRaises(ValueError):
                resolve_budget("head", "cumesh", target, cap)
        with self.assertRaises(ValueError):
            resolve_budget("head", "cgal", 4500, 19000)
        with self.assertRaises(ValueError):
            resolve_budget("head", "wtivo", 4500, 19000)

    def test_measurement_gate(self):
        bad = dict(surface_p95=.07, intersection_fraction=.26, boundary_length=17, surface_max=.14, nonmanifold_edges=0)
        good = dict(surface_p95=.02, intersection_fraction=.05, boundary_length=12, surface_max=.03, nonmanifold_edges=0)
        clean = dict(surface_p95=.005, intersection_fraction=.01, boundary_length=.1)
        self.assertTrue(severe(bad)); self.assertFalse(severe(clean))
        self.assertFalse(severe({**bad, "intersection_fraction":None}))
        self.assertTrue(improves(bad, good))
        self.assertFalse(improves(bad, {**good, "boundary_length":30}))
        self.assertFalse(improves(bad, {**good, "nonmanifold_edges":1}))
        self.assertFalse(improves(bad, {**good, "surface_max":.2}))
        self.assertFalse(improves(bad, {**good, "surface_p95":None}))
        self.assertFalse(improves(bad, bad))

    def test_graph_forwards_exact_budgets(self):
        graph = substitute_remesh(fixture(), "cumesh", 4500, "head", max_target=19000)
        node = next(n for n in graph["nodes"] if n["id"]==327)
        self.assertEqual(node["widgets_values"], ["cumesh", 1024, 4500, "head", 19000])
    def test_mcp_step_pins_override(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from stack3d.platform import cli, flow
        from stack3d.platform.stages import Stage
        from stack3d.storage import atomic
        with tempfile.TemporaryDirectory() as work:
            root = Path(work).resolve()
            cli.init(root)
            (root/'imports'/'ref.png').write_bytes(b'fixture')
            job = flow.create(root, 'fixture', 'ref.png', target='mesh', parts=['head'])['id']
            state = flow.load(root, job)
            state['index'] = next(i for i,s in enumerate(state['plan']) if s['stage']=='part')
            state['status'] = 'ready'
            atomic(flow.folder(root,job)/'project.json',state)
            with patch.object(flow, 'reconcile', side_effect=lambda r,j,**kw:flow.load(r,j)), patch.object(flow,'missing',return_value=[]), patch('stack3d.platform.worker.work_once'):
                status = flow.status(root,job)
                self.assertEqual(status['input_suggestions']['triangle_budget'],4500)
                self.assertEqual(status['input_suggestions']['max_triangle_budget'],19000)
                with self.assertRaises(ValueError):
                    flow.start(root,job,{'triangle_budget':20000,'max_triangle_budget':19000},sync=True)
                result=flow.start(root,job,{'triangle_budget':8500,'max_triangle_budget':17000},sync=True)
                attempt=result['last_attempt']
                self.assertEqual((attempt['triangles'],attempt['max_triangle_budget']),(8500,17000))
                self.assertEqual(Stage(root,Path(work),flow.load(root,job),'part',{}, {},lambda args:None).budget_args(),['-TriangleBudget',8500,'-MaxTriangleBudget',17000])

    def test_failed_recovery_keeps_valid_measured_candidate(self):
        from stack3d.adapters.pixelartistry.budget_policy import select_candidate
        from unittest.mock import Mock
        stats=dict(budget=4500,surface_p95=.07,intersection_fraction=.26,boundary_length=17)
        simplify=Mock(side_effect=['valid', RuntimeError('invalid trial')])
        measure=Mock(return_value=stats)
        low, selected, attempts=select_candidate('high',4500,19000,simplify,measure)
        self.assertEqual((low,selected),('valid',stats))
        self.assertEqual(attempts,[stats,{'budget':9000,'error':'RuntimeError'}])
        with self.assertRaises(RuntimeError):
            select_candidate('high',4500,19000,Mock(side_effect=RuntimeError('first trial failed')),measure)

    def test_body_repair_target_separate_from_final_cap(self):
        from stack3d.adapters.pixelartistry.budget_policy import body_repair_target
        self.assertEqual(body_repair_target(None,19000),15000)
        self.assertEqual(body_repair_target(None,6000),6000)
        self.assertEqual(body_repair_target(None,525000),15000)
        self.assertEqual(body_repair_target(500000,525000),500000)
        self.assertEqual(body_repair_target(17000,19000),17000)
        for target,ceiling in [(525000,525000),(19001,19000),(True,19000)]:
            with self.assertRaises(ValueError):
                body_repair_target(target,ceiling)
