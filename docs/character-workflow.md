# Local character workflow

The character workflow extends the existing Blender runner, provider selection and MCP server. It handles a single upright humanoid mesh in an A or T rest pose. The character should face Blender’s negative Y axis, with height along Z. An imported high-poly GLB is copied and hashed along with its optional aligned raw geometry. Processing writes to new candidate directories.

Use the [quality workflow recipe](quality-workflow.md) to carry forward the proven Librarian geometry, Base Color and motion checks. The recipe is available in CLI and MCP.

## Run on Windows

Set Blender and Godot paths or put their executables on PATH. The verification environment used Blender 5.2.3 and Godot 4.7.2. Run the commands from the repository’s Python environment.

~~~powershell
$env:ASSET_BLENDER = 'C:\Program Files\Blender Foundation\Blender 5.2\blender.exe'
$env:ASSET_GODOT = 'C:\Tools\Godot\godot.exe'
python -m stack3d.character_cli --workspace workspace start 'Stylized humanoid in an A pose' --source C:\Assets\source.glb --geometry C:\Assets\aligned-raw.glb --reference C:\Assets\front.png --origin 'Local TRELLIS.2' --license 'Private original project asset' --run
python -m stack3d.character_cli --workspace workspace status JOB_UUID
python -m stack3d.character_cli --workspace workspace run JOB_UUID --steps 1
~~~

Omit both GLB arguments to invoke an eligible local image-to-3D provider. Keep the existing TRELLIS.2 registration in the same workspace. TRELLIS.2 uses the first reference image. Additional views are available to visual QA. For text-only jobs the local reference adapter must first produce and approve front, side and rear images.

Native stages run independently and write to new directories. Stage options JSON can specify a reference silhouette, texture projection parameters or humanoid landmarks.

~~~powershell
python -m stack3d.character_cli stage reference C:\Assets\high.glb workspace\shape-reference
python -m stack3d.character_cli stage analyze C:\Assets\candidate.glb workspace\diagnosed
python -m stack3d.character_cli stage repair C:\Assets\high.glb workspace\repair --geometry C:\Assets\aligned-raw.glb --options workspace\repair-options.json
python -m stack3d.character_cli stage rig workspace\repair\asset.glb workspace\rig
~~~

For a texture-only iteration, set the repair method to **rebake** and pass the existing candidate as **--geometry**. The operation retains topology and UVs, then projects material maps from the source. **cleanup** applies localized geometry operations and rebakes. Other strategies are **solid_remesh**, **voxel_remesh**, **solid_voxel** and **decimate**. The **quadriflow** option runs after reconstruction and is rejected if the operator leaves the input unchanged.

The optional **--landmarks** JSON sets symmetric humanoid positions in normalized XYZ coordinates relative to mesh bounds. X is centered and lies between −0.5 and 0.5. Y and Z range from 0 to 1. Supported names are pelvis, abdomen, chest, neck, head, crown, shoulder, elbow, wrist, hand, hip, knee, ankle and toe.

## Decisions and quality gates

| Phase | Evidence and subsequent action |
| --- | --- |
| Brief and references | Persist the text, pose and source views. A local vision model can reject the set and provide feedback for a second attempt. |
| Source geometry | Keep the raw GLB, textured projection source, hashes and provider metadata. TRELLIS.2 defaults to a 100,000-triangle textured projection source. It saves the full raw mesh before UV work. Set source_triangles to zero to request full-resolution textured output. |
| Geometry | Analyze boundaries, winding, non-manifold edges, degenerate and long thin faces, component sizes and potential self-intersections. Save a geometry mask, four-view silhouette overlap and regional projected losses against the original. |
| Repair | Choose among reconstruction, adaptive simplification and local repairs. Local passes target small detached faces, fill short boundaries and smooth vertices around intersecting or thin faces. A better measured candidate can become the parent of another localized pass. The final local attempt tries bounded displacements only when they reduce the measured intersection count. |
| Materials | Bake Base Color, tangent-space Normal, Roughness and Metallic. Record UV triangle-center hit coverage. Limited padding can fill nearby misses. Despeckling requires four matching neighboring colors. A wider projection can be tried without changing geometry. |
| Rig and tests | Fit a mirrored 19-bone humanoid template and compare Blender heat, distance, hybrid and locally smoothed skinning as applicable. Normalize to at most four weights. Export Idle, Walk and Run. Record movement, edge strain and strained vertex IDs. Verify weighted GLB primitives and actual bone movement in Godot. |
| Review | Compare technical checks and visual inspection independently. Keep the best candidate and its alternatives. Acceptance requires every configured technical gate and all visual criteria meeting the threshold. |

The geometry mask uses cyan for boundary faces, orange for non-manifold or thin faces, purple for inconsistent winding, yellow for degeneracy, green for very small components and red for potential intersections. Mask positions are projections of triangle centers. Metrics use a welded analysis copy so UV seam duplication does not become an artificial mesh boundary. Intersection scanning is capped at 60,000 triangles, and an unscanned mesh cannot pass that gate. Near contacts or deliberately overlapping accessories can require visual interpretation.

The state JSON records per-stage timing, selected parameters, prior candidates, errors and acceptance. The workspace holds all generated GLBs, blend files, previews and private adapter configuration. A writer lock prevents simultaneous mutation of character jobs within a workspace. The OS releases the lock on exit. On resume, an interrupted candidate stays visible and the next candidate starts separately. Each native stage can also be rerun independently. The local experience database ranks strategies by observed gate results for jobs with the same pose and triangle-budget range.

Default limits are six repair candidates, three consecutive non-improvements, two sources and 1,800 seconds of cumulative stage work. **max_credits** is fixed at zero. Meshy and Tripo Studio remain separate import options through the existing guarded remote MCP flow. There is no automatic cloud fallback. An imported source is never regenerated by the character runner.

## Local reference and visual adapters

Copy the structure in [the example adapter configuration](../examples/character-adapters.example.json) into the ignored workspace/character-adapters.json. Set the executable paths and model name. The built-in wrapper uses loopback-only ComfyUI and a local vision service compatible with /v1/chat/completions. The vision service must support multiple images and JSON-object responses.

The ComfyUI graph file wraps the API-format graph in a front object and an alternate object, each with a graph key and an output key pointing to its SaveImage node. Use the exact strings "{prompt}" and "{seed}" for the text and seed values. The alternate graph must take "{front_image}" as a load-image input and actually condition on the front image. Install and select a suitable local image checkpoint and view-conditioning workflow. The wrapper validates graph schema, output dimensions and local vision approval.

An external reviewer can use MCP or CLI if there is no local vision model. The nine scores are reference_fidelity, anatomy, visual_quality, style, topology, textures, animation, engine and resources. Include written findings and evidence filenames. A candidate with passing technical checks and no review stays at **needs_visual_review**.

MCP tools are create_character_job, run_character_job, character_job_status, get_character_preview and review_character_candidate. MCP input paths are relative to the existing workspace’s imports directory. A run can be limited to one iteration. Configure a client timeout large enough for native Blender work.

## Reproduce tests

~~~powershell
python -m unittest discover -s tests -v
python tests/native_character_smoke.py
~~~

The native smoke builds two original procedural meshes at runtime. It invokes the real MCP server, Blender and Godot, and checks exported animation frames and diagnostic images. It does not use a model service or fabricated visual acceptance.

## Research and tradeoffs

- Bake a high-resolution source to a separate low-resolution target and iterate projection distances without replacing good geometry. Blender documents the selected-to-active bake and cage behavior. [Cycles baking](https://docs.blender.org/manual/en/latest/render/cycles/baking.html)
- Voxel reconstruction and QuadriFlow have different input requirements. QuadriFlow requires a suitably manifold, consistently oriented mesh. Source-specific repair and animation validation still matter after decimation. [Blender remeshing](https://docs.blender.org/manual/en/latest/modeling/meshes/retopology.html)
- The Microsoft upstream TRELLIS.2 release targets Linux and at least 24 GB of GPU memory. Reuse the repository’s local ComfyUI INT8 adapter on the 12 GB Windows laptop. Preserve original shape before expensive UV work. [TRELLIS.2](https://github.com/microsoft/TRELLIS.2)
- UniRig is an open-source alternative for fitting more varied rigs. This workflow does not provision its model weights or benchmark it on the target hardware. [UniRig](https://github.com/VAST-AI-Research/UniRig)
- The native Godot test imports and advances the animation. Khronos’s validator is complementary for format-level auditing. [glTF Validator](https://github.com/KhronosGroup/glTF-Validator)
- Meshy Free currently lists 100 monthly web credits and Meshy’s generation API requires Pro or higher. Tripo Studio lists 200 monthly credits shared with its MCP integration. Tripo Developer API billing is separate. Free-plan Tripo licensing and public model visibility should be verified before an upload. The local experiments spent zero cloud credits. [Meshy web pricing](https://docs.meshy.ai/en/webapp/pricing) · [Meshy API pricing](https://docs.meshy.ai/en/api/pricing) · [Tripo Studio pricing](https://www.tripo3d.ai/pricing) · [Tripo billing](https://www.tripo3d.ai/help/billing/tripo-plan-pricing-and-billing-comparison)

## Known scope

The system is a conservative character candidate generator. It does not reliably reconstruct missing anatomy, infer general character landmarks from arbitrary poses, or guarantee clothing separation and deformation-friendly edge loops. The solid/voxel route can leave geometric artifacts. The regional silhouette check compares to the source and cannot detect a flaw already present in both. The texture approach uses projected PBR maps. Semantic body-part editing, seam inpainting and generative completion remain separate capabilities. Idle, Walk and Run are diagnostic clips without production locomotion, foot locking, finger controls or contact retargeting. The animation test measures deformation and samples poses. It does not prove that there are no collisions throughout the entire clip. Text-only and autonomous visual-review routes require local checkpoints and workflow configuration that were absent on the tested machine.
