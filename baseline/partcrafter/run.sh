#!/usr/bin/env bash
set -euo pipefail
[[ $# -ge 1 ]] || { echo "Usage: bash run.sh INSTALL_DIRECTORY --image IMAGE --output NEW_DIRECTORY --parts N" >&2; exit 2; }
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="$(realpath -m "$1")"
shift
revision=3d773bf02fad51c7ab31a5615573fec93b287b30
[[ -x "$root/.venv/bin/python" && "$(git -C "$root/source" rev-parse HEAD)" == "$revision" && -z "$(git -C "$root/source" status --porcelain --untracked-files=no)" ]] || {
    echo 'Missing or changed PartCrafter installation. Run bootstrap.sh in a clean directory.' >&2; exit 2;
}
[[ -f "$root/weights/.verified-partcrafter-v1" ]] || {
    echo "Missing verified weights. Run bootstrap.sh first." >&2; exit 2;
}
export PYTHONPATH="$root/source"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_IMPLICIT_TOKEN=1
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
exec "$root/.venv/bin/python" -u "$here/run.py" "$@" --weights "$root/weights"
