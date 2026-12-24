---
name: character-generation
description: Prepare a reference and run local image-to-character generation with PixelArtistry or a registered adapter.
---

For a true low-poly character, use recommend_tools(goal="low-poly", source_file=...) and get_guidance("low-poly-guide") instead of reducing a dense character to a tiny budget. MeshAxiom is optional; reuse local weights if available, otherwise ask before provisioning. Review geometry before texture and rigging.

For requested parts get_guidance("part-assembly") first. The body-only template at prepare leaves each detail for its own isolation pass. Check that overlays were removed and anatomical placeholders preserved. Registered generators receive the original reference for the body, then isolated references for parts. Verify the same camera and axes across engines.

For a coherent prepare inspect the image and adapt the split template returned by get_status. Pass inputs.split with body.prompt and head.prompt plus measured head.crop in source pixels (x, y, width, height). Preserve camera, silhouette and identity. Inspect body and head_crop, then approve only if framing and coverage work. The coherent route reconstructs the whole body. Supply a revised crop before regeneration when needed. Custom generators skip prepare and consume the original image. Never substitute a CPU draft for final quality.
