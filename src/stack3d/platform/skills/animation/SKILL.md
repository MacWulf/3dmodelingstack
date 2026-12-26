---
name: animation
description: Apply and review character animation or validate contact windows.
---

For video use recommend_tools(goal="motion-capture", source_file="take.mp4") and get_guidance("motion-capture-guide"). Choose motion_capture tracks from the visible anatomy and reviewed target controls. Use V2 for prepared animal rigs and MediaPipe for human body, fingers, head or expressions. Confirm rights and dependencies first. Inspect missing frames and reimport the single clip before acceptance.

Use inputs.bone_map.map from exact rig bone names to the motion clip channels. The included Quaternius CC0 walk is an in-place sample. For a different clip provide the full inputs.motion object with fps and frames, rotations per channel. For facial motion supply inputs.expressions as an array of tracks like {"object":"head","name":"Blink_L","keys":[[0,0],[4,1],[7,0]]} for an existing shape key. Use increasing frames within the clip. Review deformation.json for weight gaps and edge stretch above 2x in the exported animation. Endpoint distance is relevant only to intended loops. Inspect playback, feet, hip travel and clip timing. Supply measured contacts using the contacts template. For split use a measured plane point and normal pointing toward the head in Blender world coordinates. Inspect seam.json, color, weights and motion.

For nonhumanoid or other custom motion, use recommend_tools(goal="motion-design", source_file=...) and get_guidance("motion-design-guide"). Do not reuse the humanoid sample. Review anatomy, source motion, key poses and contacts; only bake a motion that reproduces the intended action.

For humanoids use the ARDY-SOMA route in motion-design-guide first; select Kimodo.cpp only when needed. For nonhuman full-body motion choose reviewed reference/key poses or a validated MoCapAnything V2 candidate; UniMate may supply local details. Select extras=["ground"] only with reviewed support semantics and inspect its reimport and visual evidence. Compare swing timing to actual source contacts. For a known source cadence or hands above neck height, read the source_fps and plane.radius instructions in motion-design-guide. Install optional models only when selected.
