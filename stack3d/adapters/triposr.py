"""Reuse the upstream TripoSR CLI, using local weights only. No API billing."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

def run(repo, weights, brief, output, device):
    repo,weights=Path(repo).resolve(),Path(weights).resolve()
    for path in (repo/"run.py",weights/"config.yaml",weights/"model.ckpt"):
        if not path.is_file():
            raise FileNotFoundError(path)
    refs=json.loads(Path(brief).read_text(encoding="utf-8"))["references"]
    if len(refs)!=1:
        raise ValueError("TripoSR adapter needs one foreground reference image")
    with tempfile.TemporaryDirectory() as tmp:
        env={**os.environ,"HF_HUB_OFFLINE":"1","TRANSFORMERS_OFFLINE":"1"}
        # Upstream bake-texture path may output non-GLB data; use vertex colors.
        subprocess.run([os.sys.executable,str(repo/"run.py"),str(Path(refs[0]).resolve()),
            "--pretrained-model-name-or-path",str(weights),"--device",device,
            "--output-dir",tmp,"--model-save-format","glb","--no-remove-bg"],
            cwd=repo,env=env,check=True)
        shutil.copyfile(Path(tmp)/"0"/"mesh.glb",output)

def main():
    p=argparse.ArgumentParser()
    for arg in ("repo","weights","brief","output"):
        p.add_argument("--"+arg,required=True)
    p.add_argument("--device",default="cuda:0")
    a=p.parse_args()
    run(a.repo,a.weights,a.brief,a.output,a.device)
if __name__=="__main__":main()
