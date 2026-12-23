# PartCrafter: optional modular props

Use this route only when a **simple, rigid object needs separate, editable pieces**: for example, a chair with a detachable seat, a container with a lid, or a casing with a removable panel. It generates parts jointly in one coordinate system from a single image. The operator supplies a part count (start with 2–5); the model chooses the split. A particular part name or boundary is not guaranteed. This route does not change the default PixelArtistry + TRELLIS.2 character workflow or rigging, and is not registered as an automatic MCP provider.

## Install and run
### Native Windows

Use the Windows PowerShell entry points on Windows x64 with Git, uv and a working NVIDIA driver. Run each in a dedicated install or output directory. The Linux commands below are retained for Linux; the Windows script does not invoke them.

~~~powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\src\stack3d\adapters\partcrafter\bootstrap-windows.ps1 -Root C:\partcrafter-props
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\src\stack3d\adapters\partcrafter\run-windows.ps1 -Install C:\partcrafter-props -Image C:\inputs\prop.png -Output C:\part-result -Parts 3
~~~

### Linux

On Linux x86-64 or Ubuntu 24.04 under WSL2, install Git, [uv](https://docs.astral.sh/uv/getting-started/installation/), and the GPU driver. Verify CUDA from within Linux/WSL. If the image or OpenGL imports fail on a minimal Ubuntu install, install the system libraries `libgl1 libegl1 libglib2.0-0t64 libgomp1 libusb-1.0-0`. Keep the runtime and outputs outside the repository. Allow at least 15 GB free for the isolated packages, checkpoints and outputs. The upstream minimum is 8 GB VRAM; results depend on part count and settings.

From the repo root, in Bash:

```bash
bash src/stack3d/adapters/partcrafter/bootstrap.sh "$HOME/partcrafter-props"
bash src/stack3d/adapters/partcrafter/run.sh "$HOME/partcrafter-props" \
  --image /path/to/prop.png --output /path/to/new-run --parts 3
```

Bootstrap downloads pinned upstream code and official weights, verifies the weight digests, and uses a separate Python 3.11.18/CUDA 12.8 environment. Inference uses local weights only. No Gemini part suggestion, API key, external image upload or paid service is used. Use a single centered three-quarter reference, plain background, and visible gaps or boundaries between important parts. On memory failure try `--tokens 768` or `512`, and record the setting. Use a new output directory for each run.

## Review and handoff

- Import `object.glb` in Blender: each generated part must remain individually selectable, in its generated placement. The `part_*.glb` files share that same coordinate system. Solid colors identify parts, not the input's textures. `manifest.json` contains generated counts and bounds, not a quality verdict. If there is no complete manifest, do not use partial output.
- Compare a front, side and rear view against the input; physically hide or move each required piece to reveal accidental fusion, duplicate surfaces, gaps, stray islands and symmetrized details. If the wrong pieces are grouped, try one neighboring count or use the existing workflow to generate/split the needed pieces explicitly. An exact part count alone is not a pass.
- After visual review, use an import/manual Blender workflow that keeps separate mesh objects. Do not join/remesh them into one object or strip detachable geometry. Optimize and texture separately as needed. This is a raw geometry alternative, not a game-ready, rigged, or textured result.

On the 12 GB RTX 4080 Laptop, the upstream inference pipeline was exercised before integration with 5- and 8-part tests. It returned the requested mesh counts in about 107 and 187 seconds respectively. The simpler subject retained usable large modules but fused unrelated pieces; the complex asymmetric subject was fragmented. These are exploratory runs, not proof of semantic part separation or a new-machine install.

## Sources and terms

- [PartCrafter upstream](https://github.com/wgsxm/PartCrafter/tree/3d773bf02fad51c7ab31a5615573fec93b287b30), MIT code; [paper and examples](https://wgsxm.github.io/projects/partcrafter/).
- [PartCrafter checkpoint](https://huggingface.co/wgsxm/PartCrafter/tree/69a0ffc1dad5e48e7e5ed91c0609f2b1276eb31f) and [BRIA RMBG-1.4](https://huggingface.co/briaai/RMBG-1.4/tree/da1d078376e6691105a5530a374a010627fc60b5). The latter is for non-commercial use under its published terms unless separately licensed. Review all upstream terms before commercial use. No assets, model files or test imagery are committed by this route.
