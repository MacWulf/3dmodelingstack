---
name: mesh-refinement
description: Inspect and repair generated unrigged geometry using the local stack.
---

Compare silhouette, holes, disconnected parts, intersections and details in front, back, side and threequarter images. If mesh repair is appropriate, mark generate as revise with focused notes, then use repair_asset with method solid_remesh, voxel_remesh or decimate and an explicit triangle budget. Review the new attempt against the rejected one. Avoid reconstruction on skinned assets. For a wrong reference or major shape failure restart from corrected inputs.
