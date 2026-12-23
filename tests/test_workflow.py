import json
import tempfile
import unittest
from pathlib import Path
from stack3d.orchestrator import Orchestrator
from stack3d.providers import Provider, choose

class FakeBlender:
    def __init__(self, value=100, fail=False): self.value=value; self.fail=fail
    def process(self,*args):
        if self.fail: raise RuntimeError("test failure")
        return {"roundtrip":{"meshes":1,"triangles":self.value,"nonfinite_vertices":0}}

class TestWorkflow(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.o=Orchestrator(self.temp.name,FakeBlender())
        self.root=Path(self.temp.name)
        # Header-valid fixture for state tests; not a valid Blender model.
        (self.root/"imports"/"fake.glb").write_bytes(b"glTF"+(2).to_bytes(4,"little")+(20).to_bytes(4,"little")+b"12345678")
    def tearDown(self): self.temp.cleanup()
    def draft(self,**kwargs):
        return self.o.create("beacon","prop",[],["shape","finish"],**kwargs)["id"]
    def ready(self,**kwargs):
        j=self.draft(**kwargs);self.o.approve(j);return j
    def gen(self,j,notes=""):
        return self.o.generate(j,"fake.glb",notes=notes)
    def review(self,j,score):
        return self.o.review(j,{"shape":score,"finish":score},"simulated test review")
    def test_repair_keeps_original_and_failed_candidate(self):
        class RepairBlender(FakeBlender):
            def repair(self,source,folder,options,geometry=None):
                self.source=source
                (folder/"asset.glb").write_bytes(source.read_bytes())
                return {"roundtrip":{"meshes":1,"triangles":50,"nonfinite_vertices":0}}
        self.o.blender=RepairBlender()
        j=self.ready()
        state=self.gen(j)
        root=Path(state["versions"][0]["folder"])/"source.glb"
        original=root.read_bytes()
        with self.assertRaises(ValueError):
            self.o.repair_version(j,1,"reduce",{"target_triangles":100})
        self.review(j,70)
        state=self.o.repair_version(j,1,"reduce",{"target_triangles":100})
        self.assertEqual(state["status"],"review")
        self.assertEqual(state["versions"][1]["parent_version"],1)
        self.assertEqual(state["versions"][1]["original_version"],1)
        self.assertEqual(self.o.blender.source,root)
        self.assertEqual(root.read_bytes(),original)
        state=self.review(j,65)
        self.assertEqual(state["best"],1)
        self.assertEqual(state["status"],"revise")
        state=self.o.repair_version(j,2,"retry from original",{"target_triangles":100})
        self.assertEqual(state["versions"][2]["original_version"],1)
        self.assertEqual(self.o.blender.source,root)
        self.assertEqual(self.review(j,85)["best"],3)

    def test_repair_failure_preserves_previous_best(self):
        class FailRepair(FakeBlender):
            def repair(self,*args,**kwargs):raise RuntimeError("bad candidate")
        self.o.blender=FailRepair()
        j=self.ready()
        self.gen(j);self.review(j,70)
        state=self.o.repair_version(j,1,"repair",{})
        self.assertEqual(state["status"],"revise")
        self.assertEqual(state["best"],1)
        self.assertEqual(state["versions"][1]["status"],"failed")

    def test_requires_approval(self):
        with self.assertRaises(ValueError): self.gen(self.draft())
    def test_acceptance(self):
        j=self.ready(); self.assertEqual(self.gen(j)["status"],"review")
        self.assertEqual(self.review(j,90)["status"],"complete")
    def test_minimum_criterion(self):
        j=self.ready();self.gen(j)
        self.assertEqual(self.o.review(j,{"shape":100,"finish":50},"test")["status"],"revise")
    def test_optional_target_persisted_without_hard_limit(self):
        j=self.ready(target_triangles=3500)
        state=self.gen(j)
        self.assertEqual(state["target_triangles"],3500)
        brief=json.loads((Path(state["versions"][0]["folder"])/"brief.json").read_text())
        self.assertEqual(brief["target_triangles"],3500)
        self.assertEqual(state["limits"],{})
        with self.assertRaises(ValueError):
            self.draft(target_triangles=-1)

    def test_disable_decimation_advisory(self):
        j=self.ready(target_triangles=0)
        state=self.gen(j)
        brief=json.loads((Path(state["versions"][0]["folder"])/"brief.json").read_text())
        self.assertEqual(brief["target_triangles"],0)
        self.assertEqual(state["limits"],{})

    def test_technical_override(self):
        j=self.ready(technical_limits={"triangles":{"max":10}});self.gen(j)
        self.assertEqual(self.review(j,100)["status"],"revise")
    def test_iteration_stops_and_keeps_best(self):
        j=self.ready();self.gen(j);self.review(j,70)
        self.gen(j,"correction");self.review(j,60)
        self.gen(j,"correction");s=self.review(j,65)
        self.assertEqual((s["status"],s["best"],s["no_progress"]),("stopped",1,2))
    def test_version_budget(self):
        j=self.ready(max_versions=1);self.gen(j)
        self.assertEqual(self.review(j,50)["status"],"stopped")
    def test_restart_review(self):
        j=self.ready();self.gen(j)
        self.o=Orchestrator(self.root,FakeBlender())
        self.assertEqual(self.review(j,85)["status"],"complete")
    def test_recover_interrupted(self):
        j=self.ready();s=self.o.status(j);s["status"]="processing";s["versions"]=[{"number":1}]
        self.o._save(s)
        self.assertEqual(self.o.recover(j)["versions"][0]["status"],"interrupted")
    def test_provider_block(self):
        j=self.ready()
        self.assertIn("blocked",self.o.generate(j))
        self.assertEqual(self.o.status(j)["versions"],[])
    def test_reject_outside_imports(self):
        j=self.ready();p=self.root/"outside.glb";p.write_bytes(b"bad")
        with self.assertRaises(ValueError):self.o.generate(j,"../outside.glb")
    def test_reject_bad_glb(self):
        j=self.ready();(self.root/"imports"/"bad.glb").write_bytes(b"bad")
        with self.assertRaises(ValueError):self.o.generate(j,"bad.glb")
    def test_failure_retained(self):
        j=self.ready();self.o.blender=FakeBlender(fail=True)
        s=self.gen(j);self.assertEqual(s["status"],"revise")
        self.assertEqual(s["versions"][0]["status"],"failed")
    def test_no_fake_review(self):
        j=self.ready();self.gen(j)
        with self.assertRaises(ValueError):self.o.review(j,{"shape":100},"test")
    def test_revision_requires_notes(self):
        j=self.ready();self.gen(j);self.review(j,70)
        with self.assertRaises(ValueError):self.gen(j)
    def test_deny_paid_configuration(self):
        (self.root/"providers.json").write_text(json.dumps([{"paid":True}]))
        with self.assertRaises(ValueError): self.o.providers(self.ready())
    def test_rank_with_credit_and_hardware_filter(self):
        import sys
        a=Provider("a",("prop",),("text",),(sys.executable,),min_vram_gb=8)
        b=Provider("b",("prop",),("text",),(sys.executable,),credit_cost=5,free_credits=4)
        c=Provider("c",("prop",),("text",),(sys.executable,))
        self.assertEqual([p.id for p in choose([a,b,c],"prop","text",4,{}, {})],["c"])
    def test_local_command(self):
        import sys
        model=self.root/"imports"/"fake.glb"
        cfg=[{"id":"local","kinds":["prop"],"modes":["text"],"argv":[sys.executable,"-c",
              "import shutil,sys;shutil.copyfile(sys.argv[1],sys.argv[2])",str(model),"{output}"]}]
        (self.root/"providers.json").write_text(json.dumps(cfg))
        j=self.ready();self.assertEqual(self.o.generate(j)["status"],"review")
    def test_triposr_cli_wrapper_offline(self):
        from stack3d.adapters.triposr import run
        repo=self.root/"triposr";repo.mkdir()
        weights=self.root/"weights";weights.mkdir()
        for name in ("config.yaml","model.ckpt"):
            (weights/name).touch()
        (repo/"run.py").write_text(
            "import sys,os,pathlib,json,struct; assert os.environ['HF_HUB_OFFLINE']=='1'; "
            "assert '--model-save-format' in sys.argv; "
            "assert '--no-remove-bg' in sys.argv; p=pathlib.Path(sys.argv[sys.argv.index('--output-dir')+1])/'0';assert p.is_dir();"
            "d={'asset':{'version':'2.0'},'nodes':[{'mesh':0}],'scenes':[{'nodes':[0]}],"
            "'meshes':[{'primitives':[{'attributes':{'POSITION':0,'COLOR_0':1}}]}]};"
            "raw=json.dumps(d).encode();raw+=b' '*(-len(raw)%4);"
            "binary=struct.pack('<I4s',4,b'BIN\\0')+b'test';"
            "(p/'mesh.glb').write_bytes(struct.pack('<4sIII4s',b'glTF',2,20+len(raw)+len(binary),len(raw),b'JSON')+raw+binary)"
        )
        brief=self.root/"brief.json";brief.write_text(json.dumps({"references":[str(self.root/"image.png")]}))
        output=self.root/"out.glb"
        run(repo,weights,brief,output,"cpu")
        from struct import unpack_from
        data=output.read_bytes()
        self.assertEqual(unpack_from("<4sII",data),(b"glTF",2,len(data)))
        length=unpack_from("<I",data,12)[0]
        d=json.loads(data[20:20+length])
        matrix = d["nodes"][1]["matrix"]
        def transform(v):
            return tuple(sum(matrix[4*j+i]*v[j] for j in range(3)) for i in range(3))
        self.assertEqual(transform((-1,0,0)), (0,0,1))  # front
        self.assertEqual(transform((0,0,1)), (0,1,0))   # up
        self.assertEqual(transform((0,1,0)), (-1,0,0))  # handedness
        self.assertEqual(d["nodes"][1]["children"],[0])
        primitive=d["meshes"][0]["primitives"][0]
        self.assertEqual(primitive["attributes"]["COLOR_0"],1)
        self.assertEqual(primitive["material"],0)
        self.assertEqual(d["materials"][0]["pbrMetallicRoughness"]["metallicFactor"],0)
        self.assertEqual(data[-4:],b"test")
if __name__=="__main__":unittest.main()
