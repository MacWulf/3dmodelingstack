# Character pipeline

The default Windows route uses PixelArtistry, Blender assembly, UniRig skeleton and skin weights, and Blender retargeting. The included in-place motion comes from the Quaternius CC0 Walk Loop. Review the crops, fit, skeleton and motion for each new character. A successful export alone does not establish visual quality.

Commands below assume the repository root. For a packaged installation, use the runtime path from `stack3d paths` in place of `src/stack3d`. Developer-only checks under `tests/` require a checkout.

## Workflow decisions

These decisions specify the quality workflow. The unified entry point wires the pinned generator, rig and animation stages, coherent seam separation, and export quality checks. Optional routes and remaining manual reviews are listed below. The primary Windows route uses native runtimes. Choose checks by asset and motion requirements, not by character name; do not commit generated characters, references, or renders.

| Decision | Workflow rule |
| --- | --- |
| Animation export fidelity | When an existing clip must survive export, compare its identity, duration and corresponding poses at multiple points before export and after import in the target engine. Use the asset's own joint mapping, not fixed bone names. Apply sampling changes only where verified for the clip; do not disable baking globally. |
| Separate assets and continuous seams | Keep the head a separate asset. For parts that should deform as one continuous surface, preferentially split a coherent source mesh and preserve compatible boundary positions and skin weights. Check the seam in motion for opening, intersections and visible discontinuity. This does not apply to intentionally independent rigid parts. |
| Real-world plausibility (report only) | When the brief calls for realism and a credible reference exists, compare relevant joint placement, axes, ranges and movement against the corresponding human, species, or mechanism. Use the brief to distinguish deliberate stylization from defects. Report missing references as not assessed; do not fail or auto-pass the asset. Reference examples: [OpenSim human gait](https://pmc.ncbi.nlm.nih.gov/articles/PMC5507211/), [XROMM animal kinematics](https://xromm.org/), [URDF mechanical joints](https://ros-industrial.github.io/ros2_i_training/_source/urdf/introduction.html). |
| Normal-map export (report only) | For tangent-space normal maps, check that the exported tangents match the bake and inspect the imported asset under fixed directional lighting, including mirrored UVs where relevant. Report mismatches; do not flip existing maps or block delivery automatically. Skip for assets without tangent-space normal maps. |
| Support contacts (report only) | For motions with intended support contacts, measure sliding, hovering and penetration in corresponding contact windows, on equivalent surfaces and at like-for-like travel speeds. Contacts are selected by asset and motion, not fixed bone names. Correction is optional: keep it only if it improves the intended contact without unacceptable regressions elsewhere. The current proof covers a flat floor, not general terrain. |
| Rig and skinning alternatives | UniRig stays the default. SkinTokens is an optional branch, assessed on the same asset, motions and representative deformations. It is not a silent fallback and is not provisioned by this bootstrap. The native SkinTokens adapter requires an existing compatible Windows installation and has not been GPU-validated. |
| CPU drafts | Offer an explicitly selected CPU draft path. Choose a model that fits available resources and draft requirements. Do not silently substitute a draft for final TRELLIS.2 output. |
| Surface-detail transfer | Keep UltraTex. If a suitable dense source exists, optionally bake its fine relief into the lighter mesh's normal map. Retain the bake only if matched lighting and multiple views show improvement. This does not fix bad geometry, silhouettes or base color. |
| Mesh reduction (decision deferred) | Do not adopt QSlim or meshoptimizer as a baseline change yet. Compare at the same triangle count on diverse assets, assessing silhouette, important details and new self-intersections, as well as deformed poses where applicable. |

## Unified entry point

Use [run-character.ps1](../launchers/run-character.ps1) to run the pinned pipeline and export checks from one entry point. After the base animation is approved, [optional secondary motion](secondary-physics.md) adds explicit Godot spring and cloth setup and a report-only A/B; it does not rewrite the GLB. Install the separate native Windows runtimes below first. Store inputs, checkpoints and outputs in a per-character run folder outside Git.

~~~powershell
$runner = '.\src\stack3d\launchers\run-character.ps1'
$runArgs = @{ Install = $install; RunDirectory = $run; Blender = $blender; Label = 'my-character' }
& $runner @runArgs -Stage generate -Image C:\inputs\front.png -SplitSpec C:\inputs\split.json
# After inspecting the split output, explicitly continue.
& $runner @runArgs -Stage generate -Image C:\inputs\front.png -SplitSpec C:\inputs\split.json -ApprovedSplit
~~~

The coherent default generates the whole character and keeps silhouette and fit together; a head asset is split from the same weighted surface after rigging. For independently reconstructed parts, opt into **-Assembly separate** for generation and assembly and pass the reviewed **-FitSpec**. Use a fresh run when changing reference, split prompt, assembly mode or reconstruction settings: successful artifacts are not overwritten on resume.

~~~powershell
$source = "$run\my-character-08\output\3d\my-character_body_final_00001.glb"
& $runner @runArgs -Stage rig -Source $source -UniRigHome 'C:\char-unirig' -ReviewSkeleton
# Inspect skeleton, optionally supply -EditedSkeleton, then resume:
& $runner @runArgs -Stage rig -Source $source -UniRigHome 'C:\char-unirig'
$motion = '.\src\stack3d\resources\templates\quaternius-walk-in-place.json'
& $runner @runArgs -Stage animate -Source "$run\unirig\03-unirig-native.glb" -Motion $motion -BoneMap C:\inputs\bone-map.json -Candidate "$run\animated.glb"
# Plane is measured on this asset in Blender world coordinates; the normal points towards the head.
& $runner @runArgs -Stage coherent-split -Source "$run\animated.glb" -PlaneSpec C:\inputs\neck-plane.json
& $runner @runArgs -Stage verify -Candidate "$run\coherent\character.glb" -PreserveFrom "$run\animated.glb" -Godot C:\tools\Godot_console.exe
~~~

The neck-plane JSON contains **point** and **normal** arrays of three numbers, plus optional **tolerance** in mesh units. Copy [the template](../resources/templates/plane.template.json) and replace the point and normal after inspecting the character. The coherent step requires one source mesh, rejects unsupported shape keys, preserves seam IDs and weights, and writes **character.glb**, a separate skinned **head.glb**, and **seam.json**. Its gap test distinguishes rest-only from sampled motion. Still check color, shading and silhouette at the seam in the target engine before approval. The stage gate does not auto-approve anatomy or appearance.

- **SkinTokens:** an explicit same-skeleton A/B branch, not the default. Run **-Stage skin-alternative -Source <rigged-glb> -Candidate <new-glb> -SkinTokensHome <absolute Windows install>**. Supply a separately installed and reviewed upstream SkinTokens demo with its local weights and Python environment. Integration target: [SkinTokens source revision](https://github.com/VAST-AI-Research/SkinTokens/tree/273b691d35989d71cd17ff2895fdc735097b92d1). The wrapper runs offline and does not install it or replace approved skin weights. Apply the same clip and review deformations on both.
- **CPU sketch:** run **-Stage cpu-draft -Image <foreground-image> -DraftPython <TripoSR-compatible-python.exe> -DraftRepo <upstream-checkout> -DraftWeights <local-weights>**. This wraps the existing local adapter, tags output by filename as a draft and never runs as an automatic fallback for final assets.
- **Rigid multipart objects:** use the explicitly selected [PartCrafter route](../adapters/partcrafter/README.md), not the deforming-character pipeline. Carry each independently editable part through asset handoff.
- For optional dense-to-light relief transfer, use **-Stage normal-detail -Source <UV-mapped-low-glb> -DenseSource <aligned-high-glb> -Candidate <new-glb> -RayDistance <measured-distance>**. It CPU-bakes a tangent-space map onto an unrigged, single-material target and exports explicit tangents. Keep it as a separate candidate and inspect it under matched lighting; do not overwrite UltraTex output or silently change the simplifier. Contact fixes remain opt-in. The **contacts** stage can sample a reviewed active clip with real world travel and explicitly annotated bone-local contact offsets and windows (see [template](../resources/templates/contact.template.json)). It does not infer plants or run a correction. For plausibility, supply measured values and evidence; unknown references are not passes.

## 1. Prepare an empty Windows machine

- Windows x64, recent NVIDIA driver with CUDA 12.8 support; 12 GiB RTX 40-series + 64 GB host RAM was tested, not a minimum spec. Use system-managed pagefile and plan for **100 GB or more** free for both model runtimes and temporary generated files.
- Install Git, curl/tar, Python **3.12.10 x64**, Blender **5.2.3**, and VS 2022 Build Tools **Desktop development with C++** (MSVC and Windows SDK). Run `nvidia-smi` and check Python/Blender versions. The env uses PyTorch 2.8.0+cu128 and TorchVision 0.23.0+cu128 and checks native CUDA.
- From the repo root in PowerShell, using short paths without spaces for runtime/output:

```powershell
$install = 'C:\char-stack'
$run = 'C:\char-run'
$preflight = 'C:\char-preflight'
$blender = 'C:\Program Files\Blender Foundation\Blender 5.2\blender.exe'
.\src\stack3d\launchers\bootstrap-windows.ps1 -Root $install -Python 'C:\PATH\TO\Python312\python.exe'
.\src\stack3d\launchers\run-windows.ps1 -Install $install -RunDirectory $preflight -Blender $blender -Stage preflight
```

Sources, node versions, and 15 model digests are recorded in [sources.json](../resources/sources.json), [models.json](../resources/models.json) and [windows-lock.txt](../adapters/pixelartistry/windows-lock.txt). Runtime dependencies are fetched with pinned revisions and official wheels/model publishers; no paid services or API keys. For ModelScope use the listed asset paths if the direct endpoint is unavailable, rename to the manifest names, and run `python src/stack3d/adapters/pixelartistry/models.py C:/char-stack/ComfyUI/models` before proceeding. Never suppress a checksum mismatch. Bootstrap installs the pinned and checksum-verified CuMesh wheel. If upgrading an earlier installation, rerun the bootstrap before generation. Bootstrap assumes upstream Git/registries remain reachable. If Git fetch fails on an upstream, recover that same commit, not a moving branch.

## 2. Prepare native UniRig on Windows

Install Git, [Astral uv](https://docs.astral.sh/uv/getting-started/installation/) and the NVIDIA driver. Use a dedicated short directory for the separate Python 3.11/CUDA 12.8 runtime. No WSL or shared ComfyUI environment is required.

~~~powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\src\stack3d\launchers\bootstrap-unirig-windows.ps1 -Root C:\char-unirig
~~~

The bootstrap verifies both checkpoint digests, tests the CUDA extensions, caches the OPT architecture and registers readiness only on success. See [native UniRig notes](native-unirig.md) for implementation choices and evidence. The Bash files are retained for existing Linux deployments and are not called from the Windows workflow.

## 3. Generate a character from your own reference

Use an original or authorized full-body reference in a neutral stance, straight front view, with a plain background. Side and back references help to judge depth and fit. Set up a fresh run directory and adapt [the split template](../resources/templates/split.template.json): keep the body prompt and define a separate head crop in pixel coordinates. Add arm, leg or loincloth slots only when separately generated detail is worth the seam. The available slots come from Philipp's 07b graph. Use his single-part 07 workflow for a different slot shape.

```powershell
$runner = '.\src\stack3d\launchers\run-windows.ps1'
$label = 'my-character'
$parts = @('head', 'body')
& $runner -Install $install -RunDirectory $run -Blender $blender -Label $label -Stage split -Image C:\inputs\front.png -SplitSpec C:\inputs\split.json
& $runner -Install $install -RunDirectory $run -Blender $blender -Label $label -Stage parts -Parts $parts -Profile body-1024
```

Review split images for proportion and pose drift. Graph 08 produces the mesh and materials (Quad Reconstruct, Stack3D remesh, UV unwrap, Bake Forger and UltraTex). On the default route the old WTiVo reconstruction, both LODTailor trimming stages and Fast Merge are replaced without modifying the author checkout. The default 12 GiB generation profile is `body-1024`; `body-1536` changes the generation resolution, not the tested 1024 CuMesh grid. CuMesh and CGAL default body optimization targets 19,000 triangles. Every body or separate component has a configurable nominal triangle budget. WTiVo retains the pinned LODTailor 5% tolerance around that nominal target (19,950 maximum for the body). The final exported triangle count and any overage of the nominal target are recorded and the route fails if its maximum is exceeded. Legacy `-6m` profile aliases are still accepted. WTiVo uses a 6M body proxy by default when explicitly selected.

Inspect the GLBs in Blender before assembly. Copy [the placement template](../resources/templates/placement.template.json) and measure the actual scale, rotation and translations for this character. Keep the head separate; when parts should form a continuous deforming surface, prefer splitting a coherent source mesh and check the seam in motion. If parts are generated separately, inspect their fit and hide the seam under clothing or intentional overlap where appropriate. Check the front, back, side and three-quarter views. For optional limb cuts set `body_cuts` entries with `name`, `point`, `normal`, `seed` and `bounds: [[min_x,min_y,min_z],[max_x,max_y,max_z]]` in transformed body coordinates. The plane normal points toward the portion to remove. A local cut must cap cleanly within its bounds; if it fails, remeasure instead of widening it blindly. Alternatively, assemble and export a self-contained unrigged GLB from Blender.

```powershell
& $runner -Install $install -RunDirectory $run -Blender $blender -Label $label -Stage assemble -FitSpec C:\inputs\placement.json
```

## 4. Rig, retarget and verify

Use the native entry point shown above. Stop at skeleton review, inspect the predicted FBX in Blender, and resume with the approved skeleton or supply -EditedSkeleton. Use a fresh run directory for a different source. Outputs are 01-predicted-skeleton.fbx, 02-predicted-skin.fbx and 03-unirig-native.glb in the run's unirig directory. The merge transfers the predicted rig to the source mesh; use the merged GLB, not the weight-prediction FBX.

Map the exact joints on this rig to the clip's anatomical joint names. [The bone-map template](../resources/templates/bone-map.template.json) shows its format, not a universal mapping; replace all placeholders and map and review each relevant limb. The allowed target names are the keys in the motion JSON's first frame. If geometry needs a custom skeleton, review it before skinning. Apply the walk:

```powershell
& $blender --background --threads 4 --python-exit-code 2 --python .\src\stack3d\engines\blender\retarget.py -- "$run\unirig\03-unirig-native.glb" .\src\stack3d\resources\templates\quaternius-walk-in-place.json C:\inputs\bone-map.json "$run\animated.glb"
& "$install\venv\Scripts\python.exe" .\src\stack3d\quality\verify-glb.py "$run\animated.glb" --animated --new-clip
& $blender --background "$run\animated.blend" --python-exit-code 2 --python .\tests\native\check_walk.py
```

For a roundtrip that must preserve approved animation, keep the approved pre-export GLB and verify the candidate in Godot 4:

```powershell
& "$install\venv\Scripts\python.exe" .\src\stack3d\quality\verify-glb.py "$run\animated-candidate.glb" --animated --preserve-from "$run\animated-approved.glb" --godot "C:\tools\Godot.exe" --report "$run\export-quality.json"
if ($LASTEXITCODE) { throw "Animation-preservation check failed. Keep the approved GLB." }
```

The check requires matching clip names, one matching named skeleton and bind pose, and native playback within position, rotation, scale and duration tolerances. It samples joint poses, not mesh appearance, physics, or animation of non-joint scene nodes. It is not a cross-rig or retargeting quality metric. Only use `--new-clip` when no approved clip exists yet. The normal-map advisory flags missing explicit tangents, without blocking; a clean structural result still needs a fixed-light visual check.

Supply `--review-evidence <file.json>` for non-blocking checks of externally measured data. `plausibility` takes a `source` and `observations` with `name`, `units`, `actual` and `range: [minimum, maximum]`. `contacts` takes `surface: "flat"`, `limits` (`slide_speed`, `hover`, `penetration`), and `windows` with `contact`, `floor_y`, and time-ordered `samples: [[seconds, x, y, z], ...]` in a common Y-up world frame. This computes contact errors from annotated samples; it does not infer plants, collect world poses, select biological references, or alter the motion. Missing inputs remain `not_assessed`.

The walk regression assumes a full mapping of at least 15 joints. Review the actual movement from front and side after reimport; a file with valid skin, animation and embedded material maps can still have visible stretch or gaps. Keep logs, exact node versions and parameters with the run outside version control. The baseline was exercised on two distinct shapes through assembly and one shape through native rigging and animation export. The animated GLB had 13,490 triangles, two textured and skinned primitives and one animation. Those are verification results, not required counts or quality promises for every character.
## Provenance and redistribution

- [Philipp Sieben / PixelArtistry Split Character (pinned)](https://github.com/pixelartistry/PixelArtistry-Split-Character/tree/422748f89fbe3c77a024c9599e750fdda43508d3): crop/split graphs 07/07b, 08 and reference-front assembly. The upstream cyclops image remains upstream.
- [PixelArtistry Animated Characters (pinned)](https://github.com/pixelartistry/PixelArtistry-Animated-Characters/tree/72fe8c2d2c1c02db5dfdc41598bdeaf13cebecc6): upstream graph 05 on which 08 depends; [MostAadTech Watertight installer](https://github.com/Mstafa-awad/Watertight-Meshes/tree/be44271acfc93ff7a11df00915d0f5857c7bd0e2) and UltraTex/WÂ­TiVo/LOD nodes, [VisualBruno/CuMesh](https://github.com/visualbruno/ComfyUI-Trellis2/tree/14597418bbe33a440ead4667e2966408f0524a21), and [city96/ComfyUI-GGUF](https://github.com/city96/ComfyUI-GGUF).
- [VAST AI Research UniRig (pinned)](https://github.com/VAST-AI-Research/UniRig/tree/6793c6640ff01c8fb389f3993434124bb43d2933) and [official checkpoint repo](https://huggingface.co/VAST-AI/UniRig): independent skeleton, skin and merge. Repo code and checkpoint terms are distinct.
- [Quaternius Universal Animation Library](https://quaternius.com/packs/universalanimationlibrary.html), CC0 Walk Loop, fitted in [ActionForge](https://actionforge.app/) for the comparison baseline. Motion JSON includes only sampled rotations and displacement, not the ActionForge rig, source mesh, source code, or service. ActionForge is not needed to rerun the included clip. Our Blender retargeting is not a UniRig feature.
- No upstream code archives, installers, private experiment logs, machine paths, credentials, or model weights are vendored here. Each dependency keeps its own license. PixelArtistry MIT covers its authored materials, not all node/model dependencies. The exact [FLUX.2 Klein Base 9B model](https://huggingface.co/black-forest-labs/FLUX.2-klein-base-9B) has a **non-commercial** model license; this baseline is not cleared for commercial work.

### Optional joint deformation check
Run after the mesh has been split and the animation exported (or directly on a
rigged, animated one-piece GLB). Use a short isolated bend clip with its first
frame neutral. Copy `examples/joint.template.json` and name the actual mesh,
bone and clip, and set a reviewed local radius in Blender world units. The
stage does not infer anatomy, adjust the skeleton, or regenerate materials.

```powershell
& $runner @runArgs -Stage joint-check -Source "$run\bend.glb" -JointSpec C:\inputs\joint.json -ReviewEvidence "$run\joint-before.json"
& $runner @runArgs -Stage joint-check -Source "$run\bend.glb" -JointSpec C:\inputs\joint.json -ReviewEvidence "$run\joint-ab.json" -Candidate "$run\bend-psk.glb" -CorrectionOutput "$run\bend-corrected.glb" -Godot C:\tools\Godot_console.exe
```

By default the stage reports only. A supplied candidate should be a local baked
pose correction, e.g. [Blender Studio Pose Shape Keys](https://studio.blender.org/tools/addons/pose_shape_keys).
The stage does not sculpt new corrections. Without `-Candidate`, it can try one
narrow automatic fix: set the designated existing corrective morphâ€™s animation
weights to zero, if `attenuate_morph` names it in the reviewed spec and the
severe-intersection gate already passed. This writes a separate trial first.
With explicit `-CorrectionOutput`, the stage
automatically selects the candidate only for sustained, severe intersections:
at least 20 non-neighbor triangle pairs and at least 5% of local faces involved
across three consecutive samples, with a clean neutral pose. These initial
thresholds are conservative heuristics, not anatomical scores. The candidate
must clear all measured local intersections without materially increasing the
local edge-strain proxy, changing unchanged areas or creating intersections
with adjacent faces of the same mesh. Initial support is one reviewed clip and
one skinned mesh region; topology, UVs, weights, shading and rig must stay
matched. The existing native Godot check must then preserve the clip and bone
poses. The source and independently authored candidate remain untouched.
Missing evidence, isolated or ambiguous issues, or failed verification leave
the original in place. Visual quality, cross-object collisions and unsampled
frames still need review; existing Blender Studio/manual workflows remain valid.

### Which tool to use for a joint correction

| What you see | Start with | What to keep |
| --- | --- | --- |
| The bend pivots in the wrong place, or you need better controls to inspect it | In Blender, check the existing bone head and axis first. Use [CloudRig](https://studio.blender.org/tools/addons/cloudrig/introduction) when an artist needs a control rig for a supported template. | Fix the joint before shaping the mesh. Keep the existing UniRig/SkinTokens path by default; CloudRig is optional, not an automatic re-rig. |
| The bend pulls unrelated faces, or there are stray weight islands | Blender Weight Paint + [Easy Weight](https://studio.blender.org/tools/addons/easy_weight). Use its island audit, then inspect the local weight transition. | Refine the smallest affected region and retest before sculpting. |
| A correctly weighted organic joint loses volume at a specific angle | [Pose Shape Keys](https://studio.blender.org/tools/addons/pose_shape_keys) for a localized posed correction. Blender [Preserve Volume](https://docs.blender.org/manual/en/latest/modeling/modifiers/deform/armature.html) can provide an initial shape, not a mandatory global setting. | Bake the accepted local shape and its animation; don't depend on a Blender-only driver in the game. |
| Cloth pinches or passes through itself while bending | Blender [Cloth with self-collision](https://docs.blender.org/manual/en/latest/physics/cloth/settings/collisions.html) can provide a candidate fold. Compare it to the original and retain only the useful portion as a Pose Shape Keys correction. | Export the baked correction, not the live simulation. A visible fold alone is not a defect if it fits the material. |
| A rigid part should not deform at the hinge | Use separate rigid pieces with bone parenting or rigid weights; keep the flex or joint gap where the design expects it. | Do not use an organic-volume preset across the rigid parts. |
| The candidate looks better in Blender | Use the `joint-check` report, a synchronized side-view comparison of the same motion (including intermediate poses), and [Godot native GLB reimport](https://docs.godotengine.org/en/stable/tutorials/assets_pipeline/importing_3d_scenes/available_formats.html). | Visually inspect the imported bend; the automated checks do not prove that the result looks natural. |

Authoring reference: [Blender Studio rigging pipeline](https://studio.blender.org/tools/pipeline-overview/rigging).
The authoring add-ons are optional and are not installed by the automated gate.

Reproduce the native gate (Blender 4.3.2 and Godot 4 headless):

```bash
blender -b --python-exit-code 2 --python tests/native/make_joint_fixture.py -- /tmp/joint-proof
blender -b --python-exit-code 2 --python src/stack3d/quality/joint-check.py -- /tmp/joint-proof/bad.glb /tmp/joint-proof/spec.json /tmp/joint-proof/report.json --auto-candidate /tmp/joint-proof/trial.glb
python src/stack3d/quality/promote-joint.py /tmp/joint-proof/bad.glb /tmp/joint-proof/trial.glb /tmp/joint-proof/report.json /tmp/joint-proof/promoted.glb --godot godot
```

### Remesh backends (native Windows)

- **CuMesh (default):** [GPU dual contouring](https://github.com/JeffreyXiang/CuMesh), 1024 grid, band 1, inner-face removal, then the tested CuMesh topology cleanup and simplification. Restore the input coordinate system for the dense and low-poly outputs. The dense output feeds Bake Forger and the optimized output feeds UV unwrap and UltraTex. No automatic lower-quality fallback or backend switching.
- **CGAL (explicit alternative):** [Alpha Wrapping](https://doc.cgal.org/latest/Alpha_wrap_3/), alpha 0.004 and offset 0.0007 in normalized model units, followed by topology-preserving QEM. Install separately with `-WithCGAL` at bootstrap and select `-RemeshBackend cgal` or set `remesh_backend` to `cgal` in the workspace before project creation. GPL-licensed upstream package is not bundled or relicensed. CPU reconstruction runs in a bounded subprocess (300 seconds, at most eight logical CPUs, below-normal priority on Windows). The rest of the workflow still uses NVIDIA CUDA.

- **WTiVo (explicit legacy alternative):** select `-RemeshBackend wtivo` or set `remesh_backend` to `wtivo` before creating a new project; install optional pinned WTiVo and LODTailor nodes with `-WithWTiVo` at bootstrap. `wtivo_cpu_limit` (or `-WTiVoCPULimit`) defaults to **8 logical CPUs**, enforced as OS process affinity before native CGAL initialization and the native thread setting, not just a thread-count hint. On the tested i9-13900HX / 32 logical CPU Windows machine, 32 logical CPUs stalled, whereas **31 logical CPUs completed 3/3 repeated 6M-proxy runs (44.6, 53.9, 59.4 s)**; integrated 8-CPU tests finished in 55 and 131 s. These are measurements on that hardware, not a universal stability guarantee. Test your own hardware before increasing the cap. The 180-second native timeout and bounded 6M retry then 2M fallback are retained; evidence records every attempt and the requested CPU cap. The original LODTailor trimming nodes are retained only for this route, and the same lossless GLB bridge replaces Fast Merge.

Each part records its backend and triangle budget in `remesh.json`, with edge defects and intersection checks for the CuMesh/CGAL routes, and native retry evidence for WTiVo. The legacy adaptive Fast Merge is replaced with a byte-preserving GLB bridge that only adapts the Bake Forger file wrapper for UltraTex, avoiding geometry mutation. CuMesh can leave open edges, and simplification after CGAL can introduce intersections. The budget policy only selects a candidate and never auto-approves geometry. Neither a closed mesh nor a low distance metric alone proves visual or animation quality. Inspect silhouette, facial detail, folds, UVs and downstream rigging before approving. To compare backends, create a separate run rather than overwriting previously approved geometry.

The original author workflow remains pinned for reference; only the generated API graph is adapted at runtime. CuMesh is MIT; CGAL Alpha Wrapping is GPL. Source revisions and wheel checksum are recorded in `resources/sources.json`.

### Adjustable triangle budget and bounded CuMesh recovery

For the MCP `generate` or `part` stage, pass `inputs: {"triangle_budget": 9000, "max_triangle_budget": 19000}` to `run_next_step`. Values are integers from 100 to 500000; the maximum must be at least the target. An explicit target alone is fixed; a maximum equal to target disables escalation. Without an override, CuMesh separate components start at their existing nominal budget and may rise to 19000; the body defaults to fixed 19000. CGAL and WTiVo accept explicit fixed targets (WTiVo retains its upstream 5% tolerance). For CLI launchers use `-TriangleBudget` and `-MaxTriangleBudget` for one component at a time.

For CuMesh with a higher ceiling, simplify the same dense geometry at the nominal budget, then only if normalized sampled source-to-surface P95 error is at least 1.5% of the original mesh extent or at least 10% of faces self-intersect, try up to two larger budgets (2x and the ceiling). Require at least 25% improvement in one of these metrics without material regression in the other, boundary length or maximum sampled error, or more nonmanifold edges. If measurement fails, do not escalate on missing evidence. These thresholds guide retries, not product acceptance or anatomy. The final candidate still requires visual QA; open edges and intersections may remain. Record candidate metrics, nominal/effective/maximum budgets and final GLB triangles in `remesh.json`. No model rerun or silent backend switch is needed for the simplification trials.
