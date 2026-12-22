---
name: quality-assurance
description: Review visual evidence, technical reports and successive versions of a 3D asset.
---

For a scored candidate inspect reference and all four views first. Use score_candidate with identity, silhouette, surface and fit as integer scores (0 to 100), specific findings and any blocking defects. Compare against the approved host and requested joins. A defect or any axis below 80 needs revision. Use explore only to compare another variant. The best passing attempt for unchanged upstream inputs is restored on regression. Inspect last_attempt.restored and compare_versions. Use revisit_part for a faulty component, revise for alignment only. Continue until accepted or the retry budget is exhausted. For reports and non-visual stages use review_step.

Match each image to its reference using get_evidence. Read JSON reports and review actual motion when required. Never invent inspection results. Missing evidence is unassessed. Use compare_versions and review_step with approve, revise or stop and specific findings. Do not weaken the brief. If blocked by a failed stage, inspect the local worker log. Never repeat an active GPU job.
