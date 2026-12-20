# Asset workflow rules and archived experiments

This is guidance for choosing a route, not a second runtime. The supported native Windows workflow, setup and executable stages are in the [unified baseline](../baseline/README.md#unified-entry-point).

## Decide what should be separate

- Start from the intended motion and use. Record the observed feature, evidence, attachment and uncertainty for any proposed split. Do not select by character name, filename or an arbitrary part count.
- Keep a part together when the difference is only material or when splitting a continuous surface would add a visible seam without helping use or quality. Prefer separate pieces when they must be removed, swapped or move independently. Trial uncertain splits without replacing the approved whole asset.
- A character with an identifiable head needs a separate head deliverable; an unverified fused control does not satisfy that requirement. If the surface is continuous, prefer the coherent shared-source split and verify it under motion. A static assembly pass does not prove a joint or seam works in motion.
- Use PartCrafter for simple rigid props requiring editable pieces; inspect actual separability, fit and silhouette. A matching count is not evidence that the desired pieces were found.

## Correct the defective stage, not the whole asset

- Retain the approved asset, original dense mesh, clean references and UV source. Compare variants with the same camera and light. Check silhouette and geometry separately from unlit Base Color and lit PBR.
- If geometry is good and only color is defective, keep the geometry, UVs and rig. A projection defect calls for a rebake. A defective source color can justify an optional UltraTex Base Color candidate, provided the reference is clean and the surface and UV correspondence can be verified. Check that the selected transfer does not alter skin, clips or other channels.
- The standalone UltraTex paint-transfer script and older MCP routes are archived experiments, not commands supported on main. The active baseline runs its pinned UltraTex graph for character generation and has its own optional dense-to-light normal-detail stage.
- For motion, verify a fresh engine import plus actual poses, and inspect deformations visually. Missing evidence is not a pass. These archived methods do not provide general joint correction or cloth simulation.

## Reproducible snapshots of the superseded code

- [Character repair and standalone UltraTex](https://github.com/MacWulf/3dmodelingstack/tree/archive/2026-12-20/character-workflow): exact former experimental branch, including the matched-UV paint transfer, controlled texture comparisons and its setup notes.
- [Asset decomposition and quality routing](https://github.com/MacWulf/3dmodelingstack/tree/archive/2026-12-20/asset-decomposition): exact former policy, CLI/MCP router, static split/assembly tests and finishing experiment.

Tags preserve the original source for future targeted reuse without creating parallel supported workflows. No test assets or generated outputs were added to main.
