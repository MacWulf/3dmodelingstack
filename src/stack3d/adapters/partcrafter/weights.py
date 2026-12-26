"""Fetch only official safetensors/configs, not pickled weights or remote code."""
import hashlib
from pathlib import Path

import runpy
_process_policy = runpy.run_path(str(Path(__file__).resolve().parents[2] / "process.py"))
hidden_run = _process_policy["hidden_run"]
import sys
import subprocess

MODELS = {
    "PartCrafter": ("wgsxm/PartCrafter", "69a0ffc1dad5e48e7e5ed91c0609f2b1276eb31f", {
        "image_encoder_dinov2/model.safetensors": "aa0b83921a3339259fb1ef684ce63c9d09b5a45f9998e0789a0ad4cba318b07b",
        "transformer/diffusion_pytorch_model.safetensors": "915aba1d29c626d960305a0d36a6edb7798288a19c6724388b005c2fa53bcbf8",
        "vae/diffusion_pytorch_model.safetensors": "b43b006e5692223877427cdb568c2c1477f52a2d226db4d5eb354b4886c167a4",
    }),
    "RMBG-1.4": ("briaai/RMBG-1.4", "da1d078376e6691105a5530a374a010627fc60b5", {
        "model.safetensors": "46ef7fe46f2ae284d8f1aaa24bfa5fca5ef25a34e2c7caa890a0029eb100e87f",
    }),
}


def fetch(root, native_http=False):
    from huggingface_hub import snapshot_download
    root.mkdir(parents=True, exist_ok=True)
    marker = root / ".verified-partcrafter-v1"
    marker.unlink(missing_ok=True)
    for name, (repo, revision, files) in MODELS.items():
        local = root / name
        snapshot_download(repo_id=repo, revision=revision, local_dir=local,
                          allow_patterns=["*.json"] if native_http else ["*.json", *files])
        for file, digest in files.items():
            dest = local / file
            if native_http and not dest.is_file():
                dest.parent.mkdir(parents=True, exist_ok=True)
                temp = dest.with_suffix(".part")
                hidden_run([
                    "curl.exe", "-fL", "--retry", "3",
                    f"https://huggingface.co/{repo}/resolve/{revision}/{file}",
                    "-o", str(temp),
                ], check=True)
                with temp.open("rb") as source:
                    if hashlib.file_digest(source, "sha256").hexdigest() != digest:
                        raise RuntimeError(f"Unexpected digest for {name}/{file}")
                temp.replace(dest)
            with dest.open("rb") as source:
                found = hashlib.file_digest(source, "sha256").hexdigest()
            if found != digest:
                raise RuntimeError(f"Unexpected digest for {name}/{file}; do not run this installation.")

    marker.touch(exist_ok=False)


if __name__ == "__main__":
    fetch(Path(sys.argv[1]), native_http="--native-http" in sys.argv[2:])
