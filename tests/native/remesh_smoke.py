"""Run the actual Stack3D remesh node with a small procedural input in the model venv.

Usage: <character-venv-python> tests/native/remesh_smoke.py --backend cumesh
Optional: --backend cgal (requires the separately provisioned CGAL runtime).
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import sys
from types import SimpleNamespace
import torch
import trimesh


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--backend', choices=['cumesh','cgal'], default='cumesh')
    p.add_argument('--comfy',type=Path, default=Path(sys.executable).parents[2]/'ComfyUI')
    args = p.parse_args()
    path = Path(__file__).resolve().parents[2] / 'src/stack3d/adapters/pixelartistry/remesh_node.py'
    sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location('stack3d_native_remesh',path)
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    obj = trimesh.creation.icosphere(subdivisions=4, radius=.5)
    obj.apply_translation((1.1, -.4, .7))
    sys.path.insert(0,str(args.comfy.resolve()))
    original=obj.export(file_type='glb')
    class LegacyFile:
        def get_bytes(self): return original
    converted,=mod.Stack3DBakedFile().execute(LegacyFile())
    assert converted.get_bytes()==original and converted.is_disk_backed is False
    mesh = SimpleNamespace(vertices=torch.tensor(obj.vertices,dtype=torch.float32).unsqueeze(0), faces=torch.tensor(obj.faces,dtype=torch.int32).unsqueeze(0))
    with tempfile.TemporaryDirectory() as directory:
        os.environ['STACK3D_REMESH_LOG_DIR']=directory
        high, low = mod.Stack3DRemesh().execute(mesh,args.backend,256,2000,'body')
        evidence=json.loads((Path(directory)/'body.json').read_text(encoding='utf-8'))
        assert evidence['backend']==args.backend and evidence['triangles']==low.faces.shape[1]
        assert 0 < low.faces.shape[1]<=2000 and high.faces.shape[1]>0
        assert torch.isfinite(low.vertices).all() and torch.isfinite(high.vertices).all()
        center=(low.vertices[0].min(0).values+low.vertices[0].max(0).values)/2
        assert torch.linalg.vector_norm(center-torch.tensor([1.1,-.4,.7])) < .1, center
        print('PASS',evidence)


if __name__=='__main__': main()
