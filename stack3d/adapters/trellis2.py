"""Local native ComfyUI TRELLIS.2 INT8 image-to-PBR-GLB adapter.

The graph follows Comfy-Org's native Trellis2/Pixal3D example, with only
the Trellis branch and smaller mesh/texture settings for laptop GPUs.
No custom nodes, external inference APIs or persistent listening server.
"""
import argparse
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError

# Do not route even localhost requests through an environment proxy.
HTTP = build_opener(ProxyHandler({}))
MODEL_FILES = (
    ("Comfy-Org/TRELLIS.2", "diffusion_models/trellis_2_int8_convrot.safetensors"),
    ("Comfy-Org/TRELLIS.2", "vae/trellis_2_shape_vae_bf16.safetensors"),
    ("Comfy-Org/TRELLIS.2", "vae/trellis_2_texture_vae_bf16.safetensors"),
    ("Comfy-Org/TRELLIS.2", "clip_vision/dino_v3_vit_l.safetensors"),
    ("Comfy-Org/BiRefNet", "background_removal/birefnet.safetensors"),
)
PROFILE_RESOLUTIONS = (512, 1024)


def graph(resolution, seed, image="reference.png", target_triangles=None, raw_only=False):
    if resolution not in PROFILE_RESOLUTIONS:
        raise ValueError("Supported laptop profiles: 512, 1024")
    if target_triangles is not None and (type(target_triangles) is not int or not (target_triangles == 0 or 100 <= target_triangles <= 200000)):
        raise ValueError("target_triangles must be 0 (no decimation) or between 100 and 200000")
    nodes = {}
    def add(key, cls, **inputs):
        nodes[key] = {"class_type": cls, "inputs": inputs}
        return [key, 0]
    def out(key, index=0):
        return [key, index]
    def sample(key, model, stage, steps, cfg, scheduler="normal", offset=0):
        return add(key, "KSampler", model=model, positive=out(stage), negative=out(stage, 1),
                   latent_image=out(stage, 2), seed=(seed+offset) % (2**64), steps=steps,
                   cfg=cfg, sampler_name="euler", scheduler=scheduler, denoise=1.0)
    img = add("image", "LoadImage", image=image)
    bg = add("bg", "LoadBackgroundRemovalModel", bg_removal_name="birefnet.safetensors")
    mask = add("mask", "RemoveBackground", bg_removal_model=bg, image=img)
    cropped = add("crop", "ImageCropToMask", images=img, masks=mask, width=1024, height=1024,
                  pad_factor=1.0, grow_mask=0, background="#000000")
    clip = add("clip", "CLIPVisionLoader", clip_name="dino_v3_vit_l.safetensors")
    cond = add("cond", "Trellis2Conditioning", clip_vision_model=clip, image=cropped)
    model = add("model", "UNETLoader", unet_name="trellis_2_int8_convrot.safetensors", weight_dtype="default")
    shape_vae = add("shape_vae", "VAELoader", vae_name="trellis_2_shape_vae_bf16.safetensors")
    struct_cfg = add("struct_cfg", "CFGOverride", model=model, cfg=1.0, start_percent=0.667, end_percent=1.0)
    struct_rescale = add("struct_rescale", "RescaleCFG", model=struct_cfg, multiplier=0.7)
    struct_model = add("struct_model", "ModelSamplingSD3", model=struct_rescale, shift=5.0)
    empty = add("empty", "EmptyTrellis2LatentStructure", batch_size=1)
    structure = add("structure", "KSampler", model=struct_model, positive=cond, negative=out("cond",1),
                    latent_image=empty, seed=seed, steps=12, cfg=7.5, sampler_name="euler",
                    scheduler="normal", denoise=1.0)
    voxel = add("voxel", "VaeDecodeStructureTrellis2", samples=structure, vae=shape_vae, resolution="32")
    add("shape_stage", "Trellis2ShapeStage", positive=cond, negative=out("cond",1), voxel=voxel)
    shape_cfg = add("shape_cfg", "CFGOverride", model=model, cfg=1.0, start_percent=0.769, end_percent=1.0)
    shape_model = add("shape_model", "RescaleCFG", model=shape_cfg, multiplier=0.5)
    shape = sample("shape", shape_model, "shape_stage", 20, 7.5, offset=1)
    stage = "shape_stage"
    if resolution == 1024:
        add("upsample", "Trellis2UpsampleStage", positive=out(stage), negative=out(stage,1),
            shape_latent=shape, vae=shape_vae, target_resolution=1024)
        stage = "upsample"
        shape = sample("refine", shape_model, stage, 12, 7.5, "simple", 2)
    mesh = add("mesh", "VaeDecodeShapeTrellis", samples=shape, vae=shape_vae)
    if raw_only:
        add("raw_save", "SaveGLB", mesh=mesh, filename_prefix="raw_shape")
        return nodes
    tex_vae = add("tex_vae", "VAELoader", vae_name="trellis_2_texture_vae_bf16.safetensors")
    add("texture_stage", "Trellis2TextureStage", positive=out(stage), negative=out(stage,1), shape_latent=shape)
    tex = sample("tex", model, "texture_stage", 12, 1.0, offset=3)
    colors = add("colors", "VaeDecodeTextureTrellis", samples=tex, vae=tex_vae, shape_subdivides=out("mesh",1))
    # Keep the generated high poly as the projection surface; simplify only the output.
    small = mesh if target_triangles == 0 else add(
        "decimate", "DecimateMesh", mesh=mesh,
        target_face_count=target_triangles if target_triangles is not None else (50000 if resolution==512 else 100000),
        placement_mode="midpoint")
    smooth = add("smooth", "MeshSmoothNormals", mesh=small, crease_angle=180.0)
    uv = add("uv", "UnwrapMesh", mesh=smooth, segmenter="pec", resolution=1024, padding=1, weld_distance=0.0002)
    base = add("bake", "BakeTextureFromVoxel", mesh=uv, voxel_colors=colors, reference_mesh=mesh, texture_size=1024)
    textured = add("pbr", "ApplyTextureToMesh", mesh=uv, base_color=base, metallic=out("bake",1),
                   roughness=out("bake",2))
    add("save", "SaveGLB", mesh=textured, filename_prefix="stack3d")
    return nodes


def read_glb(path, require_pbr=True):
    """Check that the GLB is structurally recognizable and actually has PBR textures."""
    with Path(path).open("rb") as f:
        magic, version, length = struct.unpack("<4sII", f.read(12))
        if magic != b"glTF" or version != 2 or length != Path(path).stat().st_size:
            raise ValueError("Invalid GLB header")
        size, kind = struct.unpack("<I4s", f.read(8))
        if kind != b"JSON" or size > length-20:
            raise ValueError("Invalid GLB JSON chunk")
        doc = json.loads(f.read(size))
    if not doc.get("meshes"):
        raise ValueError("GLB has no mesh")
    if require_pbr and (not doc.get("images") or not any(
        "baseColorTexture" in m.get("pbrMetallicRoughness", {}) and
        "metallicRoughnessTexture" in m.get("pbrMetallicRoughness", {}) for m in doc.get("materials", [])
    )):
        raise ValueError("GLB has no textured PBR mesh")
    return doc


def api(port, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = Request(f"http://127.0.0.1:{port}{path}", data=data,
                  headers={"Content-Type": "application/json"})
    try:
        with HTTP.open(req, timeout=15) as result:
            return json.load(result)
    except HTTPError as exc:
        raise RuntimeError(f"Local ComfyUI HTTP {exc.code}: {exc.read().decode('utf-8', errors='replace')}") from exc


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def validate_graph(nodes, schemas):
    for key, node in nodes.items():
        cls = node["class_type"]
        if cls not in schemas:
            raise RuntimeError(f"Missing native ComfyUI node {cls}; reinstall pinned version")
        spec = schemas[cls]["input"]
        missing = set(spec.get("required", {})) - node["inputs"].keys()
        if missing:
            raise RuntimeError(f"ComfyUI schema mismatch for {key}/{cls}: missing {sorted(missing)}")


def _run_once(repo, reference, output, resolution, seed, deadline, target_triangles=None, archive_raw=False):
    port = free_port()
    log = output.with_name(output.stem + f".trellis-{resolution}.log")
    with tempfile.TemporaryDirectory(prefix="stack3d-trellis-") as directory:
        root = Path(directory)
        inp, outdir, tmp, user = (root/name for name in ("input","output","temp","user"))
        for path in (inp,outdir,tmp,user):
            path.mkdir()
        # Pillow is installed in model environment. Normalize format without changing image geometry.
        from PIL import Image, ImageOps
        with Image.open(reference) as image:
            rgba = ImageOps.exif_transpose(image).convert("RGBA")
            flat = Image.new("RGBA", rgba.size, "white")
            flat.alpha_composite(rgba)
            flat.convert("RGB").save(inp/"reference.png")
        env = {**os.environ, "HF_HUB_OFFLINE":"1", "TRANSFORMERS_OFFLINE":"1",
               "HF_HUB_DISABLE_TELEMETRY":"1", "DO_NOT_TRACK":"1"}
        cmd = [sys.executable, "-u", str(repo/"main.py"), "--listen", "127.0.0.1",
               "--port", str(port), "--offline", "--disable-all-custom-nodes",
               "--disable-auto-launch", "--disable-metadata", "--input-directory", str(inp),
               "--output-directory", str(outdir), "--temp-directory", str(tmp),
               "--user-directory", str(user)]
        nodes = graph(resolution, seed, target_triangles=target_triangles)
        with log.open("w", encoding="utf-8") as handle:
            process = subprocess.Popen(cmd, cwd=repo, env=env, stdout=handle, stderr=subprocess.STDOUT)
            try:
                startup_deadline = min(deadline, time.monotonic()+180)
                while time.monotonic() < startup_deadline:
                    if process.poll() is not None:
                        raise RuntimeError(f"ComfyUI exited during startup; see {log}")
                    try:
                        schemas = api(port, "/object_info")
                    except OSError:
                        time.sleep(2)
                        continue
                    validate_graph(nodes, schemas)
                    break
                else:
                    raise TimeoutError(f"ComfyUI startup timeout; see {log}")
                def execute_prompt(prompt):
                    validate_graph(prompt, schemas)
                    queued = api(port, "/prompt", {"prompt":prompt, "client_id":secrets.token_hex(16)})
                    prompt_id = queued["prompt_id"]
                    while time.monotonic() < deadline:
                        if process.poll() is not None:
                            raise RuntimeError(f"ComfyUI process died; see {log}")
                        history = api(port, "/history/"+prompt_id).get(prompt_id)
                        if history:
                            status = history.get("status", {})
                            if status.get("status_str") != "success":
                                raise RuntimeError(f"ComfyUI inference failed: {status.get('messages', [])}; see {log}")
                            return
                        time.sleep(2)
                    raise TimeoutError(f"ComfyUI inference timeout; see {log}")

                if target_triangles == 0 or archive_raw:
                    # Run the geometry output FIRST. Keep it even if later UV/texturing fails.
                    # Identical shared node IDs and inputs allow ComfyUI to reuse cached shape.
                    execute_prompt(graph(resolution, seed, raw_only=True))
                    raw_files = list(outdir.rglob("raw_shape_*.glb"))
                    if len(raw_files) != 1:
                        raise RuntimeError(f"Expected one raw shape GLB; see {log}")
                    read_glb(raw_files[0], require_pbr=False)
                    shutil.copyfile(raw_files[0], output.with_name(f"raw_shape-{resolution}.glb"))
                execute_prompt(nodes)
                files = list(outdir.rglob("stack3d_*.glb"))
                if len(files) != 1:
                    raise RuntimeError(f"Expected one GLB; got {len(files)}; see {log}")
                read_glb(files[0])
                shutil.copyfile(files[0], output)
                return
            finally:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def run(repo, brief, output, resolution=1024, seed=None, timeout=1650):
    repo, output = Path(repo).resolve(), Path(output).resolve()
    for path in [repo/"main.py", *(repo/"models"/name for _,name in MODEL_FILES)]:
        if not path.is_file():
            raise FileNotFoundError(path)
    data = json.loads(Path(brief).read_text(encoding="utf-8"))
    refs = data["references"]
    target = data.get("target_triangles")
    archive_raw = data.get("archive_raw", False)
    if type(archive_raw) is not bool:
        raise ValueError("archive_raw must be a boolean")
    if target is not None and (type(target) is not int or not (target == 0 or 100 <= target <= 200000)):
        raise ValueError("target_triangles must be 0 (no decimation) or between 100 and 200000")
    if len(refs) != 1:
        raise ValueError("TRELLIS.2 requires exactly one reference image")
    seed = secrets.randbits(64) if seed is None else seed
    deadline = time.monotonic()+timeout
    output.with_name(output.stem+".trellis-settings.json").write_text(json.dumps({
        "seed": seed, "requested_resolution": resolution, "target_triangles": target,
        "archive_raw": archive_raw or target == 0}, indent=2), encoding="utf-8")
    try:
        _run_once(repo, Path(refs[0]).resolve(), output, resolution, seed, deadline, target, archive_raw)
        return resolution
    except RuntimeError as err:
        log = output.with_name(output.stem + f".trellis-{resolution}.log")
        evidence = str(err) + (log.read_text(encoding="utf-8", errors="replace")[-20000:] if log.exists() else "")
        if resolution != 1024 or not any(x in evidence.lower() for x in ("out of memory", "outofmemoryerror", "cuda error: memory allocation")):
            raise
        # A fresh process frees CUDA allocations. Do not retry other failure types.
        if deadline-time.monotonic() < 120:
            raise
        _run_once(repo, Path(refs[0]).resolve(), output, 512, seed, deadline, target, archive_raw)
        return 512


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("repo","brief","output"):
        p.add_argument("--"+arg, required=True)
    p.add_argument("--resolution", type=int, choices=PROFILE_RESOLUTIONS, default=1024)
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--timeout", type=int, default=1650)
    a = p.parse_args()
    used = run(a.repo,a.brief,a.output,a.resolution,a.seed,a.timeout)
    print(f"TRELLIS.2 completed at {used}", flush=True)


if __name__ == "__main__":
    main()
