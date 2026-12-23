---
name: secondary-physics
description: Review optional Godot secondary motion for clothing, hair or accessories.
---

For a skirt or loose garment, request the garment part before reconstruction, leaving fitted clothing underneath. Preserve a waist overlap. Use a separate simplified single-surface proxy for the simulation. Pin the waist to reviewed joint anchors, select free hem vertices and attach collision spheres to the thighs. Hide the original garment when displaying its simulated version. Keep fitted base clothing intact. A spring chain cannot validate cloth contact.

Use the cloth extra for Blender review. Select distinct animated garment and collider meshes, set the upper pin band as a height fraction and the contact gap in scene units. The resulting cloth_scene is editable. Replay from the first frame to compute the simulation. The simulation report compares pin and hem positions against the skinned control. Check collisions visually. The GLB keeps the skeletal animation.

For Godot after base animation approval read get_guidance topic secondary-physics-guide. Only use an isolated trusted Godot review scene prepared for the approved GLB and registered in settings. Supply inputs.scene as its configured ID and hz 60 or 120. Compare synchronized on/off playback, clipping and settling. Report simulation separately. Do not promise physics embedded in the GLB.
