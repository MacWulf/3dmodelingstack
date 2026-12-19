#!/usr/bin/env bash
# Run in Ubuntu 24.04 WSL after the system prerequisites in README.md.
set -euo pipefail
export PYTHONUNBUFFERED=1 PYOPENGL_PLATFORM=egl WANDB_MODE=offline
root="${1:?Usage: bootstrap-unirig.sh /home/USER/unirig-baseline}"
root="$(realpath -m "$root")"
mkdir -p "$root"
repo="$root/code"
pin=6793c6640ff01c8fb389f3993434124bb43d2933
if [[ ! -d "$repo/.git" ]]; then
  git init "$repo"
  git -C "$repo" remote add origin https://github.com/VAST-AI-Research/UniRig.git
  git -C "$repo" fetch --depth 1 origin "$pin"
  git -C "$repo" checkout --detach FETCH_HEAD
fi
test "$(git -C "$repo" rev-parse HEAD)" = "$pin"
uv python install 3.11.18
[[ -x "$root/.venv/bin/python" ]] || uv venv --python 3.11.18 "$root/.venv"
py="$root/.venv/bin/python"
uv pip install --python "$py" --index-strategy unsafe-best-match --extra-index-url https://download.pytorch.org/whl/cu128 \
 'torch==2.7.1+cu128' 'torchvision==0.22.1+cu128' 'transformers==4.51.3' python-box einops omegaconf 'pytorch-lightning==2.6.6' 'lightning==2.6.6' addict timm yapf easydict termcolor fast-simplification 'bpy==4.2.23' 'trimesh==5.2.5' 'open3d==0.20.0' 'pyrender==0.1.45' huggingface_hub wandb psutil 'numpy==1.26.4' 'spconv-cu124==2.3.8'
attn='flash_attn-2.8.3+cu12torch2.7cxx11abiTRUE-cp311-cp311-linux_x86_64.whl'
if [[ ! -s "$root/$attn" ]]; then
 curl -fL --retry 3 "https://github.com/Dao-AILab/flash-attention/releases/download/v2.8.3/${attn/+/%2B}" -o "$root/$attn.part"
 mv "$root/$attn.part" "$root/$attn"
fi
uv pip install --python "$py" --no-deps --find-links 'https://data.pyg.org/whl/torch-2.7.0+cu128.html' --only-binary=:all: 'torch_scatter==2.1.2+pt27cu128' 'torch_cluster==1.6.3+pt27cu128' "$root/$attn"
revision=36842e2b5947e9e60f89275b83208c8e74071c63
fetch() {
 local rel=$1 sha=$2 file="$repo/experiments/$1"
 mkdir -p "$(dirname "$file")"
 if [[ ! -s "$file" ]]; then
  curl -fL --retry 3 "https://huggingface.co/VAST-AI/UniRig/resolve/$revision/$rel" -o "$file.part"
  printf '%s  %s\n' "$sha" "$file.part" | sha256sum -c
  mv "$file.part" "$file"
 fi
 printf '%s  %s\n' "$sha" "$file" | sha256sum -c
}
fetch skin/articulation-xl/model.ckpt 9d40cf42fb9d4c10d8b373d9f4f557c6fbbc5ebacae7ae6b3dce5a0d8a18bc33
fetch skeleton/articulation-xl_quantization_256/model.ckpt d8cf9b42d56e7bc316d293597ecf8c4c39a8631cdd44a261ecf388242fabd0f4
# Cache the OPT architecture; inference uses the UniRig checkpoint, not OPT weights.
"$py" -c 'from transformers import AutoConfig; AutoConfig.from_pretrained("facebook/opt-350m")'
(cd "$repo"; "$py" -c 'import bpy,torch,flash_attn,torch_scatter,torch_cluster,spconv.pytorch,open3d,run; assert torch.cuda.is_available(); print("ENV_IMPORT_OK",torch.__version__)')
