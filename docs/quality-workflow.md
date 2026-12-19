# Keep the proven refinement route
The Librarian and Courier results are the baseline for quality decisions, not a reason to run every method on every asset. The machine-readable recipe is [quality-workflow.yaml](../stack3d/policies/quality-workflow.yaml). Both character jobs and static decomposition runs expose it in their state. The CLI and MCP tool apply identical routing to reported evidence. No model is asked to invent a review.

## Reusable steps
1. Keep a clean front reference, the original high-poly geometry and the projection source. Clean, unlit Base Color references work better for UltraTex than small shaded previews. Keep the approved baseline; compare any new candidate in the same camera and light.
2. Check topology and silhouette separately from materials. Reuse the [tested character repair loop](character-workflow.md). The Librarian benefited from the solid + voxel preset (0.0025 relative voxel size, two mild smooth passes) followed by localized cleanup instead of wide remodeling. The measured result was 14,984 triangles with no detected boundary/non-manifold/intersection issues at the selected settings. This is evidence for that asset, not a universal target.
3. If only colors fail, **freeze good geometry and UVs**. Compare clay, Base Color without lighting, and full PBR. Projection-only defects go to the existing rebake path. If the source itself is mottled, the reference is clean and the UVs match, use [UltraTex as a separate Base Color comparison](ultratex-character-texturing.md). Preserve the previous candidate; the transfer checks triangle-corner geometry/UVs and keeps the existing rig, animation, normals and metallic-roughness.
4. For an animated humanoid, finish with Godot import and actual bone-motion checks for Idle, Walk and Run. Inspect visible deformation; the Librarian's shoulders and skirt still deform in the diagnostic Run. Do not equate a technical test with production acceptance.
5. Experimental subdivision is optional; a positively identified character head must be separate in the decomposition delivery. Its acceptance only covers the tested static decomposition. The current character rig consumes one mesh; assembled characters need a component rig/attachment path and motion tests. For a multi-mesh static asset, work on the applicable component rather than assuming the entire assembled GLB fits the validated UltraTex transfer.

## Execute the proven finishing workflow

Use `asset-character-finish` (or `python -m stack3d.character_finish`) from an editable checkout. The command joins the existing repair and texture engines; it does not implement a replacement texturer. It accepts either a prepared matching UV/rig pair or the ID of an existing character job. Pass `--prepare-steps 4` to run bounded existing mesh repair, baking, and rig selection before finishing. For an original source, use `--description` and optionally `--source`, `--aligned-raw`, `--origin` and `--license`. With no source the normal configured zero-cost local generator is used; its native raw geometry is retained.

```powershell
# From an already repaired, rigged single-mesh character.
python -m stack3d.character_finish --mesh $mesh --rigged $rigged --reference $cleanFront --comfy "$lab\ComfyUI" --models-yaml "$lab\models.yaml" --texture-python $texturePython --blender $blender --godot $godot --output workspace/finish-new --motion-capture

# Or use an existing character job and the same locally installed UltraTex.
python -m stack3d.character_finish --workspace workspace --job $job --prepare-steps 4 --reference $cleanFront --comfy "$lab\ComfyUI" --models-yaml "$lab\models.yaml" --texture-python $texturePython --blender $blender --godot $godot --output workspace/finish-job

# Replay a previously painted GLB from the same surface, without rerunning the GPU model.
python -m stack3d.character_finish --mesh $mesh --rigged $rigged --reference $cleanFront --painted-replay $savedPaint --blender $blender --godot $godot --output workspace/finish-replay
```

Set up the existing isolated UltraTex runtime and compiler environment as in [the proven UltraTex run](ultratex-character-texturing.md). The finish command first checks exact geometry/UV correspondence. It runs the published 1024-view, 2048-bake recipe with offload, or explicitly replays a saved paint asset. It then verifies that only Base Color changed, renders matched clay, unlit Base Color and PBR images, and tests actual Godot bone animation. `--compare-raw`, `--compare-projection`, and `--compare-low` can add measured diagnostic stages to the same camera setup. `--static` is available for a prepared static single-mesh target: it verifies import instead of claiming animation.

The result remains a **review candidate**, never an automatically accepted asset. Compare the images and motion, then apply the mandatory isolated-head rule after texture review when a character has an identified head. The existing humanoid rig and texture transfer still expect one mesh at this earlier stage. A modular delivery needs its own engine check. A failed stage leaves the original files unchanged and writes the reason and stage logs to the fresh output directory.

## Run or inspect the route

After `pip install -e .`, inspect the whole recipe and the next step:

```sh
asset-quality-route
asset-quality-route --usage animated_humanoid --geometry good --color source_defect --clean-reference --matched-uv
asset-quality-route --geometry good --color source_defect --assembled
```

For MCP call `asset_quality_route` with the equivalent fields. Only the matching single-mesh texture route returns UltraTex flags. Pass them to the existing local `scripts/run_ultratex.py` with its input/output paths and installed runtime. The router does not install models, start GPU inference or approve any returned candidate. See the [earlier measurements and limitations](character-experiments.md) and [texture A/B evidence](ultratex-character-texturing.md).

## Integrated replay results (PowerWolf)

- A fresh Librarian run through `asset-character-finish` repeated the established 1024-view / 2048-bake recipe with no 512 fallback. Measured UltraTex time was 121.31 s, peak total device VRAM 9,481 MiB, and peak system RAM 40,302 MiB. The output GLB was byte-for-byte identical to the earlier selected texture result. Matching Blender renders and actual Godot motion for Idle, Walk and Run passed; the result remains subject to visual review and the final separate-head requirement.
- Replaying the saved Librarian and Courier Base Color assets through the same command reconstructed both prior GLBs byte-for-byte. The Courier additionally recorded the native Godot motion capture. Replay is a regression test, not a second live model run.
