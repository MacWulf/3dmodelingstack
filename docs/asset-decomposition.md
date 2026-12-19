# Generic asset decomposition
A local, opt-in stage for characters, props, buildings and environments. It does not change the default generation jobs.

**Single decision policy:** `stack3d/policies/asset-decomposition.yaml`. The policy is versioned and installed with the Python package. An agent or local vision model supplies observations; code validates them and maps them to `keep`, `separate`, or `trial`. Asset names never drive decisions. Uncertain or conflicting splits never run unless explicitly opted in. A material-only difference stays part of the same mesh unless another rule independently justifies splitting.

**Mandatory head (policy v2).** For an asset with an identifiable character head, set `head_present: true` and add a distinct observation with `role: "head"` and a neck/collar attachment. The local vision path looks for this role; CI does not infer a role from a filename or part ID. Any declared head is always separate, including when its neck is continuous with the body. A headless asset is unaffected. If a mandatory split fails or is rejected, the whole GLB remains available as a comparison control only; the workflow returns `required_part_unmet` and does not select a fused head as final output. The current single-mesh humanoid rig can still be used during preparation; it is not proof of motion for the final split asset.


This stage does not replace the [quality workflow](quality-workflow.md): its review is static, and the existing humanoid rig does not consume multi-mesh assemblies directly.

## Local flow

1. Start with a whole-asset comparison GLB (the control). Inspect the description and references, including the target usage. Record observations, including the reason and attachment for possible cuts. Use `examples/decomposition-brief.example.json` as a format example.
2. Run `asset-decompose plan examples/decomposition-brief.example.json`. Optionally use `asset-decompose --workspace workspace observe "A portable enclosure" "Animation with removable lid" front.png side.png --model <local-vision-model>` (paths under `workspace/imports`). The output's `brief` can be used as the input to assembly. The optional vision backend uses the existing OpenAI-compatible **loopback** endpoint, defaults to port 11434, and does not upload data to a remote provider.
3. Prepare the remainder of the base without the removed geometry and component GLBs, or prepare isolated component reference crops for an existing configured zero-credit local image-to-3D adapter. Supply placement transforms as **Blender XYZ**, applied in scene coordinates before GLB's Y-up export. With `"transform": {}` the caller explicitly says the part is already aligned. No generic auto-cropping, auto-fitting or new modeling backend is installed by this stage.

   Example request saved locally as `request.json` (the `brief` is the complete JSON object, not a path):

   ```json
   {
     "brief": {
       "description": "Portable enclosure",
       "usage": "Real-time asset with a removable lid",
       "observations": [{
         "id": "lid", "label": "Removable lid", "signals": ["removable"],
         "evidence": "Removal is explicit in the asset brief", "confidence": "observed",
         "attachment": "Align lid rim to the enclosure rim"
       }]
     },
     "baseline": "enclosure-whole.glb",
     "assets": {
       "base": {"glb": "enclosure-open.glb"},
       "lid": {"glb": "lid.glb", "transform": {"translation": [0, 0, 0.4]}}
     }
   }
   ```

   To generate a part instead of importing it, replace its `glb` field with `references: ["lid-front.png", "lid-side.png"]` and `description: "Removable lid only"`; keep its transform. The request can set `kind`, an explicitly configured `provider`, available `vram_gb`, or a list of selected `trials`. Do not repeat GLBs with nested external resources; use self-contained files. Only static GLBs are supported in this stage. Rig the accepted output later, and verify any intended motion in the target engine.
4. Run `asset-decompose --workspace workspace run request.json`. Blender preserves each component's nodes, reimports the exported GLB to verify membership and renders the whole and split versions from four matching views. Results under `workspace/decomposition-runs/<run_id>/`: `result.json`, `candidate.glb`, four paired renders, technical metrics, and logs. Until reviewed, `selected` is the control for optional-only plans and empty for mandatory splits. If generation/assembly fails, the control remains selected only if no mandatory separation is unmet. With no selected split, no Blender generation is needed.
5. Inspect at least two paired views. Check attachment gaps/penetration, style, materials, silhouette, geometry detail and target usage. No automatic visual pass is inferred from filenames, successful import or triangle counts. Supply explicit findings and the three booleans to `asset-decompose --workspace workspace review <run_id> evidence.json`; every gate must pass to select the candidate:

   ```json
   {
     "improves_quality": true,
     "joins_ok": true,
     "usage_preserved": true,
     "views": ["front", "threequarter"],
     "findings": "Replace this sentence with what the two render pairs and any usage test actually showed."
   }
   ```

## MCP
The existing `asset-orchestrator` server exposes the same stages: `plan_asset_breakdown`, `observe_asset_parts`, `assemble_asset_parts`, `get_decomposition_preview`, `review_asset_breakdown`. An agent skill can guide when to call these tools without duplicating policy. No skill is required to run the workflow locally.

## Verification
`python -m unittest discover -s tests` for policy and existing regressions. Use `python tests/native_decomposition_smoke.py` with Blender on PATH for a real CLI and stdio MCP run covering a portrait, a robot, and a case. The procedural smoke assets test transport, assembly, renders and rejection/selection, not the quality of a live generative model.
