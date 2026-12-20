#!/usr/bin/env bash
# The operator supplies a separately installed SkinTokens environment and weights.
set -euo pipefail
[[ $# == 3 ]] || { echo "Usage: skin-tokens.sh INSTALL_DIR RIGGED_SOURCE_GLB NEW_CANDIDATE_GLB" >&2; exit 2; }
install="$(realpath -e "$1")"
source="$(realpath -e "$2")"
output="$(realpath -m "$3")"
[[ ! -e "$output" && -f "$source" && "$source" != "$output" ]] || {
    echo 'Keep the original and choose a new candidate path.' >&2; exit 2;
}
[[ -x "$install/.venv/bin/python" && -f "$install/demo.py" ]] || {
    echo 'SkinTokens is not installed at the supplied path.' >&2; exit 2;
}
[[ "$(git -C "$install" rev-parse HEAD)" == 273b691d35989d71cd17ff2895fdc735097b92d1 ]] || {
    echo 'Unexpected SkinTokens revision; use the documented checkout.' >&2; exit 2;
}
mkdir -p "$(dirname "$output")"
cd "$install"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
export PYOPENGL_PLATFORM=egl PYTHONUNBUFFERED=1
.venv/bin/python demo.py --input "$source" --output "$output" --use_skeleton --use_transfer
[[ -s "$output" ]]
