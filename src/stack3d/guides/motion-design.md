# Anatomy-aware motion design (manual opt-in)

Use `recommend_tools(goal="motion-design", source_file=...)` on a rigged GLB.
This route is intentionally separate from default character generation. It does not
download weights, generate a motion, change the asset or approve a revision.
It is an agent workflow, not a promise of universal text-to-AAA animation.

For an authorized local video, use `recommend_tools(goal="motion-capture", source_file="take.mp4")` and `get_guidance(topic="motion-capture-guide")`. The `motion_capture` tool can use the prepared V2 skeleton route for animals and independent MediaPipe channels for human motion.

## Run without unnecessary pauses

The recommendation is read-only. Once authorized, the host agent executes the
selected route. Reuse an existing animated GLB for contact repair and skip
motion generation. For a static rig, inspect anatomy, generate the requested
motion and pass **parsed JSON objects** for both motion and bone_map to the
animate step. Never let a missing custom clip trigger the bundled sample walk.
For queued work, read the plan indices and use queue_update before approving
the preceding step if inputs depend on its evidence. Inspect get_evidence for
the exact attempt and actual playback before review_step. Continue independently
when the brief is met. Ask about ambiguous intent, required download approvals
and final visual acceptance. Keep the prior asset on regressions.

## Agent chooses the technique; install only when needed

Choose the workflow per requested action, rig/anatomy, available reference,
required contact precision and desired naturalness. The reference/contact route
and learned motion are complementary, not compulsory sequential stages.
For human-like characters, prefer ARDY-SOMA with a reviewed human skeleton;
Kimodo.cpp motion is an optional fallback, not a simultaneous requirement.
Keep the shared LLM2Vec text encoder independently from the motion weights.
For nonhumanoids select reference-driven key poses/retargeting first; evaluate
MoCapAnything V2 when suitable motion footage exists and UniMate for reviewed
local motion layers (e.g. ears/head). They are not universal text-to-AAA routes.
Only provision the selected backend after checking local availability, license,
disk and the actual requested action.

## ARDY humanoid motion route (opt-in)

- Upstream [ARDY](https://github.com/nv-tlabs/ardy) revision
  `e706e27acc88070918308a10922b8f7174d0825e` (Apache-2.0 code).
  SOMA30 weights [ARDY-SOMA-RP-30FPS-Horizon60](https://huggingface.co/nvidia/ARDY-SOMA-RP-30FPS-Horizon60),
  revision `244215084b22fcd29ab743017330e87411fe168a`, NVIDIA Open Model license.
  Model files approximately 769 MB; Python/PyTorch and text encoder separate.
  The recommendation returns motion_routes.ardy_setup, ardy_requirements,
  ardy_adapter, soma_clip_adapter and blender paths. Read setup before installing.
  Follow upstream native install in an isolated compatible Python runtime.
  Use an explicit checkpoint directory; never download at inference time.
- Use the supplied local adapter `adapters/ardy/generate.py` with that runtime:
  `--checkpoints-dir <parent-of-model-folder> --encoder <kmd-encode> --encoder-model <encoder.gguf> --prompt "A person walks forward at a relaxed pace." --duration 4 --device cuda --output <new.npz>`.
  This encodes the exact prompt in temporary files and runs inference in one
  call. Use CPU when CUDA is unavailable (default cpu). For an existing verified
  embedding replace both encoder flags with `--embedding <prompt.f32>`.
  Build `kmd-encode` from pinned Kimodo.cpp. For a separate embedding run
  `kmd-encode <encoder.gguf> <prompt.txt> <prompt.f32>` (tokenizer next to GGUF).
  Supply 4096 little-endian float32 LLM2Vec embedding values from the actual
  selected prompt (Kimodo.cpp compatible LLM2Vec, not Llama Guard or plain
  Llama chat embeddings). Alternatively use upstream ARDY's official text
  encoder and generation CLI; retain SOMA30 data rather than 77-joint expansion.
  For multi-action clips use upstream constraint JSON with `--constraints`
  and independently inspect timing, poses and root path.
- [Pinned upstream generation settings](https://github.com/nv-tlabs/ardy/blob/e706e27acc88070918308a10922b8f7174d0825e/scripts/generate.py)
  use 5 seconds and the full checkpoint schedule. This adapter defaults to
  4 seconds (120 frames), accepts 0.5–20 seconds, rounds to 30 fps, and uses
  seed 42 for repeatability. Match the brief or reference duration. Keep all
  10 steps for this checkpoint. Use fewer only for a speed trial. Guidance
  is 2.0 for text and 2.0 for supplied constraints. Unlike upstream SOMA
  defaults this path skips native postprocessing and retains 30 joints.
  Check contacts independently. Constraints use zero-based frame indices.
- Review actual source and target skeleton axes and joint hierarchy. Run
  `blender -b --factory-startup --disable-autoexec --python-exit-code 1 --python soma-motion-to-clip.py -- <static-rig.glb> <motion.npz> <reviewed-map.json> <clip.json>`.
  Map target bone names to official SOMA30 names, with one Hips mapping;
  `segment_alignment` maps parent to adjacent mapped target child. Explicitly
  choose `facing_degrees` if needed and `root_travel` true only if requested.
  Example map fragment (extend to the actual moving joints):
  `{"map":{"Root":"Hips","Thigh.L":"LeftLeg","Calf.L":"LeftShin"},"segment_alignment":{"Thigh.L":"Calf.L"},"facing_degrees":0,"root_travel":false,"source_floor_z":0}`.
  Upstream +Z becomes Blender -Y. Rotate around Blender Z to match the
  actual forward axis. Keep the source floor at zero unless measured otherwise.
  Set root travel for world displacement, leave it off for engine-driven motion.
  Pass the resulting clip and companion bone-map JSON as the existing
  retarget stage's inputs.motion and inputs.bone_map. Review actual deformation.
- Kimodo.cpp [upstream](https://github.com/localai-org/kimodo.cpp) revision
  `75ed52d2d3ec767a9bac79d11060b65d99f61a89`: separately provision motion
  checkpoint only for a selected fallback. Keep its encoder if ARDY uses it.
  Do not assume a motion's human benchmark applies to nonhuman rigs.

## Ground contact (flat surface; opt-in corrective stage)

Select the optional `ground` extra in the character workflow, after motion
generation/retargeting and before coherent split and export. For an existing
animated GLB, create a project with source=animated, target=animated,
extras=["ground"]. The durable worker produces a new review candidate. The
input must be a single animated skinned GLB with no morphs. Use one
armature and one action. Bake object motion into the root bone first. Use a single continuous skinned
body before splitting or separately handling garments. Supply reviewed
`inputs.ground` with exact bone names, e.g.:

```json
{"chains":{"hoof.L":["upper.L","lower.L"],"hoof.R":["upper.R","lower.R"]},
 "mode":"walk","sample_factors":[1,2,4,8]}
```

Chains contain 2–8 directly adjacent nonzero bone segments and a separate
end bone as the key. Independent chains must not overlap. For standing use
`mode:"stand"`; for jumping, flying or landing use `mode:"explicit"`
with `support_windows:{"hoof.L":[[0.0,0.2],[1.0,1.3]]}` (seconds relative to
clip start); never classify an aerial clip as walking. Optional `floor_z`
is Blender world Z; otherwise the lowest rest surface is the ground.
Walk infers support from height/speed and needs visual stance review.
The solver uses real skinned mesh heights, native Blender IK, actual
head-to-head lengths, bounded vertical body correction and preserves
non-support motion as far as feasible. Horizontal travel is separate.
Start with [1,2,4,8]. Increase density automatically on failed QA or a
missed explicit interval. Each window must contain a key. The 4,000-interval
budget applies per rate. Use 1–16 independent chains and a separate body root. Reimport
checks full skinned mesh penetration and support patches at keys and
quarter/half/three-quarter intervals (0.3% body height tolerance).
Reimport must preserve triangle/material counts and duration within half
a source frame. Also require segment length change below 0.01% of height,
root shift at most 8% and 95th-percentile bend change at most 15 degrees.
These are Stack3D thresholds. Compare deformation.json before and after
correction, inspect unweighted vertices and edges stretched over 2x.
A report status of review means a technical candidate, never approval.
Inspect motion, body/limb angles, silhouette and materials; reject visibly
worse results. No universal animal gait guarantee, no uneven terrain
raycast or continuous-time proof. If unsupported or no candidate passes,
keep the unmodified source and revise motion. Approve only after actual visual review; the normal verification/export stage
then consumes the approved candidate.

### Source timing and raised hands

For known integer clip rates (1-120 fps) pass `inputs.ground.source_fps`.
Measure duration first. It must span a whole number of source intervals.
Otherwise omit the field and inspect timing after reimport. A 120-frame
30 fps clip spans 119 intervals. Use 30 and factors [2,4,8] for half-frame
stance boundaries. The Blender import scene can be set to a different rate.
Check support duty per foot against playback. A pass against inferred
labels can still flatten the swing phase. When available, inspect the
model's foot contact channels, confirm order against toe/heel trajectories
and supply explicit windows. Measure the floor from planted soles if rest
stance differs substantially. Retain the original clip and compare both.

In a T pose, thumbs can reach above the neck plane. Inspect the full rest
mesh before splitting. If a global cut would intersect hands, measure a
closed central neck section below the chin. Set `inputs.plane.radius` in
Blender world units around the plane normal through the supplied point.
Keep the entire head and hair inside this cylinder and all raised hands
outside. A surface crossing the cylinder boundary at or above the cut is
rejected. Omit radius for an unrestricted plane. Check head-only export,
hand geometry, seam and animation together.

## Choose a route by the action and anatomy

1. Inspect the current mesh and rest skeleton, including parent hierarchy, segment
   lengths, axes, deformation weights, and actual surface landmarks (for example
   sole, muzzle or object handle). Verify joints that the action requires. For an
   articulated object, identify its actual pivot, movement range and stops;
   do not invent biological anatomy. Do not equate bone names or leaf nodes with
   anatomical landmarks.
2. Describe the action in phases. Establish endpoint poses, body path, support
   intervals and contact points; use a licensed same-species or mechanically
   analogous reference when possible. A different species' idle/rest poses may
   be physically wrong even if its skeleton has compatible limbs.
3. For well-represented human actions, the available humanoid motion route may be
   used on a reviewed compatible bone map. Never run it on a quadruped merely
   by renaming limbs. For other anatomy, prefer reference-driven pose blocking:
   author the key poses on the actual rig and preserve reference timing. Blender
   keyframes, IK, pole targets, local rotation limits, and animation baking are
   the primary tools. For locomotion preserve stride/support timing; for limbs
   that do not support weight, use the action's actual constraints.
4. Sample the source or authored key poses with consistent axes and scale. Use
   root motion and world-space contacts, not just local joint rotations.
   For an in-place cyclic source, reconstruct root motion from stance velocity
   only if the clip is suitable and the speed is identifiable. Adapt stride to
   the receiving limb's reach without stretching bones. For a stationary action
   lock stationary contacts. For recumbency/support changes check the deformed
   body surface, not just feet. Maintain contact at transitions and do not use
   unconditional ground snapping for a jump or flight.
5. The local Blender action is editable. Bake only after visual review of the
   blocking pass and of the transitions. If a target-compatible custom clip is
   imported to Stack3D, provide its actual bone map and full motion; an already
   animated GLB can go through the normal verification route. Compare source,
   blocked, refined and exported motions; measure contact drift, root trajectory,
   ground penetration, joint limits, distortion and clip continuity.
   Keep the earlier candidate if refinement worsens it.

## Optional model routes (not baseline)

- [UniMate](https://github.com/Friedrich-M/UniMate) supports arbitrary skeletons,
  with reviewed labels/facing, text sampling and in-betweening. Code MIT; released
  weights CC BY-NC 4.0. Treat output as a candidate. The same keyframe features
  need not preserve integrated root movement or foot contacts. Compare to the
  authored guide and restore explicit constraints only where justified.
- [Kirin](https://github.com/briannlongzhao/kirin) is specialized for quadrupeds;
  its text-only weights are published at
  [Hugging Face](https://huggingface.co/briannlongzhao/kirin). It outputs 34 joint
  positions, not arbitrary target rotations. Its official text-only CPU route
  executed locally, but test walking, jump and lying prompts often produced
  nearly stationary motion. Image conditioning needs the corresponding encoder
  access. Do not make it the default or silently download it.
- [MoCapAnything V2](https://github.com/phongdaot/MocapAnything) is a candidate
  for video-to-motion across rigs, not text-to-motion; custom-rig preprocessing
  requires a base and reference action. See upstream instructions. Pinned revision `c99fb22c2f6001958c73c197065322b98ca0b93b`. Six official demo-rig CPU inference/export tests succeeded (bird and dragon promising, ant walking rejected); native Windows CUDA and unseen custom-rig quality remain unverified. Use the upstream reference action and rig preprocessing, preserve source timing and validate contact separately.

Neither a licensed reference clip nor a model output is a substitute for
checking the actual target mesh. Do not bundle third-party source footage,
datasets, models, reference characters or generated clips in the repository.

## Optional proxy heat skinning

Only consider this if stress poses reveal clear weight contamination. Blender's
direct Bone Heat weights may fail on messy geometry or duplicated seams. A
voxel-remeshed disposable proxy can allow native heat weighting; use nearest-face
interpolated vertex-group transfer back onto the unchanged original body. This
is a candidate, not an automatic correction. Compare identical bone animation
and original/reweighted skin before acceptance.

The installed route returns the native Blender script path and executable.
Run with a self-contained, **static** GLB containing one mesh and one armature:

```text
blender -b --factory-startup --disable-autoexec --python-exit-code 1 --python <proxy_skin.py> -- <input.glb> <new-candidate.glb> <voxel-fraction>
```

A voxel fraction relative to the longest dimension (allowed 0.003–0.02, start at 0.009) is explicitly
selected. Smaller fractions cost more; use the least coarse proxy that retains
all relevant limbs. If heat fails or any vertex has no valid deform weights, fail
rather than invent a fallback. No fixed topology or character template is used.
The script refuses multi-mesh, morph-target and animated assets: use a staged
per-component, reviewed workflow for those cases. It exports a distinct local
candidate; check the rig hierarchy/bind, geometry, material/texture, and actual
motion again **before** accepting it. No external model or paid service is needed.

## Foundations

- [Blender Studio animation workflow](https://studio.blender.org/tools/artist-guide/shot-production/animation)
- [Blender Studio rigging and corrective shape keys](https://studio.blender.org/tools/artist-guide/asset-creation/rigging)
- [Native IK constraint](https://docs.blender.org/manual/en/4.2/animation/constraints/tracking/ik_solver.html)
- [Blender Data Transfer modifier](https://docs.blender.org/manual/en/5.0/modeling/modifiers/modify/data_transfer.html)
- [Mesh2Motion](https://github.com/Mesh2Motion/mesh2motion-app) provides CC0 original
  animation examples that may be used as reference, not mandatory template rigs.
