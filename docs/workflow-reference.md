# Stack3D workflow and developer reference

[Back to the project overview](../README.md). Start with the [installation guide](installation.md) for a new setup.

## Developer packaging

The installer creates a versioned runtime with bundled skills, a standalone stdio MCP server and a machine-local plugin ZIP. Normal operation does not require the repository checkout. GPU models are set up separately.

To build a portable installer ZIP and checksum, install Python 3.11+ and the Python `build` package, then run `python scripts/package.py` from the checkout. The installer commands also work from an extracted source archive. The packaged launcher can run from a dedicated user-writable installation directory.

## Independent parts

Give a local agent the image and a request like Ă˘â‚¬Ĺ›Keep the same camera. Rebuild my character with the glasses separate, preserve both sleeves and replace the hands inside the cuffs. Check the fit and the walk.Ă˘â‚¬ĹĄ The agent can read [the packaged procedure](../src/stack3d/platform/skills/part-assembly/SKILL.md) with get_guidance("part-assembly"). The method follows [PixelArtistry Split Character](https://github.com/pixelartistry/PixelArtistry-Split-Character) and extends its crop and reconstruction workflow with separate hand and glasses recipes, measured placement and selective retries.

~~~json
{"source":"image","target":"animated","parts":["glasses","hand"],"quality":"high","extras":["finish"]}
~~~

Pass the same options to plan_workflow and create_project. For a registered local hand generator, add `"overrides":{"part:hand":"my-model"}`. The built-in image path isolates one named crop per pass, reconstructs it separately, fits each piece and then rigs the assembly. A mesh project can use GLBs from imports without a generation runtime. The Blender template assumes an upright A-pose. Landmark choices, expression fields and visual scores require inspection by the agent. The server checks numbers, transforms, overlaps, provenance and retry limits. For Blender cloth add the garment part and cloth extra. This produces a separate editable scene and a comparison with the skinned control. Runtime physics in Godot requires a configured scene.

## Character projects

1. Call get_capabilities, check_environment and plan_workflow. Existing projects are discoverable via list_projects.
2. Place an authorized image or GLB in the reported imports directory. Call create_project with a brief, source_file, source (image, mesh, rigged, animated) and target (mesh, rigged, animated). Request extras explicitly. Use [local component overrides](components.md) to trial a different model.
3. If the draft matches the authorized request, call approve_project without asking twice. Use the durable queue for continuous work. Only for manual execution use run_next_step and poll get_status. Each step reports the required inputs, available templates, expected checks, attempt number and evidence. Use get_guidance for the installed instructions.
4. Inspect the evidence with get_evidence. Call review_step with approve, revise or stop and real findings. A rejected generation can be repaired with repair_asset. An interrupted worker can be marked failed with recover_project. Successful evidence stays intact.
5. The queue exports after verification review. For manual execution call export_project. Present playback to the user for final visual acceptance. The return value identifies deliverables on disk. Optional Godot physics belongs to the project scene.

The coherent route uses PixelArtistry, TRELLIS.2, UltraTex and Blender retargeting. Automatic planning uses UniRig when available and a reviewable Blender biped template when prerequisites are missing. Explicit choices stay pinned. The split extra separates a weighted head and runs the native Godot motion comparison. The native Windows GPU setup is separate from the core installer. See the [character guide](../src/stack3d/guides/character.md) for runtime prerequisites and test limits. CPU drafts, SkinTokens and PartCrafter are advanced manual routes. Public plugin distribution and an empty-machine Windows installation have not been verified.

## Original general asset API

A local, single-operator, zero-paid-API foundation for AI-assisted game asset production. ChatGPT/Codex owns creative decisions; the MCP server checkpoints the workflow and runs tools. The following commands describe the original static and import workflow.

### Developer install

Python 3.11+, Blender 4.x on PATH. Godot 4.x is optional for the engine-import check.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -e .
python -m stack3d.server
```

Connect a stdio-capable MCP client (e.g. Codex) to the Python executable from that environment:

```toml
[mcp_servers.asset_orchestrator]
command = "C:/path/to/3dmodelingstack/.venv/Scripts/python.exe"
args = ["-m", "stack3d.server"]
env = { ASSET_WORKSPACE = "C:/path/to/asset-workspace" }
```

Set `ASSET_WORKSPACE` to an absolute path. One server process per workspace. Store source images/GLBs in its `imports/` folder. This is a local stdio server, not a publicly hosted MCP service. A remote ChatGPT client would need a supported connection mechanism; it is not configured by this repository.

## Workflow

1. Discuss requirements. `create_asset` records a brief, model kind, reference images, visual criteria, threshold, max versions, optional technical metric bounds and LOD ratios. User approves the brief; call `approve_asset`.
2. `eligible_providers` ranks local adapters by capability, VRAM, previous success/quality/time and budget. `generate_version` can run an operator-configured local adapter or import a GLB already in the workspace. Imported assets may record origin and license.
3. Blender imports, reports geometry, optionally merges duplicate vertices on unrigged meshes, packs assets, saves .blend, exports GLB, creates requested static LODs, renders four directions and reimports the GLB and LODs.
4. Client uses `get_reference` and `get_preview` to actually inspect images. Optional `verify_godot_import` runs native Godot import and mesh scene instantiation. It does not test frame rate or game semantics.
5. `submit_review` records findings and per-criterion scores. Exceeding every visual threshold and selected technical checks completes the job. Otherwise call `repair_asset_version` for static geometry/texture corrections or `generate_version` when regeneration is needed, with correction notes; the best prior version is retained. Two consecutive non-improvements or the version budget stops the run. `asset_status` reads checkpoints; `recover_interrupted` marks interrupted work without blindly replaying it.

No paid AI API is called. Remote Studio credit-consuming operations require local one-use free-credit approval except supported Meshy standard-geometry operations covered by an optional locally approved bounded allowance and live-price verification. The connected AI client must remain active to inspect images and issue the next tools. The server does not hallucinate scores or issue LLM requests.

For static mesh repair and reduction without a new generation, see the [repair and quality loop](repair-workflow.md).

## Generators

- **TRELLIS.2 INT8 (recommended local image-to-3D)**: setup script downloads the official native ComfyUI runtime and public model files, verifies real CUDA inference and a textured PBR GLB, and registers the local provider only on success. Run `git pull` then `python scripts/install_local_model.py` on your NVIDIA PC. See [local setup and limitations](local-model.md). Use a local trial to check inference on the target GPU.
- **TripoSR (local, image-to-3D)**: explicit adapter for an existing upstream CLI and locally downloaded weights. Install upstream yourself in a compatible Python/CUDA environment and install this package in the same environment. Copy `examples/providers.example.json` into the workspace as `providers.json` and update absolute paths. It uses a single, pre-cleaned foreground reference image and writes vertex-color GLB; texture baking is not implemented.
- **Other local AI or Blender generators**: configure a trusted command with `{brief}` and `{output}` placeholders. It must read the supplied brief and produce GLB at the output path. The configuration is operator-controlled; commands are not sandboxed and must not invoke paid or network services.
- **Meshy / Tripo Studio remote MCP**: OAuth integration, live tool discovery, allowlisted read tools, staged one-time free-credit approval, remote task evidence and GLB download/import. No paid developer API calls. Free remote access is subject to live account eligibility; see [remote MCP setup and credit/privacy rules](remote-mcp.md).

## MCP tool safety annotations

All published tools declare the four MCP tool annotations explicitly. They describe the effects of the actual handler, not just its name. In particular:

- Pure inspections of local state and evidence are read-only; a provider's read operation can still refresh cached OAuth credentials, so authenticated provider discovery/read are marked as potentially destructive and open-world because refresh replaces the stored token.
- `get_status` and `list_projects` can reconcile an abandoned worker and remove its associated scheduler task. They are state-changing, potentially destructive, and idempotent reconciliation operations; they never replay generation.
- Starting a character step or repair can reconcile interrupted workers before validating the request. Both operations are potentially destructive. Creating drafts and staged operation records is additive; approval, review, rollback and changing existing selections are state changes that can replace decisions. Non-idempotent tools should not be automatically repeated.
- Remote provider submissions and downloads are open-world. Local component execution is treated as local under the operator-owned no-network adapter contract; the annotations do not sandbox configured external executables or replace approval and credit checks.

The offline MCP contract test enumerates the real advertised tools, verifies all four boolean hints, and sends a valid or intentionally rejected request to every tool over an in-memory MCP client/server transport. Its controlled provider, renderer and Godot fixtures are not a live service or GPU test. The existing native and workflow tests remain necessary.

## Verification

See the [verification guide](verification.md) for developer tests and release checks.

## General asset API scope

The static workflow supports persistent workflow, provider adapter interface, local generator wrapper, imports, version history, visual evidence transport, optional technical limits, Blender processing/export and native engine smoke. Static mesh reconstruction and base color/metallic-roughness rebaking are implemented as reviewable repair candidates. Automatic creative sculpt/animation-ready retopology, general-purpose PBR baking, rig creation, animation synthesis, collision generation and engine performance testing are **not implemented**. Existing material/UV/rig/animation data are imported/exported rather than invented. The architecture leaves these as separate future adapters. See [architecture](architecture.md).

## Continuous execution

Use this route for approved projects created with `create_project`. The separate static asset and remote provider APIs are outside the queue. Each queue is local to one workspace. Project stages and adapter versions stay pinned. Editing a queue cannot add an unplanned character part to an approved brief.

### Keep eligible work moving

Use only checks relevant to the brief. New queue tasks automatically complete
successful built-in, report-only operations. This includes GLB verification
(with required Godot preservation if split), a joint result of `keep` and
contact measurements within supplied limits. The done event and attempt carry
`automatic_report`. Normal-map lighting advisories stay visible for final
review. Unmeasured optional properties remain unassessed. Technical export
does not record user acceptance. Manual runs and older saved tasks retain
their existing review gates.

To request an extra gate on a queued check before dispatch, use
`queue_update(name="build", task="<job>:<index>", changes={"require_review":true})`.
A raised verification error still fails the task. Uncertain joint or contact
results and asset changes still require agent inspection. Continue unrelated
projects and independent parts while a review is pending.

When a queued task shows `waiting_inputs`, supply its complete input object
through `queue_update` with `changes={"inputs":{...}}`. A running queue picks
it up automatically. No attempt has been consumed and no retry is needed.
Do not pause the entire queue to resolve one task.

### Start and observe

1. After brief approval, call `approve_project`. Use `queue_create({"name":"build"})` once. It starts paused.
2. Call `queue_plan({"name":"build","job":"<project UUID>","inputs":{"0":{"file":"hand.glb"}}})` for a project whose first step imports a hand. Omit inputs for steps without parameters. The tool appends unapproved indices plus final export. IDs use `<project UUID>:<index>`. Add other projects the same way.
3. Call `queue_resume({"name":"build"})`. Inspect `queue_status` for task states, blockers, attempt numbers, scheduler and worker heartbeats. Use `queue_history` for the event log. Pass the snapshot cursor to `queue_wait` and advance to each returned cursor. Each call returns at most 100 events or times out after 0Ă˘â‚¬â€ś60 seconds. Process all events. An empty batch means the wait expired.
4. For a review, use `get_evidence` with the specific job and attempt. Inspect required views or playback, then use `review_step` or `score_candidate`. One project has one writer. If another part is running, submit the decision after that worker finishes. Other projects may run concurrently. Approval unlocks eligible successors. Export rechecks approved evidence automatically. A rejected or failed attempt requires inspection and explicit `queue_retry` within the project budget. Pausing or stopping admission does not stop reconciliation of existing review decisions.
5. The host agent must be connected to make visual decisions. MCP cannot wake a closed chat. The scheduler keeps working independently and saves review events. Reopening the MCP server restarts dispatch for running queues. Use `queue_resume` after a scheduler failure in an open session. Interrupted reservations fail closed. Retry creates a fresh attempt and retains the old directory.

### Edit without interrupting active work

Use `queue_add` or `queue_insert` with an item like the following. Use `queue_add_batch` with an items array for an atomic edit.

~~~json
{"id":"head","job":"<project UUID>","index":2,"inputs":{},"priority":5,
 "depends":["camera-check"],"resources":{"cpu":4,"ram_mib":4096,"gpu":1,"vram_mib":8192},
 "timeout_seconds":3600}
~~~

The example assumes an existing camera-check task. Explicit dependencies must reference IDs in the same queue. Cycles, missing IDs and simultaneous ownership by multiple queues are rejected. The pinned project also enforces upstream approvals. Separate parts may run out of order after the base is approved. Assembly waits for every required part. Higher priority wins. Ties use queue creation order then list order. Positions and project indices are zero-based.

Use `queue_move` to reorder, `queue_update` to replace individual fields (including the entire inputs object), and `queue_remove` to delete an inactive task after resolving dependants. Use `queue_clear` to clear waiting and paused tasks. All operations take name, and individual controls take task ID as task.

| Control | Effect |
|---|---|
| queue_pause / queue_resume | Suspend new admissions or resume. Optional task targets one waiting item. |
| queue_stop | Mark stopped and let active attempts drain. Resume explicitly. |
| queue_cancel | Cancel one pending task or terminate its owned worker and descendants. |
| queue_abort | Stop admission and request cancellation of all owned active attempts in this queue. |
| queue_retry | Requeue a failed or cancelled task. A stopped project needs a new plan. |

Cancellation is asynchronous. Wait for the terminal state. A worker that finishes first keeps its review. Pause and stop preserve pending work. Neither freezes a running generator mid-inference.

### Runtime limits

SQLite WAL stores the workspace snapshot and event log. An OS lock selects one scheduler. A persisted claim token links each dispatch to its project attempt. Worker locks and process creation times protect recovery and cancellation. The scheduler checks project state about every 400 ms and the MCP wait checks the local event log every 150 ms. No scheduled client status polling is required.

CPU and memory values are admission reservations, not hardware enforcement. Defaults are one logical CPU and 512 MiB RAM. Set realistic estimates for heavy adapters. Known GPU routes and adapter VRAM minima reserve one exclusive GPU slot. This version targets a single NVIDIA GPU per workspace. Manual project workers take an exclusive compute lock. Separate installations do not share reservations. A zero task timeout adds no queue deadline. Backend and OS timeouts still apply. Keep workspace data local and trusted. Drain workers before upgrading.
For PixelArtistry generate and part stages, `run_next_step` and queued task inputs accept optional input keys triangle_budget and max_triangle_budget. The first is a per-component nominal target; the latter is a CuMesh-only recovery ceiling. An explicit target alone is fixed. Defaults and selected budgets are recorded in the status, attempt and remesh evidence. See the character guide for bounded measured retry thresholds.


### Scoped component repairs and re-imports

Reject the exact part attempt with `review_step(..., decision="revise")` before repairing. For a manually managed project use `repair_asset(job, options)`; for an active queue use `queue_repair(name, task, attempt, options)` (or pre-plan a bounded `repairs` list with `queue_update`). Do not start a parallel manual worker for a queued project. The queue retains the same task and downstream dependencies, and a rejected repair can be retried from the immutable rejected original. The queue pins that source separately from the latest authorization attempt, so a failed repair can be retried without regenerating the source. Scope checks compare oriented faces, material/texture bindings, UVs, colors and corner normals outside the edit. The actual GLB bytes are also checked for outside tangent vectors, handedness and texture sampler/UV bindings; internal Blender patches preserve the original outside tangent basis and sampler declarations rather than dropping them. Unknown rendering extensions, custom attributes, unsupported material graphs and ambiguous tangent frames fail closed. Oriented triangle correspondence uses bounded numerical tolerances for geometry, UVs, colors and effective normals rather than rounded hash equality; ambiguous matches and reversed winding are refused independently of authored shading normals. Degenerate or numerically unprovable triangles outside the requested scope are rejected before patching; expand the scope to include the defect or regenerate, never silently delete untouched geometry. Missing normals are compared as effective flat normals. Mixed explicit/implicit tangent primitives retain their original outside accessor presence, splitting only output index groups when needed. Existing zero tangents are reported as visual-review advisories, not repaired or approved automatically.

Options for a static part:
- `method`: `patch` (local removal, smoothing or color change) or `import` (an edited replacement GLB in the workspace imports folder).
- `bounds`: two world-space `[x,y,z]` corners identifying the edit. `joins`: one or more measured attachment landmarks outside the bounds; `tolerance`: positive world-space distance, at most 0.01.
- For `patch`, specify `remove`, `smooth` (0Ă˘â‚¬â€ś20 iterations), or `color` (linear RGB floats in [0,1]). For `import`, specify only `file` and the bounds/joins/tolerance.

Repairs use the rejected original's selected triangle budget. They fail closed on changed unrelated triangles, UVs or materials, displaced attachments, a non-static part, invalid topology or a missing imported asset. They produce an auditable separate attempt with the original digest, patch report and four renders. A rejected candidate is never assembled. Record explicit geometry and texture findings for front, side, back and three-quarter views, joins and unverified regions before approval. The operation does not guarantee every possible defect can be repaired; a new generation or a separately edited part may be needed. Whole-body repair is a different API and has different options.

### Multi-view references

Set `views` in the input of an individual generate or part step (including queued input). Its `images` object maps `front`, `side`, `back`, and `threequarter` to `{file, origin, landmarks}`. `file` is a PNG in imports; `origin` is `observed` or `inferred`; landmark coordinates are normalized image coordinates in [0,1]. Supply matching observed square images (max 4096 pixels), upright orthographic framing and common labeled landmarks. Inferred proposals can be resampled to the observed front resolution; the original and normalized dimensions and hashes are retained. Front is required and must be observed. Mark occluded details and do not treat inferred views as ground truth. Optional `infer_from` can supply missing views from a rejected aligned attempt of that exact stage.

`strategy: auto` uses synthesis only with an explicitly multiview-capable registered adapter; otherwise references support visual comparison only. `strategy: synthesis` requires that adapter and at least two views. The built-in PixelArtistry/TRELLIS.2 single-image route does not magically become a native multi-view generator. `strategy: review` is valid for comparing any supported generator's renders. `reason` is required. Review the `reference_set` and `view_report` evidence. Silhouette IoU and pixel error are measured only on suitable alpha masks and do not replace visual assessment or prove occluded geometry. Approve only after inspecting all four renders and separately recording findings as above. The same references and original digest are carried into a targeted repair.

## Explicit final-asset requirements (optional, schema version 1)

Use `describe_capabilities()` to discover registered components, supported stages,
baseline inputs per component, availability and the JSON schema. A concrete
plan resolves additional context-dependent inputs and dependencies. Filter by `stage` or
`component` when needed. The agent still selects tools for the goal; this is
not an automatic planner or installer. Pass the same optional `requirements`
to `recommend_tools`, `plan_components`, `plan_workflow` and `create_project`.
For example, for an animated symmetric character:

```json
{
  "schema_version": 1,
  "max_triangles": 70000,
  "texture": {"required_maps": ["base_color"], "min_size_px": 1024, "max_size_px": 2048},
  "symmetry": {"axis": "X", "plane_offset": 0.0, "max_distance_ratio": 0.005, "min_coverage": 0.98},
  "rig": {"required": true},
  "animation": {"required_clips": ["Walk", "Idle"]}
}
```

- The triangle maximum is the **total delivered active-scene** count including
  mesh instances (triangle lists, strips and fans), not a component budget. Set individual body/part generation
  budgets separately, according to importance. The contract does not simplify
  a mesh automatically.
- Texture requirements apply to every used material binding, including rigid
  accessories. Actual embedded image dimensions and UV bindings are checked.
  Omit this requirement for intentional mixed solid/textured materials unless
  all are expected to have these maps.
- Symmetry measures reflected base/rest surface coverage, using 50,000
  deterministic area samples and a nearest-surface query. The plane uses Blender
  world coordinates (X is left/right for an upright front-facing asset);
  tolerance is a ratio of bounding-box diagonal. Zero-area triangles are excluded
  from sampled surface and reported separately; they still count in the delivered
  triangle budget. An asset without a nondegenerate surface cannot pass. This is approximate geometric
  symmetry, not identical topology, symmetric weights, textures or animation.
  It does not mirror a model automatically.
- Rig checks active skin joints, explicit inverse bind matrices (when supplied) and normalized weights. Animation checks actual active-scene
  channels, positive time spans and requested exact clip names. `animation.required: false`
  disables the check and cannot be combined with mandatory clip names. Neither certifies
  anatomical quality or lifelike motion.
- Check `get_status` and the existing `verify` evidence; only a complete
  passing measurement bound to the approved requirement and delivered asset
  allows review/queue approval and export. A failure or unverified requirement
  is never waived by an agent's visual approval. Correct the asset using the
  supported tools and start a new draft from the corrected input if necessary,
  retaining the same requirements; changing the contract requires a new draft.
- Existing projects without requirements behave as before. Unsupported,
  subjective or novel goals stay in the brief, with explicit visual review.
  Use registered local adapters or reviewed imports for capabilities that are
  not built in; do not inject executable commands into MCP arguments.
