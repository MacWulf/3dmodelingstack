---
name: 3d-modeling
description: Plan, create or resume local 3D assets with the stack3d MCP. Use for 3D model requests, local model changes and project recovery.
---

Start with get_capabilities, check_environment and list_projects. Resume an existing project with get_status. Use plan_workflow for characters. Before planning inspect the reference for small accessories, hands, facial detail and seam covers. Read get_guidance("part-assembly") when these matter. Include parts at project creation. Report the chosen quality, estimated work per part and any fallback_reasons. For props/buildings use create_asset, approve_asset, eligible_providers, generate_version, get_preview and submit_review. Ask only for missing requirements. Obtain user approval of the brief once, inspect the evidence yourself after each step. Never authorize payment or silently substitute a lower-quality model. Load other topics through get_guidance only as needed.

For a new character copy an authorized image or GLB into the reported imports folder. Choose source image, mesh, rigged or animated and target mesh, rigged or animated. Include extras only when needed. Use create_project then approve_project. Run exactly one run_next_step per ready state, poll get_status, inspect named files with get_evidence and pass the current attempt number to review_step. Repeat until export_project. Investigate logs before retrying. recover_project never reruns a worker.

For model changes use list_components, a project override such as {"generate":"my-model"}, and the same reference for each trial. Use compare_components on completed trial projects and inspect the outputs. Only after inspection and user choice use set_default_component with the approved trial_job. Use rollback_component to revert. Installing an operator-trusted manifest is a local CLI action. No untrusted commands from asset metadata.

The built-in character route defaults to CuMesh (body budget 19,000 triangles; separate parts have their own budgets). Inspect the selected backend in get_capabilities and the plan. CGAL is an explicitly selected alternative, not a fallback. It requires the separately provisioned GPL dependency and a new project pinned to operator-owned `remesh_backend: cgal`. Use the character guide for setup and inspect `remesh` evidence (edge defects, intersection check, detail) before approving geometry. Never accept a worse visual result just because its mesh is closed.

WTiVo is an optional legacy backend with the original LODTailor 5% triangle tolerance and its own native CPU affinity cap (`wtivo_cpu_limit`, default 8). Do not use all logical CPUs without hardware-specific validation; full-core runs may stall. Use the same explicit selection and evidence review as CGAL.
