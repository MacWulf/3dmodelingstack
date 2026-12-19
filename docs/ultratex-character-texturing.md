# UltraTex character texture stage

Use this stage on a retopologized mesh with an existing UV atlas. It is an opt-in alternative for the Base Color stage. Render geometry and colors before choosing a texture treatment. Save every result under a fresh directory.

The workflow follows the [Blender Studio source-to-target baking guide](https://studio.blender.org/training/realistic-human-research/workflow/) for separating shape and surface detail, and reproduces the texture nodes in [PixelArtistry Animated Characters workflow 05](https://github.com/pixelartistry/PixelArtistry-Animated-Characters). It uses the published UltraTex low-VRAM GGUF graph with 12 albedo views, 6 metallic/roughness views, tiled decode, a 2048-pixel bake, surface fill, the sharp_anchor_v2 mode, seed 0 and keep_existing UVs. Four steps reproduce the published preview. The runner allows other documented settings for measured comparisons.

Generate the paint mesh and native rig with the existing character workflow. A run with a usable silhouette can reuse both the existing repair-geometry GLB and the rigged GLB. The transfer checks matching position/UV triangle corners before substituting the Base Color texture. It retains the original mesh buffers, skin, animation curves, Normal and Metallic–Roughness. UltraTex exports its material maps separately for inspection. No bespoke image processing is done on the selected Base Color.

## Setup on Windows

The test used the present TRELLIS.2 Python 3.11.9, PyTorch 2.14.1+cu130 and native ComfyUI 0.49.0. It provisioned a separate runtime with the documented UltraTex modular commit 4dea3ff, ComfyUI-GGUF 6ea2651 and triton-windows 3.9.0.post30. The current TRELLIS.2 installation supplies BiRefNet. The remaining public weights use about 11.1 GiB. See the [FLUX.2 Klein Base 9B licence](https://huggingface.co/black-forest-labs/FLUX.2-klein-base-9B) before production use. These experiments were local and non-commercial.

Provision alongside the existing installation. This leaves its custom nodes and Python packages intact. Model downloads are cached and resumable.

~~~powershell
$local = 'C:\Users\User\AppData\Local\3d-asset-orchestrator\local-models\trellis2'
$python = "$local\venv\Scripts\python.exe"
$lab = Join-Path (Get-Location) 'workspace\texture-lab'
& $python scripts/install_ultratex.py --original-comfy "$local\ComfyUI" --runtime $lab
~~~

Use the installed MSVC x64 Developer PowerShell for the Triton C extension. The isolated package target could not auto-discover its embedded compiler. Strawberry GCC failed on the Windows extended file path, and the bundled TinyCC produced a DLL that failed to load on this machine. The existing VS 2022 x64 compiler loaded it. The compiler settings apply to the current shell.

~~~powershell
$vs = 'C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools'
& "$vs\Common7\Tools\Launch-VsDevShell.ps1" -Arch amd64 -HostArch amd64 -SkipAutomaticLocation
$env:PYTHONPATH = "$lab\runtime-deps"
$env:TRITON_CACHE_DIR = "$lab\triton-msvc-cache"
$env:CC = (Get-Command cl.exe).Source
$env:LIB = "$lab\runtime-deps\triton\backends\nvidia\lib\x64;$env:LIB"
New-Item -ItemType Directory -Force "$lab\compiler-temp" | Out-Null
$env:TEMP = "$lab\compiler-temp"
$env:TMP = $env:TEMP
~~~

## Rerun

Point the stage at the existing low-poly mesh, matching rigged GLB and the front reference. Blender and Godot QA can also be run independently. The UltraTex server is bound to loopback with CPU offload and an explicit VRAM reserve.

~~~powershell
& $python scripts/run_ultratex.py --comfy "$lab\ComfyUI" --models-yaml "$lab\models.yaml" --mesh $mesh --reference $reference --rigged $rigged --godot $godot --output "$lab\fresh-run"
python scripts/run_texture_motion.py --godot $godot --asset "$lab\fresh-run\character.glb" --output "$lab\fresh-motion"
& $blender -b --factory-startup --disable-autoexec --python-exit-code 1 --python scripts/texture_compare_blender.py -- comparison-request.json
~~~

The Blender comparison request takes an absolute output directory and either an alignment GLB or the saved camera frame. Under stages, name each GLB with file and a list of modes from geometry, base and pbr. Use the same frame and render preset for each stage. The Godot recorder uses Movie Maker to capture actual Idle, Walk and Run playback, with the same camera and light for each character variant.

The run saves the executed API graph, the seed, requested and completed resolution, logs and measurements. The sampled VRAM number is total device usage, and the sampling includes about one second between polls. The sampled process working set is separate from system RAM. A failed high-resolution run does not silently switch to 512.

## Diagnosing the Librarian

The untextured raw mesh and the lower-poly UV mesh preserve the same overall silhouette. The textured TRELLIS.2 source and the saved high poly show the same streaky albedo under a fixed camera without lighting. High-to-low projection adds and redistributes contrasting speckles on the hair, blouse and hands. The full PBR material shows the same pattern, and the Godot playback reproduces it. Tightening only maximum ray distance from 4% to 1.8% of asset extent reduced sampled bake coverage from 98.38% to 98.26% and retained the stipple. Both the source Base Color and its projection need to be accounted for.

UltraTex on the existing mesh and UVs removed the distracting random speckle in the selected Librarian result. The glasses, eyes, mouth, strands and collar remain readable in the matched render. Some shading remains coarse around the eye and the existing rig still stretches the shoulders and pulls the skirt near the leg during running. The animation tracks and mesh data match the previous GLB, so those deforming regions are visible at the same poses. These trials do not introduce a new retopology or rig.

The prior TRELLIS.2 inputs are retained. The Librarian shape was generated at 1024 and the Courier source at 512 in the earlier experiments. The new UltraTex runs use their own 1024-view profile and do not rerun TRELLIS.2.

## Two-character check on PowerWolf

| Character and input | Actual profile | Elapsed | Peak device VRAM used | Peak system RAM used | Peak process working set |
| --- | --- | ---: | ---: | ---: | ---: |
| Librarian, original clean reference | 1024 views / 2048 bake | 117.2 s | 8,887 MiB | 40,845 MiB | 14,916 MiB |
| Courier, old shaded 320 px reference | 1024 views / 2048 bake | 123.4 s | 9,458 MiB | 40,281 MiB | 13,802 MiB |
| Courier, clean unlit front reference | 1024 views / 2048 bake | 139.6 s | 9,468 MiB | 41,047 MiB | 14,857 MiB |

No run fell back to 512. ComfyUI reported async CPU weight offloading and the logs showed actual partial unloads. The peak numbers include other system activity on the device. UltraTex measured 95.0% observed surface coverage for the Librarian and 84.9% for the Courier with the clean reference. Its existing surface fill handles unseen texels.

With the initial Courier reference, UltraTex improved the garment colors but introduced longitudinal streaks along the head and sleeves. That candidate was rejected. The second Courier run changed only the reference to a clean front Base Color render of the existing reference model. The same UltraTex settings retained the original purple and orange material separation and suppressed the new side streaks. The darker lines at the shoulder, elbows, neck and hip already appear in the clay geometry and the old bake. The Courier is faceless by design. Detailed eyes, mouth and hair were evaluated on the Librarian. Shape and rig checks were performed on both.

The two selected GLBs preserve the original 14,984 and 15,000 triangles, their UV correspondence, mesh buffers and animations. The thresholded silhouette masks were pixel-identical before and after the texture transfer in all four camera views for both rigged assets. Both played Idle, Walk and Run in native Godot. This route remains opt-in so an unreviewed output or a shaded reference cannot silently replace a reviewed asset.
