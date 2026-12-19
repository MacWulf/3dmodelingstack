"""Run PixelArtistry UltraTex GGUF's documented texture phase on an existing GLB."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

# Reuse the local-only ComfyUI transport used by the TRELLIS.2 adapter.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from stack3d.adapters.trellis2 import api, free_port, validate_graph
from stack3d.godot import verify
from scripts.apply_ultratex import apply, load_glb, surface_signature


def graph(mesh, reference, seed, resolution=1024, steps=4, bake="sharp_anchor_v2",
          camera_fit="native_mesh_fit", uv_mode="keep_existing"):
    nodes = {}

    def add(name, kind, **inputs):
        nodes[name] = {"class_type": kind, "inputs": inputs}
        return [name, 0]

    model_file = add("mesh", "Load3DAdvanced", model_file=mesh, viewport_state="",
                     width=512, height=512)
    source = add("file_to_mesh", "UTXFileToMesh", file=model_file)
    image = add("reference", "LoadImage", image=reference)
    remover = add("background_model", "LoadBackgroundRemovalModel", bg_removal_name="birefnet.safetensors")
    mask = add("mask", "RemoveBackground", bg_removal_model=remover, image=image)
    uv = add("uv", "UTXUnwrapMeshUVV25", mesh=source, atlas_size=2048, uv_mode=uv_mode, padding=16)
    prepared = add("prepare", "UTXPrepareTextureV25", mesh=uv, reference=image, mask=mask,
                   alignment="front", mask_polarity="foreground", normal_mode="auto_smooth",
                   normal_view_resolution=resolution, camera_fit=camera_fit, image_margin_percent=0,
                   image_padding_pixels=0, reference_zoom=1)
    model = add("model", "UnetLoaderGGUF", unet_name="flux-2-klein-base-9b-Q4_0.gguf")
    vae = add("vae", "VAELoader", vae_name="flux2-vae.safetensors")
    clip = add("clip", "CLIPLoaderGGUF", clip_name="Qwen3-8B-Q4_K_M.gguf", type="flux2")
    positive = add("positive", "UTXTextEncode", clip=clip, text="")
    negative = add("negative", "UTXTextEncode", clip=clip, text="")
    for task, count, lora, extra in (("albedo", 12, "ultratex_flux2.safetensors", "guided"),
                                     ("mr", 6, "ultratex_flux2_mr.safetensors", "independent")):
        add(task, "UTXGenerateTextureViewsV23", source=prepared, model=model, vae=vae,
            positive=positive, negative=negative, lora_name=lora, lora_strength=1,
            decoder_name="ultratex_flux2_decoder.pt", task=task, view_resolution=resolution,
            view_count=count, seed=seed, steps=steps, guidance=4, denoise=1, sparse_retention=.2,
            extra_angle_mode=extra, extra_denoise=.55, extra_steps=4, tiled_decode=True)
    add("bake", "UTXFastSurfaceTextureBaker", albedo_setup=["albedo", 3], albedo_views=["albedo", 0],
        mr_setup=["mr", 3], mr_views=["mr", 0], texture_size=2048, completion="surface_fill",
        upscale_mode=bake, device="auto")
    add("save", "SaveGLB", mesh=["bake", 1], filename_prefix="ultratex/textured")
    for title, source_node, index in (("base_color", "bake", 2), ("roughness", "bake", 3),
                                      ("metallic", "bake", 4), ("aligned_reference", "prepare", 3),
                                      ("generated_albedo", "albedo", 2)):
        add(title, "SaveImage", images=[source_node, index], filename_prefix=f"ultratex/{title}")
    return nodes


def peak_sample(process, samples):
    import psutil
    vm = psutil.virtual_memory()
    samples["peak_system_ram_used_mib"] = max(samples.get("peak_system_ram_used_mib", 0),
                                               round((vm.total-vm.available)/2**20))
    try:
        children = process.children(recursive=True)
        rss = sum(p.memory_info().rss for p in (process, *children))
        samples["peak_process_working_set_mib"] = max(samples.get("peak_process_working_set_mib", 0),
                                                      round(rss / 2**20))
    except (psutil.AccessDenied, psutil.NoSuchProcess):
        pass
    try:
        report = subprocess.check_output(["nvidia-smi", "--query-gpu=memory.used",
                                          "--format=csv,noheader,nounits"],
                                         timeout=3, text=True, stderr=subprocess.DEVNULL)
        used = int(report.splitlines()[0])
        samples.setdefault("baseline_vram_used_mib", used)
        samples["peak_device_vram_used_mib"] = max(samples.get("peak_device_vram_used_mib", 0), used)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass


@contextmanager
def server(args, paths, port, log):
    command = [sys.executable, "-u", str(args.comfy / "main.py"), "--listen", "127.0.0.1",
               "--port", str(port), "--offline", "--disable-auto-launch", "--disable-metadata",
               "--disable-all-custom-nodes", "--whitelist-custom-nodes", "ultratex-modular",
               "ComfyUI-GGUF", "--reserve-vram", str(args.reserve_vram), "--lowvram",
               "--extra-model-paths-config", str(args.models_yaml)]
    for key, path in paths.items():
        command.extend((f"--{key}-directory", str(path)))
    env = {**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
           "HF_HUB_DISABLE_TELEMETRY": "1", "DO_NOT_TRACK": "1"}
    with log.open("w", encoding="utf-8") as handle:
        child = subprocess.Popen(command, cwd=args.comfy, env=env, stdin=subprocess.DEVNULL,
                                 stdout=handle, stderr=subprocess.STDOUT)
        try:
            yield child
        finally:
            child.terminate()
            try:
                child.wait(timeout=12)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


def run(args):
    import psutil
    work = args.output.resolve()
    work.mkdir(parents=True, exist_ok=False)
    paths = {key: work / key for key in ("input", "output", "temp", "user")}
    for path in paths.values():
        path.mkdir()
    mesh = paths["input"] / "geometry.glb"
    ref = paths["input"] / ("reference" + args.reference.suffix.lower())
    shutil.copyfile(args.mesh, mesh)
    shutil.copyfile(args.reference, ref)
    prompt = graph(mesh.name, ref.name, args.seed, args.resolution, args.steps, args.bake,
                   args.camera_fit, args.uv_mode)
    (work / "graph.json").write_text(json.dumps(prompt, indent=2), encoding="utf-8")
    port, log = free_port(), work / "comfy.log"
    started = time.monotonic()
    report = {"seed": args.seed, "view_resolution_requested": args.resolution,
              "view_resolution_executed": None, "steps": args.steps, "bake": args.bake,
              "camera_fit": args.camera_fit, "uv_mode": args.uv_mode, "status": "failed",
              "texture_size": 2048, "albedo_views": 12, "mr_views": 6,
              "reserve_vram_gib": args.reserve_vram, "fallback": None, "sample_interval_s": 1}
    try:
        with server(args, paths, port, log) as child:
            process = psutil.Process(child.pid)
            while time.monotonic() - started < 150:
                if child.poll() is not None:
                    raise RuntimeError(f"ComfyUI did not start, see {log}")
                peak_sample(process, report)
                try:
                    schemas = api(port, "/object_info")
                    break
                except OSError:
                    time.sleep(1)
            else:
                raise TimeoutError(f"ComfyUI startup timeout, see {log}")
            validate_graph(prompt, schemas)
            queued = api(port, "/prompt", {"prompt": prompt})
            prompt_id = queued["prompt_id"]
            while time.monotonic() - started < args.timeout:
                if child.poll() is not None:
                    raise RuntimeError(f"ComfyUI exited, see {log}")
                peak_sample(process, report)
                result = api(port, "/history/" + prompt_id).get(prompt_id)
                if result:
                    (work / "history.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
                    if result["status"]["status_str"] != "success":
                        raise RuntimeError(f"UltraTex execution failed, see {log}")
                    painted = list(paths["output"].rglob("textured*.glb"))
                    if len(painted) != 1:
                        raise RuntimeError("UltraTex did not produce exactly one textured GLB")
                    report.update(status="complete", view_resolution_executed=args.resolution)
                    return report, painted[0]
                time.sleep(1)
            raise TimeoutError(f"UltraTex inference timeout, see {log}")
    finally:
        report["elapsed_seconds"] = round(time.monotonic()-started, 2)
        (work / "measurements.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("comfy", "mesh", "reference", "output", "models_yaml"):
        parser.add_argument("--" + name.replace("_", "-"), type=Path, required=True)
    parser.add_argument("--resolution", choices=(1024, 2048), type=int, default=1024)
    parser.add_argument("--steps", type=int, default=4)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--reserve-vram", type=float, default=2.5)
    parser.add_argument("--timeout", type=int, default=1600)
    parser.add_argument("--bake", choices=("sharp_anchor_v2", "fast_detail"), default="sharp_anchor_v2")
    parser.add_argument("--camera-fit", choices=("native_mesh_fit", "custom"), default="native_mesh_fit")
    parser.add_argument("--uv-mode", choices=("keep_existing", "comfy_gpu"), default="keep_existing")
    parser.add_argument("--rigged", type=Path, help="GLB whose Base Color to replace after a verified UV match")
    parser.add_argument("--godot", help="Godot executable for native bone/animation verification")
    args = parser.parse_args()
    args.comfy = args.comfy.resolve()
    args.models_yaml = args.models_yaml.resolve()
    if args.godot and not args.rigged:
        parser.error("--godot requires --rigged")
    if args.rigged and (args.uv_mode != "keep_existing" or
                        surface_signature(*load_glb(args.mesh)) != surface_signature(*load_glb(args.rigged))):
        parser.error("The rigged and paint meshes must have matching geometry and UVs")
    report, painted = run(args)
    if args.rigged:
        result = args.output / "character.glb"
        transfer = apply(args.rigged, painted, result)
        (args.output / "transfer.json").write_text(json.dumps(transfer, indent=2), encoding="utf-8")
        if args.godot:
            log = verify(result, executable=args.godot, animated=True)
            (args.output / "godot-verify.log").write_text(log, encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
