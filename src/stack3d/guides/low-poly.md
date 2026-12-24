# MeshAxiom: optional direct low-poly generation

Use this route only when actual low-poly geometry is explicitly requested, instead of reducing a dense generation to a tiny budget. MeshAxiom generates vertices and triangle connectivity from an image and a face-budget condition; it does not retopologize an existing GLB. Keep an existing dense master unchanged. For regular detailed characters use the default TRELLIS.2/CuMesh route.

## Provisioning is manual

Never fetch MeshAxiom as part of Stack3D install, bootstrap, routing or queue execution. Discover an existing local installation first and reuse it. Check the operator-selected location (suggested standalone directory: $HOME/stack3d-meshaxiom with MeshAxiom and weights subdirectories). If files are absent, explain the approximately 7.93 GB of INT8 weights, CUDA prerequisites and upstream license terms; get explicit approval before downloading. No paid service or upload is needed. The separate ComfyUI extension is not a dependency of Stack3D. Neither its code, weights nor generated character assets are distributed here.

Tested: native Windows, RTX 4080 Laptop 12 GB, ComfyUI commit `3c1b7a17fdf239d35ce98cc777756f572d089795`, Python 3.12 with the provisioned Stack3D character runtime, quantized converted weights. Other devices are not certified.

- [Original AlayaLab MeshAxiom](https://github.com/AlayaLab/MeshAxiom/tree/b4306f101dbca5313c53916e2539a2229cd159d8), upstream Apache-2.0 code; read DINOv3 and model licenses separately.
- [Tested ComfyUI extension](https://github.com/Kolyan1414/ComfyUI-MeshAxiom-Base/tree/0a49e22ba86e12ad712d05da395c1e4baf427df5) (bundled pinned upstream snapshot).
- [Converted weights at pinned revision](https://huggingface.co/Nikolaowo/MeshAxiom-Base-Comfy/tree/7cd471eda9cd4e84f27878cf19ab08c6d988eb23). Review the separate weight terms before use. The pinned vendor notice states that the Exact contribution is outside the Apache grant (license pending), and Base parameters have no separate published license; the embedded DINOv3 tensors have Meta terms. Do not assume commercial or redistribution rights from the Stack3D MIT license.

After approval only, clone the extension into an operator-selected directory and check out the pinned commit. Use the existing character Python and ComfyUI; do not install a second copy automatically. Download the three files below into a dedicated model directory using the pinned revision of that weight repository. Preserve their subdirectories and verify SHA-256 against the listed values. Do not download the BF16 variant in addition to the tested INT8 weights.

| Relative file | Bytes | SHA-256 |
| --- | ---: | --- |
| diffusion_models/meshaxiom_vertex_int8_convrot.safetensors | 5108045598 | 36ec211860174aaff3169297d0e3a440ad71ffffbd54668a4965f456934ed7dd |
| diffusion_models/meshaxiom_topology_int8_convrot.safetensors | 2370810136 | 18d19641d770891cffdb79647ee6edbd26a298fda9fe3bb387927f56f6128611 |
| vae/meshaxiom_vae.safetensors | 446081768 | 106bd02fda5f62c216788c72c73e4ef56954c10666adf103410cc125c754dbda |

## Generate explicitly

1. Inspect the authorized reference. Use an entire subject, a neutral pose, and a black background, fit aspect preserving into a 512 by 512 RGB image. When a head, hands or accessories require separate assets, inspect and plan them explicitly; do not claim an automatic split or rig. Do not crop off extremities.
2. Select a face budget with the user. For ~2,000 triangles, the tested starting budget was 1600; actual triangle count is predicted, not a hard cap. Use the original 20 steps per stage, seed 42, original CFG and threshold. Do not silently lower the requested budget or switch backend.
3. With the verified extension installed and local weights, run its bundled two-stage ComfyUI workflow or the following equivalent tested headless worker interface. Substitute actual absolute local paths. Create a fresh output directory and request JSON using the schema below. The ComfyUI Python must have Torch CUDA, transformers and safetensors available. Use offline mode for inference and do not enable automatic fetching.

```json
{
  "image": "<absolute prepared RGB PNG>",
  "config": {"geometry": {"image_model": "<extension>/vendor/dinov3"}, "runtime": {"device": "cuda:0"}},
  "device": "cuda:0",
  "output_dir": "<new output directory>",
  "face_budget": 1600,
  "seed": 42,
  "steps": 20,
  "dinov3": "<extension>/vendor/dinov3",
  "models": {
    "vertex": "<weights>/diffusion_models/meshaxiom_vertex_int8_convrot.safetensors",
    "topology": "<weights>/diffusion_models/meshaxiom_topology_int8_convrot.safetensors",
    "vae": "<weights>/vae/meshaxiom_vae.safetensors"
  }
}
```

With the operator's actual paths assigned to `$python`, `$comfy`, `$extension` and `$request`, run sequentially in separate processes:

```powershell
$env:COMFY_ROOT = $comfy
$env:PYTHONPATH = "$comfy;$extension\vendor\src"
$env:HF_HUB_OFFLINE = "1"
$env:TRANSFORMERS_OFFLINE = "1"
$env:NX_EXACT_GRAPH_GC_BYTES = "8589934592"
$env:P7_GC_MARGIN_GIB = "1"
$env:PYTORCH_CUDA_ALLOC_CONF = "expandable_segments:True"
foreach ($stage in @("vertex", "topology")) {
    & $python "$extension\worker_geometry.py" --stage $stage --request $request --src "$extension\vendor\src"
    if ($LASTEXITCODE -ne 0) { throw "MeshAxiom $stage failed" }
}
```

Run only one GPU inference at a time. The memory settings above were tested on the 12 GB laptop, not guaranteed optimal elsewhere. Check worker logs on failure; no automatic download, fallback or acceptance.

## Quality and handoff

Inspect `geometry_report.json` and the actual untextured `mesh.glb` in the output directory. Measure triangle count, connected components, boundary and non-manifold edges, degeneracy and intersections. Render front, side, back and wireframe (match geometry orientation and scale). Visually inspect proportions, face, fingers, garment boundaries and missing parts. A closed mesh is not a guarantee of visual quality. Reject clear defects and run a separately recorded candidate with an approved changed seed or budget. If a hard count is required, verify that count explicitly.

The comparison on the Windows laptop requested budget 1600 and produced 1794 triangles, 899 vertices, one connected component and zero open/non-manifold edges; seven possible nonadjacent BVH overlaps and imperfect hands/hair remained. It was preferred over the evaluated Instant Meshes, MeshAnything V2, DeepMesh and Meta MeshFlow outputs for that example; this is not a universal model ranking.

Copy only an accepted GLB to the Stack3D imports directory. Use `preview_glb` or `recommend_tools(goal="rigged", source_file=...)` / `recommend_tools(goal="animated", source_file=...)` to continue with the normal reviewable downstream workflow. This route provides geometry only: explicitly arrange UV/texturing (and optional retained dense detail) before rigging when requested, then check skinning, deformation and export. Do not claim a textured, rigged or animated asset just because generation succeeded. Do not promote rejected candidates or alter the default generation/remesh backend.
