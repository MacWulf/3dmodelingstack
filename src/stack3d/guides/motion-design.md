# Anatomy-aware motion design (manual opt-in)

Use `recommend_tools(goal="motion-design", source_file=...)` on a rigged GLB.
This route is intentionally separate from default character generation. It does not
download weights, generate a motion, change the asset or approve a revision.
It is an agent workflow, not a promise of universal text-to-AAA animation.

## Agent chooses the technique; install only when needed

Choose the workflow per requested action, rig/anatomy, available reference,
required contact precision and desired naturalness. The reference/contact route
and learned motion are complementary, not compulsory sequential stages.
For a suitable humanoid, the separately provisioned Kimodo.cpp route is a
candidate for learned gestures or whole-body motion; for other skeletons,
UniMate can be evaluated for natural motion details. Either may be combined with
reviewed key poses or local Blender animation layers when appropriate. Do not
assume that every action needs both models. Check local availability and licenses
first; install/download an optional model or tool only after selecting it for an
actual task, subject to required approval. Do not add optional model weights to
core provisioning.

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
  requires a base and reference action. See upstream instructions. The released
  CUDA inference path has not been validated by Stack3D.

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

A voxel fraction relative to the longest dimension (start at 0.009) is explicitly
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
