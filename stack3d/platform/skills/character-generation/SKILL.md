---
name: character-generation
description: Prepare a reference and run local image-to-character generation with PixelArtistry or a registered adapter.
---

For prepare inspect the image and adapt the split template returned by get_status. Pass inputs.split with body.prompt and head.prompt plus measured head.crop in source pixels (x, y, width, height). Preserve camera, silhouette and identity. Inspect body and head_crop, then approve only if framing and coverage work. The coherent route reconstructs the whole body. Supply a revised crop before regeneration when needed. Custom generators skip prepare and consume the original image. Never substitute a CPU draft for final quality.
