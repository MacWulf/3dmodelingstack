"""Generate candidate modular geometry locally from a single prop image."""
import argparse
import json
from pathlib import Path
import time

COLORS = [(92, 161, 197), (222, 129, 83), (130, 170, 104), (167, 127, 203),
          (215, 174, 76), (97, 173, 165), (121, 142, 208), (207, 103, 113)]


def arguments(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--weights", type=Path, required=True)
    cli.add_argument("--image", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True, help="New run directory")
    cli.add_argument("--parts", type=int, choices=range(2, 17), required=True)
    cli.add_argument("--tokens", type=int, choices=(512, 768, 1024), default=1024)
    cli.add_argument("--seed", type=int, default=42151)
    args = cli.parse_args(argv)
    if not 0 <= args.seed < 2**32:
        cli.error("--seed must be between 0 and 4294967295")
    if not args.image.is_file():
        cli.error("input image not found")
    if args.output.exists() or args.output.is_symlink():
        cli.error("use a new output directory")
    return args


def export_parts(parts, expected, target, metadata, input_image=None):
    """Write independent meshes in their original shared coordinates."""
    import numpy as np
    import trimesh
    from trimesh.visual.material import PBRMaterial
    from trimesh.visual.texture import TextureVisuals

    if len(parts) != expected or any(
        not isinstance(p, trimesh.Trimesh) or len(p.faces) < 2 or not np.isfinite(p.vertices).all()
        for p in parts
    ):
        raise ValueError("PartCrafter returned missing/invalid geometry; no complete asset was published.")
    target.mkdir(parents=True, exist_ok=False)
    scene = trimesh.Scene()
    entries = []
    for i, original in enumerate(parts):
        name = f"part_{i:02}"
        mesh = original.copy()
        mesh.visual = TextureVisuals(material=PBRMaterial(
            name=name, baseColorFactor=(*COLORS[i % len(COLORS)], 255),
            metallicFactor=0, roughnessFactor=0.8,
        ))
        filename = f"{name}.glb"
        mesh.export(target / filename)
        scene.add_geometry(mesh, node_name=name, geom_name=name)
        entries.append({"file": filename, "triangles": len(mesh.faces),
                        "watertight": bool(mesh.is_watertight), "bounds": mesh.bounds.tolist()})
    scene.export(target / "object.glb")
    if input_image is not None:
        input_image.save(target / "input.png")
    (target / "manifest.json").write_text(json.dumps({
        **metadata, "status": "needs_visual_review", "requested_parts": expected,
        "parts": entries, "assembly": "object.glb",
    }, indent=2) + "\n", encoding="utf-8")


def main(argv=None):
    args = arguments(argv)
    import numpy as np
    import torch
    from accelerate.utils import set_seed
    from src.models.briarmbg import BriaRMBG
    from src.pipelines.pipeline_partcrafter import PartCrafterPipeline
    from src.utils.image_utils import prepare_image

    if not torch.cuda.is_available():
        raise RuntimeError("PartCrafter requires CUDA")
    set_seed(args.seed)
    torch.cuda.reset_peak_memory_stats()
    mask_model = BriaRMBG.from_pretrained(
        str(args.weights / "RMBG-1.4"), local_files_only=True).cuda().eval()
    image = prepare_image(str(args.image), bg_color=np.ones(3), rmbg_net=mask_model).convert("RGB")
    del mask_model
    torch.cuda.empty_cache()
    pipe = PartCrafterPipeline.from_pretrained(
        str(args.weights / "PartCrafter"), local_files_only=True,
        torch_dtype=torch.float16, use_safetensors=True,
    ).to("cuda", torch.float16)
    with torch.inference_mode():
        start = time.perf_counter()
        parts = pipe(image=[image] * args.parts, attention_kwargs={"num_parts": args.parts},
                     num_tokens=args.tokens, num_inference_steps=50, guidance_scale=7.,
                     max_num_expanded_coords=1e9, use_flash_decoder=False,
                     generator=torch.Generator(device="cuda").manual_seed(args.seed)).meshes
        torch.cuda.synchronize()
        elapsed = time.perf_counter() - start
    export_parts(parts, args.parts, args.output, {
        "seed": args.seed, "tokens_per_part": args.tokens, "inference_steps": 50,
        "seconds_inference": round(elapsed, 2),
        "peak_reserved_gpu_gib": round(torch.cuda.max_memory_reserved() / 2**30, 2),
    }, input_image=image)
    print(f"{args.output}: {args.parts} meshes; visual review still required.")


if __name__ == "__main__":
    main()
