---
name: rigging
description: Review skeletons, UniRig skinning and joint deformation.
---

For blender-humanoid, start with an upright, front-facing A-pose. Read the humanoid template. Omit optional examples unless measured. Height and origin are in Blender world coordinates. Override height to exclude tall accessories. Bone starts and ends use fractions of height from the floor origin, +X character left, -Y forward, Z up. Add ordered chains for separated fingers, ears and garment controls. The default 22 joints map to the bundled walk. Extra chains inherit parent motion unless separately animated. Glasses and hair bind rigidly to Head by default. Override rigid by object name. Separate hands, feet and clothing have restricted influence sets to prevent borrowing weights from nearby limbs. Set influences to an object-name map of allowed bone lists to tailor it to the clothing or anatomy. Inspect metrics and bend tests. Adjust landmarks on failure. Never pass an unsupported creature as a fitted humanoid.

For UniRig inspect the predicted skeleton FBX in Blender, check centers, parent chain and left/right axes. Approve only after inspection. For an edited skeleton supply inputs.edited as an imports FBX filename at rig. Inspect weights through bends, especially elbows, wrists, shoulders and knees. For joint checks fill the joint template with measured bone names and axes. Do not equate import success with plausible deformation.

For the bundled walk, a supported two-legged rig may provide a measured bone_map in get_status. Let run_next_step use it only if the result is a candidate for the current asset. Keep the normal preview review; obvious stretching, unweighted vertices or absent motion block approval of an automatic result. Inspect the deformation report and supply a reviewed map to retry. Custom clips still require their own map. Do not copy candidate numbers from another character.

For a separate skinned head, the coherent route can suggest a plane based on the neck chain and a single closed cross-section of the actual mesh. If get_status requests a manual plane, inspect the model; do not invent coordinates. The normal seam and Godot checks still apply.
