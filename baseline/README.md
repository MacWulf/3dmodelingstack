# Character generation baseline v1

The frozen baseline is **PixelArtistry Split Character 07b + 08 → Blender assembly → UniRig's own skeleton and skin weights → Blender retarget**. This is separate from the previous experimental orchestrator paths; it does not change their defaults. UniRig does **not** make a walk: the checked-in sample contains motion-only data from Quaternius' CC0 Walk Loop, exported in-place through ActionForge, and the final clip is applied by our Blender adapter.

**Evidence status:** The original path completed on PowerWolf with RTX 4080 Laptop 12 GiB VRAM, 64 GB RAM. This checkout also tests its command interfaces using the already installed runtimes. **A fully empty Windows + WSL install with fresh downloads has not been run.** Do not advertise one-click clean-room or universal animation until those gates pass. From a new character image, an agent must supply cropping instructions, inspect the fit, and review the skeleton/animation mapping. The included reference penguin already has reviewed fixture settings so an agent can repeat it without redrawing the prompts or touching the browser.

## 1. Prepare an empty Windows machine

- Windows x64, recent NVIDIA driver with CUDA 12.8 support and WSL GPU support; 12 GiB RTX 40-series + 64 GB host RAM was tested, not a minimum spec. Use system-managed pagefile and plan for **100 GB or more** free for Windows models, WSL, and temporary generated files.
- Install Git, curl/tar, Python **3.12.10 x64**, Blender **5.2.3**, and VS 2022 Build Tools **Desktop development with C++** (MSVC and Windows SDK). Run `nvidia-smi` and check Python/Blender versions. The env uses PyTorch 2.8.0+cu128 and TorchVision 0.23.0+cu128 and checks native CUDA.
- From the repo root in PowerShell, using short paths without spaces for runtime/output:

```powershell
$install = 'C:\char-stack'
$run = 'C:\char-run-penguin'
$blender = 'C:\Program Files\Blender Foundation\Blender 5.2\blender.exe'
.\baseline\bootstrap-windows.ps1 -Root $install -Python 'C:\PATH\TO\Python312\python.exe'
.\baseline\run-windows.ps1 -Install $install -RunDirectory $run -Blender $blender -Stage preflight
```

Sources, node versions, and 15 model digests are recorded in [sources.json](sources.json), [models.json](models.json) and [windows-lock.txt](runtime/windows-lock.txt). Runtime dependencies are fetched with pinned revisions and official wheels/model publishers; no paid services or API keys. For ModelScope use the listed asset paths if the direct endpoint is unavailable, rename to the manifest names, and run `python baseline/runtime/models.py C:/char-stack/ComfyUI/models` before proceeding. Never suppress a checksum mismatch. Bootstrap assumes upstream Git/registries remain reachable. If Git fetch fails on an upstream, recover that same commit, not a moving branch. For WTiVo on RTX 20/30/40 the script extracts the pinned multi-GPU archive. The default RTX 50 package is upstream's alternative, not tested here.

## 2. Prepare UniRig separately in WSL

Install Ubuntu 24.04 WSL2 and verify `nvidia-smi` in it. Install `uv` from [Astral](https://docs.astral.sh/uv/getting-started/installation/), then run:

```bash
sudo apt-get update
sudo apt-get install -y git curl libgl1 libegl1 libglib2.0-0t64 libusb-1.0-0 libgomp1
cd /mnt/c/PATH/TO/3dmodelingstack
bash baseline/bootstrap-unirig.sh "$HOME/unirig-baseline"
```

This uses a separate Python 3.11.18 env, CUDA Torch **2.7.1**, bpy **4.2.23**, pinned dependencies and two UniRig checkpoints verified against their recorded SHA-256 digests. It never uses the Windows Comfy env. Checkpoint loading uses weights-only and allows only the `Box` class needed by the original checkpoint, not arbitrary checkpoint code. The OPT configuration cache is architecture-only, not an extra model invocation.

## 3. Repeat the verified reference fixture

After both installs, the convenience entry point is:

```powershell
.\baseline\run-fixture.ps1 -Install $install -RunDirectory $run -Blender $blender -WslUniRigRoot '/home/YOU/unirig-baseline'
```

Use a new run directory. For isolated tests and retries, run the stages below.

```powershell
$runner = '.\baseline\run-windows.ps1'
& $runner -Install $install -RunDirectory $run -Blender $blender -Stage split
& $runner -Install $install -RunDirectory $run -Blender $blender -Stage parts -Profile penguin-12gb
& $runner -Install $install -RunDirectory $run -Blender $blender -Stage assemble
```

The `split` stage uses the original reference PNG, pinned 07b and the two edited prompts in [penguin-split.json](examples/penguin-split.json). The `parts` stage runs the full 08 graph (including shape, Quad Reconstruct, WTiVo, LODTailor, Bake Forger, Fast Merge and UltraTex). Retain per-step summaries and inspect the head/body and all embedded maps. The 12 GiB penguin profile lowers the body 1536→1024 and body WTiVo proxy points 12M→6M after a reproducible stall at 1536; seeds and texturing unchanged. Cyclops used 1536+6M for body, default for other parts. See [evidence](evidence) for verified triangle counts and deformation tests. Keep the model head as a separate mesh. The fixture fit tucks the neck under the existing collar; do not remove the head already intentionally absent from the body mesh. Recheck front, three-quarter, side and back before animation; the saved transforms are not universal.

```bash
# From the repo root inside WSL. This starts with the unrigged assembled GLB.
bash baseline/runtime/unirig.sh "$HOME/unirig-baseline" /mnt/c/char-run-penguin/assembly/penguin-fitted-v2.glb /mnt/c/char-run-penguin/rig
```

Outputs: `01-predicted-skeleton.fbx`, `02-predicted-skin.fbx`, `03-unirig-native.glb`. Upstream merge restores the original material/mesh data rather than treating the weight-prediction FBX as a deliverable. Set `UNIRIG_PAUSE_FOR_SKELETON_REVIEW=1` to stop after the skeleton, inspect it in Blender, and optionally pass an edited FBX as the fourth argument when restarting. Baseline uses raw predicted rig, not the later proposed wing edits. Use a fresh output directory for each unrelated shape to avoid an old skeleton.

```powershell
& $blender --background --threads 4 --python-exit-code 2 --python .\baseline\runtime\retarget.py -- "$run\rig\03-unirig-native.glb" .\baseline\examples\quaternius-walk-in-place.json .\baseline\examples\penguin-walk-map.json "$run\Penguin-animated.glb"
& "$install\venv\Scripts\python.exe" .\baseline\runtime\verify-glb.py "$run\Penguin-animated.glb" --animated
```

The verified conditions are embedded textures, skinned glTF primitives and one animation; that is **not** a visual quality approval. Review an actual movement loop from front and side. The sample retains the known sleeve deformation and is our baseline, not a production-ready result. Original run yielded **13,490 triangles**, a 27-bone predicted rig and one demonstrated walk; random seeds do not promise byte-identical GPU outputs on different machines. A divergent skeleton must get an updated mapping, never silently reuse the penguin bone indices.

### Second geometry fixture: cyclops

The upstream repo ships `examples/source_cyclops.png`; it is not redistributed here. For the cyclops, run the split script with **no** `--image` or `--spec` and `--label cyclops` in the same MSVC-configured environment, setting the Windows launcher environment variables as needed. For example, from a VS 2022 Developer PowerShell:

```powershell
$env:CHARACTER_RUN_DIR = 'C:\char-run-cyclops'
$env:CHARACTER_COMFY_DIR = "$install\ComfyUI"
$env:CHARACTER_SPLIT_DIR = "$install\PixelArtistry-Split-Character"
$env:CC = (Get-Command cl.exe).Source
$env:LIB = "$install\venv\Lib\site-packages\triton\backends\nvidia\lib\x64;$env:LIB"
& "$install\venv\Scripts\python.exe" .\baseline\runtime\split.py --label cyclops
& $runner -Install $install -RunDirectory $env:CHARACTER_RUN_DIR -Blender $blender -Stage parts -Label cyclops -Parts head,body,loincloth,arm,leg -Profile cyclops-12gb
& $runner -Install $install -RunDirectory $env:CHARACTER_RUN_DIR -Blender $blender -Stage assemble -Label cyclops -FitSpec .\baseline\examples\cyclops-placement.json
```

The trial assembled seven pieces including mirrored limbs at 20,424 triangles, with noted cloth defects. Its geometry workflow is recorded; there is no validated cyclops walk or bone map in this baseline.

## 4. New characters (agent checklist)

1. Use a straight front view, neutral stance, plain background; add side/back references where possible and label what you inferred. Create a JSON spec from the sample with a full body prompt and independently cropped head. Enable extra parts only when worthwhile and when the cut can hide under clothing/overlap. The supplied 07b implementation supports body, head, arm, leg and loincloth slots. A different asset breakdown can be implemented with upstream 07's single-part workflow; don't reinterpret a fixed slot without documenting the change.
2. Run `split` with `-Image` and `-SplitSpec`, a new `-Label` and fresh run directory. Review silhouette and in-plane framing. Run `parts` selecting produced slots. Prefer `author` on capable hardware; record deviations in your run report.
3. Fit parts in Blender relative to the original front view; the side/depth match matters too. Use `runtime/fit.py` with a **new** transform/plane/cut spec or do the fitting in Blender and save its placement, .blend file and four renders. Hide seams under the collar, sleeve or garment rather than welding unrelated visible surfaces. The current assembler supports uniform transforms, mirroring and plane-cap cuts; the penguin neck fit is explicitly opt-in. Save the same unrigged asset for future comparisons.
4. Predict your own skeleton and inspect skin zones (especially when changing proportions). If joints are misplaced, edit before skinning. Map the anatomical chain, retain a copy of the exact animation, reimport the export and check limb movement, neck gaps, and texture coverage. If a candidate fails, keep it as evidence, not as the winning output.

## Provenance and redistribution

- [Philipp Sieben / PixelArtistry Split Character (pinned)](https://github.com/pixelartistry/PixelArtistry-Split-Character/tree/422748f89fbe3c77a024c9599e750fdda43508d3): crop/split graphs 07/07b, 08 and reference-front assembly. The upstream cyclops image remains upstream.
- [PixelArtistry Animated Characters (pinned)](https://github.com/pixelartistry/PixelArtistry-Animated-Characters/tree/72fe8c2d2c1c02db5dfdc41598bdeaf13cebecc6): upstream graph 05 on which 08 depends; [MostAadTech Watertight installer](https://github.com/Mstafa-awad/Watertight-Meshes/tree/be44271acfc93ff7a11df00915d0f5857c7bd0e2) and UltraTex/W­TiVo/LOD nodes, [VisualBruno/CuMesh](https://github.com/visualbruno/ComfyUI-Trellis2/tree/14597418bbe33a440ead4667e2966408f0524a21), and [city96/ComfyUI-GGUF](https://github.com/city96/ComfyUI-GGUF).
- [VAST AI Research UniRig (pinned)](https://github.com/VAST-AI-Research/UniRig/tree/6793c6640ff01c8fb389f3993434124bb43d2933) and [official checkpoint repo](https://huggingface.co/VAST-AI/UniRig): independent skeleton, skin and merge. Repo code and checkpoint terms are distinct.
- [Quaternius Universal Animation Library](https://quaternius.com/packs/universalanimationlibrary.html), CC0 Walk Loop, fitted in [ActionForge](https://actionforge.app/) for the comparison baseline. Motion JSON includes only sampled rotations and displacement, not the ActionForge rig, source mesh, source code, or service. ActionForge is not needed to rerun the included clip. Our Blender retargeting is not a UniRig feature.
- No upstream code archives, installers, private experiment logs, machine paths, credentials, or model weights are vendored here. Each dependency keeps its own license. PixelArtistry MIT covers its authored materials, not all node/model dependencies. The exact [FLUX.2 Klein Base 9B model](https://huggingface.co/black-forest-labs/FLUX.2-klein-base-9B) has a **non-commercial** model license; this baseline is not cleared for commercial work.
