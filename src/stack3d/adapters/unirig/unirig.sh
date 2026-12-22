#!/usr/bin/env bash
# Pinned upstream stages; does not create an animation.
set -euo pipefail
export PYTHONUNBUFFERED=1 PYOPENGL_PLATFORM=egl NUMEXPR_MAX_THREADS=4 OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=4 WANDB_MODE=offline HF_HUB_OFFLINE=1 LIBGL_ALWAYS_SOFTWARE=1
root="$(realpath "${1:?Usage: unirig.sh <install-dir> <input.glb> <output-dir> [edited-skeleton.fbx]}")"
source="$(realpath "${2:?Input GLB required}")"
dest="$(realpath -m "${3:?Output directory required}")"
# Upstream treats commas in --input as separators and its merge launcher
# expands filenames unquoted. Only staged paths reach those interfaces.
if [[ "$dest" == *[[:space:],\*\?\[\]]* ]]; then
 echo "Use a rig output path without whitespace, commas or glob characters" >&2
 exit 2
fi
mkdir -p "$dest"
safe="$(realpath "$(dirname "$0")/safe-run.py")"
edit="$dest/01-predicted-skeleton.fbx"
[[ $# -lt 4 ]] || edit="$(realpath "$4")"
[[ ! -d "$root/osdeps/usr/lib/x86_64-linux-gnu" ]] || export LD_LIBRARY_PATH="$root/osdeps/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}"
if [[ -n "${UNIRIG_SYSTEM_LIB_DIR:-}" ]]; then
 [[ -d "$UNIRIG_SYSTEM_LIB_DIR" ]] || { echo "UniRig library directory does not exist" >&2; exit 2; }
 export LD_LIBRARY_PATH="$UNIRIG_SYSTEM_LIB_DIR:${LD_LIBRARY_PATH:-}"
fi
cd "$root/code"
export PATH="$root/.venv/bin:$PATH"
mkdir -p "$dest/npz"
extract() {
 python -m src.data.extract --config=configs/data/quick_inference.yaml --require_suffix=obj,fbx,FBX,dae,glb,gltf,vrm --force_override=true --num_runs=1 --id=0 --time=2026-12-20 --faces_target_count=50000 --input="$1" --output_dir="$dest/npz"
}
# The pinned extractor derives its cache path from absolute inputs. Copy
# single-file inputs under the chosen output, never next to user assets.
stage="$dest/npz"
case "${source##*.}" in glb|GLB) ;; *) echo "Use a self-contained GLB" >&2; exit 2;; esac
rig_input="$stage/input.glb"
cp -- "$source" "$rig_input"
if [[ $# -lt 4 && ! -s "$edit" ]]; then
 extract "$rig_input"
 python "$safe" --task=configs/task/quick_inference_skeleton_articulationxl_ar_256.yaml --seed=12345 --input="$rig_input" --output="$edit" --npz_dir="$stage"
 test -s "$edit"
fi
if [[ "${UNIRIG_PAUSE_FOR_SKELETON_REVIEW:-0}" == 1 ]]; then
 echo "Skeleton ready for Blender review at $edit; rerun without pause after review"
 exit 0
fi
test -s "$edit"
if ! python -c 'import open3d'; then
 echo "UniRig merge needs Open3D system libraries. Install the Ubuntu prerequisites for the installed Open3D version or set UNIRIG_SYSTEM_LIB_DIR to a reviewed local library directory." >&2
 exit 2
fi
skin_input="$stage/skeleton.fbx"
cp -- "$edit" "$skin_input"
extract "$skin_input"
python "$safe" --task=configs/task/quick_inference_unirig_skin.yaml --seed=12345 --input="$skin_input" --output="$dest/02-predicted-skin.fbx" --npz_dir="$stage" --data_name=raw_data.npz
test -s "$dest/02-predicted-skin.fbx"
# Some pinned launchers have CRLF. Normalize only the launcher stream.
bash <(sed 's/\r$//' launch/inference/merge.sh) --source "$dest/02-predicted-skin.fbx" --target "$rig_input" --output "$dest/03-unirig-native.glb"
test -s "$dest/03-unirig-native.glb"
