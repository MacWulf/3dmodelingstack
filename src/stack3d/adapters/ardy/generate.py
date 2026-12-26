"""Run an explicitly provisioned local ARDY-SOMA model with a reviewed LLM2Vec embedding.

The encoder is a separate component; this program never downloads a model.
Run with the isolated upstream ARDY Python environment.
"""

import argparse
import os
import subprocess
import tempfile
from pathlib import Path

import runpy
_process_policy = runpy.run_path(str(Path(__file__).resolve().parents[2] / "process.py"))
hidden_run = _process_policy["hidden_run"]

import numpy as np
import torch

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"


def prompt_embedding(args):
    if args.embedding is not None:
        if args.encoder_model is not None:
            raise ValueError("--encoder-model needs --encoder")
        return read_embedding(args.embedding)
    if not args.encoder_model or not args.encoder_model.is_file():
        raise ValueError("Provide a local --encoder-model GGUF")
    with tempfile.TemporaryDirectory() as work:
        prompt = Path(work) / "prompt.txt"
        output = Path(work) / "prompt.f32"
        prompt.write_bytes(args.prompt.encode("utf-8"))
        hidden_run(
            [args.encoder.resolve(strict=True), args.encoder_model.resolve(), prompt, output],
            check=True,
        )
        return read_embedding(output)


def read_embedding(path):
    if path.stat().st_size != 4096 * 4:
        raise ValueError("Expected exactly 16384 embedding bytes")
    embedding = np.fromfile(path, dtype="<f4")
    if not np.isfinite(embedding).all() or not np.linalg.norm(embedding):
        raise ValueError("Expected finite nonzero 4096-value LLM2Vec embedding")
    return embedding


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoints-dir", required=True, type=Path)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--encoder", type=Path, help="Local kmd-encode executable")
    parser.add_argument("--encoder-model", type=Path, help="Local LLM2Vec GGUF")
    source.add_argument(
        "--embedding",
        type=Path,
        help="4096 little-endian float32 LLM2Vec values for this exact prompt",
    )
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--duration", type=float, default=4)
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--steps", type=int, help="Default: full checkpoint schedule")
    parser.add_argument(
        "--constraints",
        type=Path,
        help="Optional reviewed upstream ARDY constraints JSON",
    )
    args = parser.parse_args()
    if (
        args.output.suffix != ".npz"
        or args.output.exists()
        or not 0.5 <= args.duration <= 20
        or not args.prompt.strip()
    ):
        raise ValueError("Use a new .npz output and a short, nonempty prompt")
    checkpoint = args.checkpoints_dir / "ARDY-SOMA-RP-30FPS-Horizon60"
    for filename in ("config.yaml", "denoiser.safetensors", "tokenizer.safetensors"):
        if not (checkpoint / filename).is_file():
            raise FileNotFoundError(checkpoint / filename)
    if args.device == "cuda" and not torch.cuda.is_available():
        raise ValueError("Requested CUDA device unavailable")
    embedding = prompt_embedding(args)
    from ardy.constraints import load_constraints_lst
    from ardy.model import load_model
    from ardy.motion_rep.tools import length_to_mask
    from ardy.skeleton import SOMASkeleton30
    from ardy.tools import seed_everything

    seed_everything(args.seed)
    model = load_model(
        "ARDY-SOMA-RP-30FPS-Horizon60",
        device=args.device,
        checkpoints_dir=str(args.checkpoints_dir.resolve()),
        text_encoder=False,
    )
    if not isinstance(model.skeleton, SOMASkeleton30):
        raise ValueError("Expected exact SOMA30 skeleton")
    if args.steps is None:
        args.steps = int(model.diffusion.num_base_steps)
    if not 1 <= args.steps <= model.diffusion.num_base_steps:
        raise ValueError("Steps outside checkpoint schedule")
    fps = model.motion_rep.fps
    frames = round(args.duration * fps)
    lengths = torch.tensor([frames], device=args.device)
    constraints = (
        load_constraints_lst(str(args.constraints), model.skeleton)
        if args.constraints
        else []
    )
    observed, mask = None, None
    if constraints:
        if any(
            int(c.frame_indices.min()) < 0 or int(c.frame_indices.max()) >= frames
            for c in constraints
        ):
            raise ValueError("Constraint exceeds clip")
        observed, mask = model.motion_rep.create_conditions_from_constraints_batched(
            constraints, lengths, to_normalize=True, device=args.device
        )
    with torch.no_grad():
        raw = model(
            [args.prompt],
            frames,
            num_denoising_steps=args.steps,
            pad_mask=length_to_mask(lengths),
            first_heading_angle=torch.zeros(1, device=args.device),
            motion_mask=mask,
            observed_motion=observed,
            cfg_weight=(2.0, 2.0) if constraints else 2.0,
            text_feat=torch.from_numpy(embedding.copy())
            .to(args.device)
            .reshape(1, 1, 4096),
            text_pad_mask=torch.ones((1, 1), dtype=torch.bool, device=args.device),
        )
        output = model.motion_rep.inverse(raw, is_normalized=True)
    keys = (
        "posed_joints",
        "global_rot_mats",
        "local_rot_mats",
        "root_positions",
        "foot_contacts",
    )
    arrays = {k: output[k][0].detach().cpu().numpy() for k in keys if k in output}
    if not all(np.isfinite(v).all() for v in arrays.values()):
        raise ValueError("Invalid generated motion")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("xb") as stream:
        np.savez(
            stream,
            **arrays,
            neutral_joints=model.skeleton.neutral_joints.cpu().numpy(),
            names=np.asarray(model.skeleton.bone_order_names),
            fps=fps,
            prompt=args.prompt,
            seed=args.seed,
            steps=args.steps,
        )
    print("ARDY motion generated:", frames, "frames", fps, "fps")


if __name__ == "__main__":
    main()
