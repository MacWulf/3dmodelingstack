#!/usr/bin/env bash
set -euo pipefail
[[ $# == 1 ]] || { echo "Usage: bash bootstrap.sh INSTALL_DIRECTORY" >&2; exit 2; }
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="$(realpath -m "$1")"
uv="${UV:-uv}"
revision=3d773bf02fad51c7ab31a5615573fec93b287b30
mkdir -p "$root"
cd "$root"
if [[ ! -e source ]]; then
    git clone --no-checkout https://github.com/wgsxm/PartCrafter.git source
    git -C source checkout --detach "$revision"
fi
[[ "$(git -C source rev-parse HEAD)" == "$revision" && -z "$(git -C source status --porcelain --untracked-files=no)" ]] || {
    echo 'Wrong or modified PartCrafter source. Use a fresh installation directory.' >&2; exit 2;
}
[[ -x .venv/bin/python ]] || "$uv" venv --python 3.11.18 .venv
"$uv" pip install --python .venv/bin/python --index-url https://download.pytorch.org/whl/cu128 torch==2.7.1 torchvision==0.22.1
"$uv" pip install --python .venv/bin/python --no-deps https://data.pyg.org/whl/torch-2.7.0%2Bcu128/torch_cluster-1.6.3%2Bpt27cu128-cp311-cp311-linux_x86_64.whl
"$uv" pip install --python .venv/bin/python -r "$here/requirements.txt"
.venv/bin/python -c 'import torch; assert torch.cuda.is_available(), "CUDA unavailable"; print(torch.cuda.get_device_name())'
HF_HUB_DISABLE_IMPLICIT_TOKEN=1 .venv/bin/python "$here/weights.py" "$root/weights"
