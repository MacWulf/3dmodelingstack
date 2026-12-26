# Runtime architecture

The installable package is in `src/stack3d`. The server and CLI share local configuration. Only the local operator can provision backends and register executable commands. Model weights, credentials and workspaces live outside the distribution.

| Area | Responsibility |
| --- | --- |
| `server.py`, `platform/api.py` | Register general asset and character MCP tools with their side-effect annotations |
| `platform/cli.py`, `platform/catalog.py` | Inspect the host, register components and pin defaults |
| `platform/capabilities.py`, `platform/requirements.py` | Read-only registry discovery and typed, versioned project acceptance contract |
| `quality/requirements.py` | Measure requested final-asset constraints; shared approval/export gate |
| `platform/planning.py` | Resolve requested stages, prerequisites, overrides and review criteria |
| `platform/flow.py`, `platform/evidence.py` | Persist project transitions and validate approved evidence |
| `platform/dispatch.py`, `platform/worker.py` | Start a worker, acquire locks, run one attempt and record outputs |
| `platform/stages.py` | Map built-in stage names to explicit handlers |
| `orchestrator.py`, `providers.py` | Manage general asset versions, eligibility and scoring |
| `storage.py` | Read and atomically replace checkpoints, fingerprint configuration and check GLB headers |
| `engines/`, `adapters/`, `quality/` | Run Blender, Godot, model integrations and evidence checks in their intended environments |
| `resources/`, `guides/`, `platform/skills/` | Ship model pins, motion data, templates and offline instructions |
| `diagnostics/`, `launchers/` | Provide installed self-checks and host launch scripts |

## Agent-facing contract

The MCP tool list is the executable API. `describe_capabilities` projects the same component and planning registries into a discoverable catalog; it neither installs nor executes anything. Optional `requirements` are normalized once, pinned with the project plan, and measured on the final GLB by the existing verifier. Manual review, queue completion and export use the same gate. A missing or failed measurement cannot be waived. Free-form briefs and independently selected registered adapters remain supported; no second workflow engine or duplicated catalog is introduced.

## Native Windows background visibility

All unattended runtime executable launches share the process policy in `process.py`: leaf probes have no console, and backend process trees inherit a hidden console so native child commands cannot flash a new visible window by default. Windows Task Scheduler still starts the queue and worker via pythonw. Headless Blender and Godot retain their normal arguments and logs. Standalone adapters load only the lightweight process policy without mixing external Python environments; the private CGAL/Comfy node receives the same file. User-opened previews and explicitly interactive tools are unaffected.

## Execution and recovery

Character projects keep a plan, component fingerprints and numbered attempts in `workspace/projects`. A project lock serializes changes. A worker lock tracks liveness and a workspace compute lock limits heavy work. A worker runs one stage, records hashes and returns control for review. Reconciliation can mark an abandoned attempt failed and clean up its Windows task. It never retries generation automatically.

General asset jobs use `workspace/jobs`, a process-local writer lock, a usage ledger and version scores. Operate a single writer per workspace. The two workflows have different persisted formats and approval semantics. They share storage helpers and Blender services. Existing job files need no conversion. An unfinished character project requires its original pinned runtime.

## Integration boundaries

Use [component manifests](components.md) for external adapters. A trusted local command runs with the operator's privileges. Keep paid services disabled. The [remote provider workflow](remote-mcp.md) separates authenticated reads, staged operations, credit authorization and one-time submission. Treat an uncertain response as pending reconciliation.

Tests live in `tests/`. Only the two procedural Blender inputs used by the installed self-test ship in `diagnostics/`. See [verification](verification.md) for release checks.
