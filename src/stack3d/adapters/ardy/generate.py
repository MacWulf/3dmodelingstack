"""Run an explicitly provisioned local ARDY-SOMA model with a reviewed LLM2Vec embedding.

The encoder is a separate component; this program never downloads a model.
Run with the isolated upstream ARDY Python environment.
"""

import argparse
import os
from pathlib import Path

import numpy as np
import torch

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoints-dir", required=True, type=Path)
    parser.add_argument(
        "--embedding",
        required=True,
        type=Path,
        help="4096 little-endian float32 LLM2Vec values for this exact prompt",
    )
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--duration", type=float, default=4)
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--steps", type=int, default=10)
    parser.add_argument(
        "--constraints",
        type=Path,
        help="Optional reviewed upstream ARDY constraints JSON",
    )
    args = parser.parse_args()
    if (
        args.output.exists()
        or not 0.5 <= args.duration <= 20
        or not args.prompt.strip()
    ):
        raise ValueError("Use a new output and a short, nonempty prompt")
    embedding = np.fromfile(args.embedding, dtype="<f4")
    if (
        embedding.shape != (4096,)
        or not np.isfinite(embedding).all()
        or not np.linalg.norm(embedding)
    ):
        raise ValueError("Expected finite nonzero 4096-value LLM2Vec embedding")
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
        if max(int(c.frame_indices.max()) for c in constraints) >= frames:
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
            cfg_weight=2.0,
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
    np.savez(
        args.output,
        **arrays,
        neutral_joints=model.skeleton.neutral_joints.cpu().numpy(),
        names=np.asarray(model.skeleton.bone_order_names),
        fps=fps,
        prompt=args.prompt,
    )
    print("ARDY motion generated:", frames, "frames", fps, "fps")


if __name__ == "__main__":
    main()
