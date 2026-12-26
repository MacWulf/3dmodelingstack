"""Install and GPU-smoke-test TRELLIS.2 locally, then register its MCP provider.

Run from the existing orchestrator checkout with its Python 3.11+ interpreter.
No credentials, models or personal paths are written to tracked files.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"src"))
from stack3d.adapters.trellis2 import MODEL_FILES  # noqa: E402
from stack3d.process import hidden_run  # noqa: E402

COMFY_SHA = "f87f531462dd4dab331ee3ae66eeae4e21b73cd1"
COMFY_URL = "https://github.com/Comfy-Org/ComfyUI.git"
PROVIDER_ID = "trellis2-local"
ADAPTER = ROOT/"src"/"stack3d"/"adapters"/"trellis2.py"


def call(*args, **kwargs):
    return hidden_run([str(x) for x in args], check=True, **kwargs)


def python_path(root):
    return root/("Scripts/python.exe" if os.name == "nt" else "bin/python")


def provider(python, comfy, resolution):
    return {"id":PROVIDER_ID,"kinds":["prop","environment","character","building"],
            "modes":["image"],"argv":[str(python),str(ADAPTER),"--repo",str(comfy),
              "--brief","{brief}","--output","{output}","--resolution",str(resolution)],
            "required_paths":[str(comfy/"main.py"),*[str(comfy/"models"/name) for _,name in MODEL_FILES]],
            "min_vram_gb":8,"credit_cost":0,"paid":False,"network":False,
            "license":"TRELLIS.2 MIT; separate dependency/model terms apply"}


def register(workspace, entry):
    workspace.mkdir(parents=True, exist_ok=True)
    file = workspace/"providers.json"
    entries = json.loads(file.read_text(encoding="utf-8-sig")) if file.exists() else []
    if not isinstance(entries,list) or any(not isinstance(p,dict) or "id" not in p for p in entries):
        raise ValueError(f"Invalid existing provider configuration: {file}")
    entries = [p for p in entries if p["id"] != entry["id"]] + [entry]
    temp = file.with_suffix(".json.tmp")
    temp.write_text(json.dumps(entries,indent=2)+"\n",encoding="utf-8")
    os.replace(temp,file)
    return file


def default_install():
    cache = Path(os.environ["LOCALAPPDATA"]) if os.name == "nt" else Path.home()/".local"/"share"
    return cache/"3d-asset-orchestrator"/"local-models"/"trellis2"


def install(install_dir, workspace, resolution, reference):
    if sys.version_info < (3,11):
        raise RuntimeError("Python 3.11 or newer is required")
    if not shutil.which("git"):
        raise RuntimeError("Git must be installed and on PATH")
    if not shutil.which("nvidia-smi"):
        raise RuntimeError("NVIDIA driver / nvidia-smi not detected. Run on the NVIDIA Windows PC.")
    call("nvidia-smi","--query-gpu=name,memory.total,memory.free,driver_version","--format=csv")
    install_dir.mkdir(parents=True,exist_ok=True)
    comfy, model_env = install_dir/"ComfyUI", install_dir/"venv"
    # Do not silently overwrite an unrelated user's source checkout.
    if not comfy.exists():
        if shutil.disk_usage(install_dir).free < 22*1024**3:
            raise RuntimeError("Allow at least 22 GiB free disk space for runtime, weights and cache")
        call("git","clone",COMFY_URL,comfy)
    remote = call("git","-C",comfy,"remote","get-url","origin",capture_output=True,text=True).stdout.strip()
    if remote != COMFY_URL:
        raise RuntimeError(f"Unexpected ComfyUI origin: {remote}")
    changes = call("git","-C",comfy,"status","--porcelain","--untracked-files=no",capture_output=True,text=True).stdout
    if changes.strip():
        raise RuntimeError("ComfyUI checkout has tracked modifications; refusing to overwrite them")
    call("git","-C",comfy,"checkout","--detach",COMFY_SHA)
    if not python_path(model_env).exists():
        venv.EnvBuilder(with_pip=True).create(model_env)
    py = python_path(model_env)
    call(py,"-m","pip","install","--upgrade","pip")
    call(py,"-m","pip","install","torch","torchvision","torchaudio","--index-url","https://download.pytorch.org/whl/cu130")
    call(py,"-m","pip","install","-r",comfy/"requirements.txt","huggingface_hub")
    call(py,"-m","pip","check")
    call(py,"-c", "import torch; assert torch.cuda.is_available(), 'CUDA unavailable: update NVIDIA driver'; "
         "p=torch.cuda.get_device_properties(0); print(p.name, p.total_memory/2**30, 'GiB total'); "
         "assert p.total_memory>=8*2**30, 'At least 8 GiB VRAM required'; "
         "x=torch.ones(8,device='cuda'); assert x.sum().item()==8; print('CUDA test PASS',torch.version.cuda)")
    # Public model downloads only, explicitly no account token. Hub resumes interrupted downloads.
    env = {**os.environ,"HF_HUB_DISABLE_IMPLICIT_TOKEN":"1","HF_HUB_DISABLE_TELEMETRY":"1"}
    call(py,"-c", "import json,sys; from huggingface_hub import hf_hub_download; "
         "files=json.loads(sys.argv[1]); "
         "[hf_hub_download(repo_id=repo,filename=name,local_dir=sys.argv[2],token=False) for repo,name in files]",
         json.dumps(MODEL_FILES),comfy/"models",env=env)
    smoke = install_dir/"smoke"
    smoke.mkdir(exist_ok=True)
    if reference is None:
        reference = smoke/"reference.png"
        call(py,"-c", """from PIL import Image,ImageDraw
import sys
im=Image.new('RGB',(768,768),'white')
d=ImageDraw.Draw(im)
d.rounded_rectangle((310,390,458,670),radius=55,fill='#d8b27e',outline='#715529',width=5)
d.ellipse((135,95,633,505),fill='#b92c37',outline='#70222a',width=7)
for box in [(210,180,285,255),(345,135,421,211),(480,227,553,300),(313,310,380,377)]:
 d.ellipse(box,fill='#f8e9be')
im.save(sys.argv[1])""",reference)
    brief = smoke/"brief.json"
    brief.write_text(json.dumps({"references":[str(reference.resolve())]}),encoding="utf-8")
    output = smoke/"smoke.glb"
    if output.exists():
        output.unlink()
    print("Running real local GPU inference; this can take several minutes.",flush=True)
    result = call(py,ADAPTER,"--repo",comfy,"--brief",brief,"--output",output,
                  "--resolution",resolution,capture_output=True,text=True)
    print(result.stdout.strip(),flush=True)
    # Choose the resolution actually demonstrated on this device.
    used = 512 if "completed at 512" in result.stdout else resolution
    if not output.is_file():
        raise RuntimeError("No generated test GLB")
    file = register(workspace,provider(py,comfy,used))
    print(f"PASS: CUDA + textured GLB: {output}\nRegistered {PROVIDER_ID} in {file}\nProfile: {used}; asset VRAM setting: 10 GiB or actual available memory.")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--install-dir",type=Path,default=default_install())
    p.add_argument("--workspace",type=Path,default=Path(os.environ.get("ASSET_WORKSPACE", ROOT/"workspace")))
    p.add_argument("--resolution",type=int,choices=(512,1024),default=1024)
    p.add_argument("--reference",type=Path,help="Optional actual one-image GPU smoke test")
    a=p.parse_args()
    try:
        install(a.install_dir.resolve(),a.workspace.resolve(),a.resolution,a.reference)
    except subprocess.CalledProcessError as e:
        if e.stderr:
            print(e.stderr,file=sys.stderr)
        raise SystemExit(f"Installation/test stopped (exit {e.returncode}). No new provider is registered until inference passes.")


if __name__=="__main__":
    main()
