---
name: rigging
description: Review skeletons, UniRig skinning and joint deformation.
---

For blender-humanoid, start with an upright, front-facing A-pose. Read the humanoid template. Omit optional examples unless measured. Height and origin are in Blender world coordinates. Override height to exclude tall accessories. Bone starts and ends use fractions of height from the floor origin, +X character left, -Y forward, Z up. Add ordered chains for separated fingers, ears and garment controls. The default 22 joints map to the bundled walk. Extra chains inherit parent motion unless separately animated. Glasses and hair bind rigidly to Head by default. Override rigid by object name. Separate hands, feet and clothing have restricted influence sets to prevent borrowing weights from nearby limbs. Set influences to an object-name map of allowed bone lists to tailor it to the clothing or anatomy. Inspect metrics and bend tests. Adjust landmarks on failure. Never pass an unsupported creature as a fitted humanoid.

For UniRig inspect the predicted skeleton FBX in Blender, check centers, parent chain and left/right axes. Approve only after inspection. For an edited skeleton supply inputs.edited as an imports FBX filename at rig. Inspect weights through bends, especially elbows, wrists, shoulders and knees. For joint checks fill the joint template with measured bone names and axes. Do not equate import success with plausible deformation.
