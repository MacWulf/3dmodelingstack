# Keep the proven refinement route
The Librarian and Courier results are the baseline for quality decisions, not a reason to run every method on every asset. The machine-readable recipe is [quality-workflow.yaml](../stack3d/policies/quality-workflow.yaml). Both character jobs and static decomposition runs expose it in their state. The CLI and MCP tool apply identical routing to reported evidence. No model is asked to invent a review.

## Reusable steps
1. Keep a clean front reference, the original high-poly geometry and the projection source. Clean, unlit Base Color references work better for UltraTex than small shaded previews. Keep the approved baseline; compare any new candidate in the same camera and light.
2. Check topology and silhouette separately from materials. Reuse the [tested character repair loop](character-workflow.md). The Librarian benefited from the solid + voxel preset (0.0025 relative voxel size, two mild smooth passes) followed by localized cleanup instead of wide remodeling. The measured result was 14,984 triangles with no detected boundary/non-manifold/intersection issues at the selected settings. This is evidence for that asset, not a universal target.
3. If only colors fail, **freeze good geometry and UVs**. Compare clay, Base Color without lighting, and full PBR. Projection-only defects go to the existing rebake path. If the source itself is mottled, the reference is clean and the UVs match, use [UltraTex as a separate Base Color comparison](ultratex-character-texturing.md). Preserve the previous candidate; the transfer checks triangle-corner geometry/UVs and keeps the existing rig, animation, normals and metallic-roughness.
4. For an animated humanoid, finish with Godot import and actual bone-motion checks for Idle, Walk and Run. Inspect visible deformation; the Librarian's shoulders and skirt still deform in the diagnostic Run. Do not equate a technical test with production acceptance.
5. Experimental subdivision is optional; a positively identified character head must be separate in the decomposition delivery. Its acceptance only covers the tested static decomposition. The current character rig consumes one mesh; assembled characters need a component rig/attachment path and motion tests. For a multi-mesh static asset, work on the applicable component rather than assuming the entire assembled GLB fits the validated UltraTex transfer.

## Run or inspect the route

After `pip install -e .`, inspect the whole recipe and the next step:

```sh
asset-quality-route
asset-quality-route --usage animated_humanoid --geometry good --color source_defect --clean-reference --matched-uv
asset-quality-route --geometry good --color source_defect --assembled
```

For MCP call `asset_quality_route` with the equivalent fields. Only the matching single-mesh texture route returns UltraTex flags. Pass them to the existing local `scripts/run_ultratex.py` with its input/output paths and installed runtime. The router does not install models, start GPU inference or approve any returned candidate. See the [earlier measurements and limitations](character-experiments.md) and [texture A/B evidence](ultratex-character-texturing.md).
