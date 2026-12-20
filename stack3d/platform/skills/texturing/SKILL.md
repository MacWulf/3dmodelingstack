---
name: texturing
description: Assess texture quality, PBR channels and optional high-to-low normal detail.
---

At planning select quality auto, preview (4 steps, 1K), standard (12, 2K), high (25, 2K) or production (25, 4K). Auto uses free memory on the first visible GPU as a heuristic. Report the resolved settings. Higher steps cost more time and do not guarantee improvement. Use finish before rigging for local material overrides, bend subdivision and measured morph fields. Restrict changes to named objects and world-space boxes. Do not remove gloss from the whole atlas.

Check seams, color bleed and mirrored UVs under matched lighting. Retain the baseline texture pass unless an alternative improves the agreed criteria. The detail extra requires dense (an aligned GLB under imports) and a positive measured ray_distance. Only use it on an unrigged UV-mapped target. Tangent warnings are advisory. A normal bake cannot repair geometry.
