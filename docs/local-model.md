# Local AI provider: TRELLIS.2 (INT8)

Selected for the target Windows laptop (RTX 4080 Laptop GPU, 12 GiB VRAM,
64 GiB RAM) as a high-quality practical candidate. It generates geometry,
UV mapping, base color, metallic and roughness textures from a single
reference image, without per-generation fees or service login. Microsoft
TRELLIS.2's 4B model is MIT-licensed; the ComfyUI repackaged checkpoint is
also marked MIT. Check separate DINOv3/BiRefNet and other dependency terms
if redistributing the stack. The original model's memory requirements are
higher, so we use the native ComfyUI INT8 implementation with CPU offload.
This has not yet been benchmarked on the target laptop. No AAA production
quality or specific VRAM usage is guaranteed.

## One-time setup on the Windows PC

From the existing repository folder, in PowerShell:

```powershell
git pull
.\.venv\Scripts\python.exe .\scripts\install_local_model.py
```

If the MCP server uses an asset workspace other than the repository's
`workspace` directory, pass the **same** absolute path:

```powershell
.\.venv\Scripts\python.exe .\scripts\install_local_model.py --workspace "C:\path\to\asset-workspace"
```

Keep at least 22 GiB available for the first install (weights total roughly
8–9 GB, plus CUDA/Python/runtime/cache). Close other GPU-heavy programs.
The NVIDIA driver must support the stable CUDA 13.0 PyTorch wheel, as
recommended by current ComfyUI installation instructions. The user does
not need to install a full CUDA SDK. The script checks CUDA with an actual
GPU operation and stops if unsupported; it does not install drivers or
change system security settings. A new virtual environment keeps model
dependencies isolated from your orchestrator `.venv`.

The installer clones the official ComfyUI project at the recorded commit,
downloads only the required public safetensors files anonymously, runs a
real image-to-PBR-GLB smoke test and registers `trellis2-local` only when
that succeeds. The model weights, runtime and smoke evidence are under
`%LOCALAPPDATA%\3d-asset-orchestrator\local-models\trellis2\`
(or `--install-dir` to choose another disk). You can rerun setup without
redownloading completed weights. The smoke artifact is `smoke/smoke.glb`;
local ComfyUI logs are alongside it. An optional `--reference PATH`
runs the smoke against your own single image rather than the synthetic
mushroom fixture. `--resolution 512` selects the lower-pressure profile.

## Use through MCP

Create an approved image-mode asset brief with **exactly one** reference
and a realistic available VRAM value (e.g. `vram_gb=10`). Select
`trellis2-local` if eligible, then use the existing Blender processing,
GLB export, previews, Godot check and review loop. Image input is required;
text-to-image, multiview conditioning, rigging and animation generation
are separate future stages.

The default 1024 geometry profile uses the native cascade, a 100k-face
target and 1024px PBR base color/metallic/roughness maps. On explicit CUDA
out-of-memory failure, one retry in a fresh process uses the native 512
non-cascade profile and a 50k-face target. The successful installation
profile is recorded in provider configuration. These are working targets,
not guarantees. Normal and ambient-occlusion maps, animation-grade
retopology, skeleton and weights are not part of this laptop profile.
Visual QA remains the workflow's responsibility. The provider does not
interpret textual revision notes; for deliberate changes, supply a revised
reference image. New runs use different seeds unless a seed is explicitly
specified in the CLI for experiments.

The adapter starts one temporary ComfyUI process per call, bound only to
127.0.0.1, with offline mode, custom nodes disabled and metadata disabled.
The input/output directories are temporary; the requested output and
local diagnostics remain. No persistent service, account, API key, paid
operation, or upload is used at inference time. No user paths, weights,
credentials, reference images or generated models belong in Git.

## Sources

- [Microsoft TRELLIS.2](https://github.com/microsoft/TRELLIS.2)
- [ComfyUI native TRELLIS.2 integration](https://blog.comfy.org/p/trellis2-and-pixal3d-are-now-native)
- [Official graph template](https://github.com/Comfy-Org/workflow_templates/blob/main/templates/3d_pixal3d_trellis2_image_to_model.json)
- [INT8 model and VAE/encoder files](https://huggingface.co/Comfy-Org/TRELLIS.2)
- [Background remover](https://huggingface.co/Comfy-Org/BiRefNet)
- [ComfyUI installation](https://github.com/Comfy-Org/ComfyUI/blob/f87f531462dd4dab331ee3ae66eeae4e21b73cd1/docs/installation.md)

## Real character test: original low-poly librarian

With a working local TRELLIS.2 installation, run from the repo:

```powershell
git pull
.\.venv\Scripts\python.exe .\scripts\test_librarian.py
```

The included original synthetic reference is a non-private test fixture
(`examples/fixtures/librarian-reference.jpg`), not a user-uploaded image
or proprietary game asset. The script runs the normal approved local
orchestrator flow, sets an advisory 3500-triangle target before UV and
PBR baking, requests two LOD variants, and prints the output folder and
measured triangle count. Existing jobs and providers are not overwritten.
The script does not use cloud generation or assign visual QA scores;
the resulting model still requires visual inspection. It looks for Blender
on PATH and in the standard Windows installation folders, with an explicit
`--blender` override. To test a different image, pass its path as the
first argument. Keep private reference images and generated models out of Git.

### Diagnostic run without polygon reduction

```powershell
git pull
.\.venv\Scripts\python.exe .\scripts\test_librarian.py --no-decimation
```

This uses the same reference, but skips the DecimateMesh node and
downstream LODs. A raw untextured `raw_shape-1024.glb` (or
`raw_shape-512.glb` on fallback) is saved first, independently of
UV/texturing success. The textured `source.glb` and Blender-exported
`asset.glb` are saved if the subsequent stages succeed. High-poly
UV/texturing may require substantially more memory; the raw shape remains
available even on a downstream failure. The run records its seed and
settings next to the files. A new random seed is used because the
original run did not record its seed, so the two runs are not a controlled
same-seed comparison. An explicit `target_triangles=0` means skip
decimation; it is not a zero-triangle target.
