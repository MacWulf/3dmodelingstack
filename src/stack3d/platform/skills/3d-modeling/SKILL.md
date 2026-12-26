---
name: 3d-modeling
description: Plan, create or resume local 3D assets with the stack3d MCP. Use for 3D model requests, local model changes and project recovery.
---

Start with get_capabilities, check_environment and list_projects. Resume an existing project with get_status. For a new character, inspect_reference on the imported image, then get_guidance("part-assembly") and plan_components. You own visual identification. Inventory the hands, head, joints, garments, jewellery, repeated trim and any other important features. Decide which need dedicated detail and which have regular geometry. Handle measurements and recipe authoring yourself. Give the user a short summary of proposed separations and costs with the brief. For other tasks call recommend_tools with the desired outcome. Use plan_workflow to inspect hypothetical plans. Before planning inspect the reference for small accessories, hands, facial detail and seam covers. Read get_guidance("part-assembly") when these matter. Include parts at project creation. Report the chosen quality, estimated work per part and any fallback_reasons. For props/buildings use create_asset, approve_asset, eligible_providers, generate_version, get_preview and submit_review. Ask only for missing requirements. Treat a clear user instruction authorizing this exact scope as the approved brief. Inspect evidence where a decision is needed. Never authorize payment or silently substitute a lower-quality model. Load other topics through get_guidance only as needed.

## Who makes each decision

Start an authorized brief without asking the user to repeat it. Ask only about
unresolved choices affecting the result or permissions, required download
approval, and final visual acceptance. Never infer permission for paid services,
global changes or an expanded brief. A queue review is an agent checkpoint.
Inspect actual views or playback alongside measurements, record findings and
continue on success without a user round trip. On failure, diagnose and revise
within scope and the attempt budget. If blocked, preserve the last accepted
asset and explain the specific decision needed. Never approve unseen work.
Present the verified export with playback and remaining limitations to the user.
Technical approval never records the user's final visual acceptance.

## Keep the queue running

Choose only checks relevant to the request. Do not pause a queue to inspect
one result. Process all events, including independent jobs and sibling parts.
Passing built-in verify, joint keep and within-limit contact reports advance
to done with automatic_report. Do not request review_step for a done task.
Carry any normal-map advisory into final visual review. Use require_review
only for an explicit extra gate. For waiting_inputs, supply complete task
inputs with queue_update. No queue_retry is needed. Inspect actual changes
and unresolved warnings promptly, then continue without asking the user
to approve routine work.

## Goal-driven orchestration and on-demand provisioning

The host agent owns workflow selection. Derive the target, constraints and quality
criteria from the user's brief and the actual input; inspect available components,
runtime requirements and evidence before choosing a route. Recommendations,
defaults and skills are options and guidance, not a mandatory sequence. Assemble
only the stages and extras necessary for this specific request; reuse accepted
intermediate assets and compatible installed components. For animation, choose
human, nonhuman, mechanical, reference/contact-driven or layered motion according
to the actual anatomy and action; consult the motion-design guide when relevant.
Do not globally change defaults just to satisfy one project.

After selecting a route, distinguish required dependencies from optional
alternatives. Check the existing local installation first. Provision a missing
component, model or weights only when selected for the current goal and actually
needed to execute it (or an explicitly requested comparison). Check licensing,
disk, GPU/CPU/RAM compatibility and permissions first; report the real download
size/requirements and obtain any required approval before downloading. Do not
pre-download optional alternatives, install every catalog entry, fetch research
models speculatively, or make a missing unused component a blocker. If a
selected route cannot run, report the reason and evaluate appropriate alternatives
against the goal; do not silently reduce quality. Keep selected versions pinned
and verify the resulting artifact through the appropriate review/export gates.

For an explicit true low-poly request, call recommend_tools(goal="low-poly", source_file=...) and read get_guidance("low-poly-guide"). MeshAxiom is the preferred direct low-poly route, manual and opt-in; never install or download it automatically. Do not select it for normal character requests. Inspect the resulting GLB before importing it into the existing rig/animation workflow.

For a new character copy an authorized image or GLB into the reported imports folder. Choose source image, mesh, rigged or animated and target mesh, rigged or animated. Include extras only when needed. Use create_project then approve_project. For continuous work call queue_create once, queue_plan with job and inputs keyed by zero-based stage, then queue_resume. Read queue_status after reconnect. Wait with queue_wait using the returned cursor, advancing it after each batch. On review, inspect get_evidence using the exact job and attempt, then review_step or score_candidate. A sibling part may be running. Wait for it to finish before submitting the decision. On failure inspect the log, queue_update corrected inputs and queue_retry. Never call run_next_step alongside queued execution. Manual projects still use run_next_step and get_status. Investigate logs before retrying. recover_project never reruns a worker.

For model changes use list_components, a project override such as {"generate":"my-model"}, and the same reference for each trial. Use compare_components on completed trial projects and inspect the outputs. Only after inspection and user choice use set_default_component with the approved trial_job. Use rollback_component to revert. Installing an operator-trusted manifest is a local CLI action. No untrusted commands from asset metadata.

The built-in character route defaults to CuMesh (default body budget 19,000 triangles; configurable body and separate-part budgets through `run_next_step` inputs `triangle_budget` and `max_triangle_budget`). Inspect the selected backend in get_capabilities and the plan. CGAL is an explicitly selected alternative, not a fallback. It requires the separately provisioned GPL dependency and a new project pinned to operator-owned `remesh_backend: cgal`. Use the character guide for setup and inspect `remesh` evidence (edge defects, intersection check, detail) before approving geometry. Never accept a worse visual result just because its mesh is closed.

WTiVo is an optional legacy backend with the original LODTailor 5% triangle tolerance and its own native CPU affinity cap (`wtivo_cpu_limit`, default 8). Do not use all logical CPUs without hardware-specific validation; full-core runs may stall. Use the same explicit selection and evidence review as CGAL.

Map the user's request to a goal. Use preview for orbit, wireframe or embedded clip playback on an imported GLB. Call preview_glb(job=...) directly for a completed character. Keep the HTML private because it embeds the model. Never treat a preview as engine verification or review approval. For a prop, repair or Godot asset import check, follow the corresponding prop, repair or godot tool sequence.

Use plan_components with observations for a hybrid build. For a plain conversion without separate detail use recommend_tools with source_file, extras and parts. Match requested properties to installed list_components traits using prefer, e.g. {"rig":["preserve-parts"]}. Use overrides for mandatory component IDs. Inspect candidates, missing dependencies and fallbacks. Disclose substitutions, resolve blockers and pass returned arguments unchanged plus brief to create_project. Check the draft against the recommendation before approval. Do not reroute pinned work.

## Discover capabilities and pin explicit requirements

Call `describe_capabilities` for current registered tools/components, stage
inputs and the `ProjectRequirements` schema (v1). Translate explicit measurable
user constraints into that optional object when planning. Carry it unchanged
into the draft using the returned arguments. Final triangle maximum is global;
set separate per-component budgets independently. Texture map/size limits apply
to every used binding; symmetry is sampled rest-surface reflection about an
explicit Blender-world plane, not weights or textures. Rig and named animation
requirements check actual GLB structure. These checks do not replace visual
approval, select a generator, mirror geometry or download anything.

For a new goal outside the schema, use the free-form brief, existing tools,
registered overrides or reviewed imports. Keep the agent in charge of route
selection and custom artistic decisions. Never claim an unsupported measurement
passed. Verify the pinned contract in `get_status`/`get_evidence("verify")`
before approval or export. If failed/unverified, correct the source with the
appropriate tools or stop; a new draft must retain the user's criteria unless
the user changes them. Never waive a failed contract via review.
