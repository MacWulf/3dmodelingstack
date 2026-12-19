"""Provision the published PixelArtistry UltraTex GGUF stack beside an existing ComfyUI install."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
import sys

NODES = {
    "ultratex-modular": ("https://github.com/Mstafa-awad/UltraTex-ComfyUI-nodes.git",
                         "4dea3ff0c61e0ec0aa82808ffe2299f14089db92"),
    "ComfyUI-GGUF": ("https://github.com/city96/ComfyUI-GGUF.git",
                     "6ea2651e7df66d7585f6ffee804b20e92fb38b8a"),
}
HF = "https://huggingface.co/"
MODELSCOPE = "https://www.modelscope.ai/models/Yibo-Zhang/UltraTex/resolve/master/"
WEIGHTS = {
    "diffusion_models/flux-2-klein-base-9b-Q4_0.gguf": (
        HF+"unsloth/FLUX.2-klein-base-9B-GGUF/resolve/main/flux-2-klein-base-9b-Q4_0.gguf", 5616228640),
    "text_encoders/Qwen3-8B-Q4_K_M.gguf": (
        HF+"unsloth/Qwen3-8B-GGUF/resolve/main/Qwen3-8B-Q4_K_M.gguf", 5027784512),
    "vae/flux2-vae.safetensors": (
        HF+"Comfy-Org/flux2-dev/resolve/main/split_files/vae/flux2-vae.safetensors", 336213556),
    "loras/ultratex_flux2.safetensors": (MODELSCOPE+"flux2/lora/dit_lora.safetensors", 478172752),
    "loras/ultratex_flux2_mr.safetensors": (MODELSCOPE+"flux2_mr/lora/dit_lora.safetensors", 478172752),
    "ultratex/ultratex_flux2_decoder.pt": (MODELSCOPE+"flux2/decoder.pt", 99261764),
}


def download(destination, name):
    url, size = WEIGHTS[name]
    target = destination / name
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        if target.stat().st_size != size:
            raise ValueError(f"{target}: existing file size differs from the tested model")
        return
    part = target.with_suffix(target.suffix + ".part")
    if not part.exists() or part.stat().st_size < size:
        subprocess.run(["curl.exe", "--fail", "--location", "--silent", "--show-error", "--retry", "2",
                        "-C", "-", "-o", str(part), url], check=True)
    if part.stat().st_size != size:
        raise ValueError(f"{part}: expected {size} bytes")
    part.replace(target)
    print(f"Downloaded {name}", flush=True)


def provision(original, runtime):
    original, runtime = original.resolve(), runtime.resolve()
    if runtime.is_relative_to(original) or original.is_relative_to(runtime):
        raise ValueError("Use a separate runtime directory")
    if not (original/"models/background_removal/birefnet.safetensors").is_file():
        raise FileNotFoundError("The original ComfyUI install must have the BiRefNet model")
    runtime.mkdir(parents=True, exist_ok=True)
    comfy = runtime / "ComfyUI"
    def ignore(path, items):
        root_only = {".git", "models", "custom_nodes", "user", "input", "output", "temp"}
        return {name for name in items if name == "__pycache__" or (Path(path) == original and name in root_only)}
    shutil.copytree(original, comfy, ignore=ignore, dirs_exist_ok=True)
    (comfy / "custom_nodes").mkdir(exist_ok=True)
    for name, (url, commit) in NODES.items():
        dest = comfy / "custom_nodes" / name
        if not (dest / ".git").is_dir():
            subprocess.run(["git", "clone", url, str(dest)], check=True)
        subprocess.run(["git", "-C", str(dest), "checkout", "--detach", commit], check=True)
    subprocess.run([sys.executable, "-m", "pip", "install", "--target", str(runtime / "runtime-deps"),
                    "--no-deps", "gguf==0.19.0", "triton-windows==3.9.0.post30",
                    "moderngl>=5.10", "glcontext>=3.0", "trimesh>=4.0", "threadpoolctl>=3.6"],
                   check=True)
    model_root = runtime / "models"
    with ThreadPoolExecutor(max_workers=4) as threads:
        list(threads.map(lambda name: download(model_root, name), WEIGHTS))
    def path_value(path):
        return "'" + path.as_posix().replace("'", "''") + "'"
    (runtime / "models.yaml").write_text(
        f"ultratex:\n  base_path: {path_value(runtime)}\n" +
        "".join(f"  {key}: models/{key}\n" for key in ("diffusion_models", "text_encoders", "vae", "loras", "ultratex")) +
        f"trellis:\n  base_path: {path_value(original)}\n  background_removal: models/background_removal\n",
        encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original-comfy", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    args = parser.parse_args()
    provision(args.original_comfy, args.runtime)
