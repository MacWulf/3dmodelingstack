# Static mesh repair and quality loop

Keep the generated high-resolution textured GLB and, if available, its aligned
raw geometry checkpoint. For TRELLIS.2, use `target_triangles=0` for the
initial generation when early reduction damages anatomy. Do not overwrite
either source. Low-poly targets are advisory unless the brief explicitly
specifies a technical maximum.

1. Inspect all four previews and the geometry metrics. Record a review
   with concrete findings. If the high-resolution version is unsuitable
   for the game budget, record that and put the job into revision.
2. Call `repair_asset_version(job, source_version, notes, options)` on
   the revised job. For example:
   `{"method":"solid_remesh","target_triangles":15000,"depth":8,"texture_size":1024}`.
   It creates a new candidate using the original high-resolution source,
   including the raw geometry checkpoint where available, without AI
   regeneration or remote credits.
3. Blender reconstructs the surface, simplifies it, creates UVs, transfers
   base color and metallic/roughness from the high-resolution textured model,
   exports GLB and BLEND, renders four directions and verifies GLB reimport.
   Results include actual triangle counts and topology diagnostics.
4. Inspect the new previews, compare with the original reference and earlier
   best candidate, optionally verify Godot import, and submit a fresh review.
   If necessary, change the strategy or target and repeat. If the source
   anatomy itself is unusable, regenerate instead of repeatedly simplifying.
5. The existing version budget and two consecutive non-improvements stop
   rule apply. Failed repair attempts do not replace the previous best.
   A technically valid candidate still requires visual judgment.

Default method: solid remesh using depth 8, then reduction targeting 15k
triangles. Other methods: voxel remesh and direct decimation. All are
heuristics; the requested triangle count can be missed. Do not treat
a valid GLB as proof of good topology, anatomy, or style.

Standalone (local Blender, no AI calls):

```bash
python scripts/repair_character.py highpoly.glb --geometry raw_shape-1024.glb --target 15000 --workspace /path/to/workspace
python scripts/repair_character.py highpoly.glb --geometry raw_shape-1024.glb --target 7500
```

Omit --geometry if unavailable. The input pair must be spatially aligned.
The output directory is unique by default and includes previews, technical
report, reconstructed geometry, Blender project and textured GLB.
The workflow is intended for a single static mesh; repair of rigged or
animated characters and deformation-ready retopology are not implemented.
Only base color and metallic/roughness are rebaked initially; other material
channels are not guaranteed. Quality scoring remains the connected client's
responsibility; do not auto-accept candidates or assume mesh operations
produce deterministic creative quality. See [test results](verification.md).

The standalone repair command uses the explicit `--blender` override first, then the Blender path in the selected workspace settings, then system discovery. Select a trusted workspace with `--workspace` or `ASSET_WORKSPACE`. The default is the checkout’s `workspace` directory.

### Repeated project repairs

For a rejected generation, each `repair_asset` attempt uses the most recent rejected **generation** at the same project index. A rejected repair never becomes the source of the next bake. Inspect the new candidate separately. After approval, the scheduler records the winning attempt number even when it differs from the original queue dispatch.

For a fragmented voxel reconstruction, `{"method":"solid_voxel","depth":9,"voxel_fraction":0.004,"target_triangles":18500,"texture_size":2048,"cage_fraction":0.0015,"ray_fraction":0.007}` is an opt-in example. The geometry copy is welded, solid-remeshed and resampled onto a voxel grid before decimation. Baking samples the untouched textured source. Thin features may merge, and a watertight mesh can still have texture transfer defects. Check every view and the exported GLB.
