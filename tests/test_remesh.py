import json
from pathlib import Path
import tempfile
import unittest
from stack3d.adapters.pixelartistry.graph_compile import substitute_remesh
from stack3d.adapters.pixelartistry.recipes import BUDGETS, quality
from stack3d.platform.catalog import settings


def fixture():
    def node(k, t, nout=1):
        return {'id': k, 'type': t, 'outputs': [{'links': []} for _ in range(nout)], 'mode': 0}
    data = {'nodes': [node(326, 'MemoryCleaner'), node(327, 'WTiVoNativeMeshToMesh'), node(328, 'LODTailorTheMeshTrimmer'), node(335, 'LODTailorTheMeshTrimmer'), node(333, 'MeshToFile3D'), node(337, 'UnwrapMesh'), node(341, 'LODTailorBakeForger'), node(342, 'WTiVoFastMergeByDistance'), node(383,'MemoryCleaner')], 'links': [[1,326,0,327,0,'MESH'],[2,327,0,328,0,'MESH'],[3,328,0,333,0,'MESH'],[4,328,0,335,0,'MESH'],[5,335,0,337,0,'MESH'],[6,333,0,341,0,'FILE_3D_GLB'],[7,341,0,342,0,'FILE_3D_GLB'],[8,342,0,383,0,'FILE_3D_GLB']]}
    for n in data['nodes']:
        if n['id']==327: n['widgets_values']=[1024,1024,12000000,1,1.5,20,16,0,'largest']
        if n['id']==335: n['widgets_values']=['blender',9000]
    return data


class RemeshTests(unittest.TestCase):
    def test_graph_routes_both_outputs_and_preserves_bake(self):
        for backend in ('cumesh','cgal'):
            data = substitute_remesh(fixture(), backend, BUDGETS['body'], 'body')
            nodes = {n['id']:n for n in data['nodes']}
            self.assertNotIn(328, nodes); self.assertNotIn(335, nodes)
            self.assertEqual(nodes[342]["type"], "Stack3DBakedFile")
            self.assertEqual(nodes[342]["inputs"][0]["name"], "file")
            self.assertEqual(nodes[327]['type'], 'Stack3DRemesh')
            self.assertEqual(nodes[327]['widgets_values'], [backend,1024,19000,'body',19000])
            self.assertIn([3,327,0,333,0,'MESH'], data['links'])
            self.assertIn([5,327,1,337,0,'MESH'], data['links'])
            self.assertIn([6,333,0,341,0,'FILE_3D_GLB'], data['links'])
            self.assertIn([8,342,0,383,0,'FILE_3D_GLB'], data['links'])
            self.assertFalse(any(x[1] in (328,335) or x[3] in (328,335) for x in data['links']))

    def test_pin_changed_fails_closed(self):
        data = fixture(); data['nodes'][1]['type'] = 'other'
        with self.assertRaises(ValueError): substitute_remesh(data,'cumesh',19000,'body')
        with self.assertRaises(ValueError): substitute_remesh(fixture(),'other',19000,'body')

    def test_backend_is_explicit_and_pinned(self):
        with tempfile.TemporaryDirectory() as home:
            root = Path(home)
            self.assertEqual(settings(root)['remesh_backend'], 'cumesh')
            self.assertEqual(settings(root)['wtivo_cpu_limit'], 8)
            (root/'settings.json').write_text(json.dumps({'remesh_backend':'cgal'}))
            self.assertEqual(settings(root)['remesh_backend'], 'cgal')
            (root/'settings.json').write_text(json.dumps({'remesh_backend':'wtivo','wtivo_cpu_limit':31}))
            self.assertEqual(settings(root)['wtivo_cpu_limit'],31)
            (root/'settings.json').write_text(json.dumps({'remesh_backend':'wtivo','wtivo_cpu_limit':0}))
            with self.assertRaises(ValueError): settings(root)
            (root/'settings.json').write_text(json.dumps({'remesh_backend':'unexpected'}))
            with self.assertRaises(ValueError): settings(root)
        self.assertEqual(quality('preview',[])['profile'],'body-1024')

    def test_no_wtivo_generation_dependency(self):
        from stack3d.platform.catalog import BASE
        pins = json.loads((BASE/'resources/sources.json').read_text())
        self.assertNotIn('WTiVo-WatertightVoxel-ComfyuiNode', pins['nodes'])
        self.assertNotIn('LODTailor-The-Mesh-Trimmer-ComfyuiNode', pins['nodes'])
        self.assertNotIn('WTiVo-FastMergeByDistance', pins['nodes'] )
        self.assertRegex(pins['CuMeshSHA256'], r'^[0-9a-f]{64}$')
        self.assertIn("WTiVo-WatertightVoxel-ComfyuiNode",pins["optional_nodes"]["wtivo"])
        self.assertIn("LODTailor-The-Mesh-Trimmer-ComfyuiNode",pins["optional_nodes"]["wtivo"])

    def test_remesh_guidance_is_utf8(self):
        from stack3d.platform.catalog import BASE
        text=(BASE/'guides/character.md').read_text(encoding='utf-8-sig')
        self.assertIn('Remesh backends',text)
        self.assertIn('remesh.json',text)

    def test_explicit_wtivo_keeps_original_geometry_nodes_and_sets_cap(self):
        data=substitute_remesh(fixture(),'wtivo',19000,'body',1024,31)
        n={x['id']:x for x in data['nodes']}
        self.assertEqual(n[327]['type'],'WTiVoNativeMeshToMesh')
        self.assertEqual(n[327]['widgets_values'][2],6000000)
        self.assertEqual(n[327]['widgets_values'][6],31)
        self.assertEqual(n[335]['widgets_values'][1],19000)
        self.assertEqual(n[342]['type'],'Stack3DBakedFile')
        self.assertIn([3,328,0,333,0,'MESH'],data['links'])
        self.assertIn([5,335,0,337,0,'MESH'],data['links'])

    def test_final_glb_triangle_budget_records_legacy_tolerance(self):
        import struct
        from stack3d.adapters.pixelartistry.graph_compile import record_final_budget
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            doc={"meshes":[{"primitives":[{"indices":0,"attributes":{"POSITION":1}}]}],"accessors":[{"count":19927*3},{"count":3}]}
            data=json.dumps(doc).encode("utf-8")
            data += b" " * ((-len(data)) % 4)
            glb=root/"test.glb"
            glb.write_bytes(struct.pack("<4sII",b"glTF",2,len(data)+20)+struct.pack("<I4s",len(data),b"JSON")+data)
            e=root/"remesh.json"
            e.write_text(json.dumps({"backend":"wtivo","target_triangles":19000}),encoding="utf-8")
            r=record_final_budget(e,glb)
            self.assertEqual(r["final_triangles"],19927)
            self.assertTrue(r["above_nominal_budget"])
            self.assertEqual(r["final_triangle_limit"],19950)
            e.write_text(json.dumps({"backend":"cumesh","target_triangles":19000}),encoding="utf-8")
            with self.assertRaises(RuntimeError): record_final_budget(e,glb)
