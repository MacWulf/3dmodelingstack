import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from stack3d.adapters import trellis2 as t
from stack3d.providers import configured, choose

spec=importlib.util.spec_from_file_location("installer",Path(__file__).resolve().parents[1]/"scripts/install_local_model.py")
installer=importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class TrellisTests(unittest.TestCase):
    def test_graph_dag_and_profiles(self):
        for resolution in (512,1024):
            graph=t.graph(resolution,42)
            self.assertEqual(graph,t.graph(resolution,42))
            self.assertNotEqual(graph,t.graph(resolution,43))
            self.assertIn("save",graph)
            self.assertEqual("upsample" in graph,resolution==1024)
            self.assertEqual(graph["save"]["class_type"],"SaveGLB")
            self.assertIn("metallic",graph["pbr"]["inputs"])
            self.assertIn("roughness",graph["pbr"]["inputs"])
            visited=set()
            def visit(key, ancestors):
                self.assertNotIn(key,ancestors)
                visited.add(key)
                for v in graph[key]["inputs"].values():
                    if isinstance(v,list):
                        self.assertIsInstance(v[1],int)
                        visit(v[0],ancestors|{key})
            visit("save",set())
            self.assertEqual(visited,set(graph))

    def test_optional_low_poly_target(self):
        for resolution in (512, 1024):
            graph=t.graph(resolution,42,target_triangles=3500)
            self.assertEqual(graph["decimate"]["inputs"]["target_face_count"],3500)
            self.assertEqual(graph["bake"]["inputs"]["reference_mesh"],["mesh",0])
        with self.assertRaises(ValueError):
            t.graph(1024,42,target_triangles=-1)

    def test_no_decimation_and_raw_first_graph(self):
        for resolution in (512,1024):
            full=t.graph(resolution,42,target_triangles=0)
            raw=t.graph(resolution,42,raw_only=True)
            self.assertNotIn("decimate",full)
            self.assertEqual(full["smooth"]["inputs"]["mesh"],["mesh",0])
            self.assertEqual(raw["raw_save"]["inputs"]["mesh"],["mesh",0])
            self.assertNotIn("texture_stage",raw)
            self.assertNotIn("uv",raw)
            for key in raw.keys()-{"raw_save"}:
                self.assertEqual(raw[key], full[key])

    def test_schema_preflight(self):
        graph=t.graph(512,1)
        schemas={v["class_type"]:{"input":{"required":{k:None for k in v["inputs"]}}}
                 for v in graph.values()}
        t.validate_graph(graph,schemas)
        schemas.pop("SaveGLB")
        with self.assertRaisesRegex(RuntimeError,"Missing native"):
            t.validate_graph(graph,schemas)

    def test_glb_validation(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"x.glb"
            def write(doc):
                js=json.dumps(doc).encode()
                js+=b" "*((-len(js))%4)
                p.write_bytes(struct.pack("<4sII",b"glTF",2,20+len(js))+struct.pack("<I4s",len(js),b"JSON")+js)
            write({"meshes":[{}],"images":[{}],"materials":[{"pbrMetallicRoughness":{
                    "baseColorTexture":{"index":0},"metallicRoughnessTexture":{"index":1}}}]})
            self.assertIn("meshes",t.read_glb(p))
            write({"meshes":[{}],"materials":[]})
            with self.assertRaisesRegex(ValueError,"PBR"):
                t.read_glb(p)
            self.assertIn("meshes",t.read_glb(p,require_pbr=False))

    def test_oom_retry_only(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            repo=root/"comfy"; repo.mkdir()
            (repo/"main.py").touch()
            for _,name in t.MODEL_FILES:
                p=repo/"models"/name; p.parent.mkdir(parents=True,exist_ok=True); p.touch()
            brief=root/"brief.json"; brief.write_text(json.dumps({"references":[str(root/"image.png")],"target_triangles":3500}))
            out=root/"mesh.glb"
            with patch.object(t,"_run_once",side_effect=[RuntimeError("CUDA out of memory"),None]) as run:
                self.assertEqual(t.run(repo,brief,out,1024,7),512)
                self.assertEqual([x.args[3] for x in run.call_args_list],[1024,512])
                self.assertEqual([x.args[4] for x in run.call_args_list],[7,7])
                self.assertEqual([x.args[6] for x in run.call_args_list],[3500,3500])
            with patch.object(t,"_run_once",side_effect=RuntimeError("broken model")) as run:
                with self.assertRaisesRegex(RuntimeError,"broken"):
                    t.run(repo,brief,out,1024,7)
                self.assertEqual(run.call_count,1)
            brief.write_text('{"references":[]}')
            with self.assertRaisesRegex(ValueError,"exactly one"):
                t.run(repo,brief,out)

    def test_register_preserves_and_replaces_only_own_entry(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); comfy=root/"ComfyUI"; comfy.mkdir()
            (comfy/"main.py").touch()
            for _,name in t.MODEL_FILES:
                path=comfy/"models"/name; path.parent.mkdir(parents=True,exist_ok=True); path.touch()
            py=Path(__import__("sys").executable)
            workspace=root/"work"
            workspace.mkdir()
            f=workspace/"providers.json"
            existing={"id":"other","kinds":["character"],"modes":["image"],"argv":[str(py)]}
            f.write_text(json.dumps([existing]))
            installer.register(workspace,installer.provider(py,comfy,1024))
            installer.register(workspace,installer.provider(py,comfy,512))
            entries=json.loads(f.read_text())
            self.assertEqual(entries[0],existing)
            self.assertEqual(len(entries),2)
            self.assertEqual(entries[1]["argv"][-1],"512")
            self.assertEqual([p.id for p in choose(configured(f),"character","image",10,{}, {})],
                             ["other","trellis2-local"])
            self.assertNotIn("trellis2-local",[p.id for p in choose(configured(f),"character","image",4,{}, {})])


if __name__=="__main__":
    unittest.main()
