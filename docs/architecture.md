# Architecture and approved workflow

## Installed character path (0.5)

The local CLI and the stdio MCP server share stack3d/platform. The catalog resolves trusted manifests and legacy providers by capability. The planner stores a version, settings digest and selected adapter fingerprints per project. Acceptance and attempt histories are atomic JSON checkpoints. A per-project OS lock serializes changes. One background worker per active project waits for a workspace compute lock, runs an isolated step, hashes results and exits. Recovery requires an abandoned worker lock and never replays requests. get_status reads snapshots without waiting for generation. The skills and baseline resources travel inside the wheel.

The verifier, stored evidence and operator-controlled adapter boundary are shared by all character routes. An adapter is trusted code, not a sandbox. See [component contracts](components.md) and [installation](installation.md). The original orchestrator below remains available for generic assets and existing jobs.

## General assets

## Decisions
- Zero paid API spend; reuse-first, provider independent.
- Deterministic checks are preferred and mandatory only where dependable and applicable. Nonempty geometry and finite coordinates are fundamental; other numeric limits must be set in the approved brief.
- Human approves requirements, then connected AI client performs iterative work autonomously until pass, budget exhausted, or two consecutive non-improvements. Provider unavailability remains an explicit blocker.
- The client interprets brief, evaluates visual evidence, proposes corrections. Server executes repeatable tools, keeps evidence/state and selects eligible adapters. No separate LLM API.
- Persistent, independently retained revisions; technically valid versions preferred over visually higher-scored invalid revisions.
- Model kind is explicit and drives provider eligibility. Detailed tasks are model-specific.

## Components
```
ChatGPT/Codex + modeling instructions
        | stdio MCP
stack3d/server.py -> stack3d/orchestrator.py (state + decisions)
                          |              |           |
                    providers.py    blender.py   godot.py
                      |             worker.py    import check
                 local CLI / GLB          |
                                   .blend, GLB, previews, metrics
                          |
                workspace/jobs/<uuid>/vNNN/
```

States: draft -> ready -> processing -> review -> complete or revise -> processing. Exhausted budget or no progress -> stopped; unexpected process termination -> recover_interrupted -> revise/stopped. A blocked provider leaves the job ready/revise and records no invented version. Best-version pointer does not delete failed versions.

## Asset profiles and implementation status
| Kind | Intended steps | v0.1 |
|---|---|---|
| Prop | Geometry, UV, PBR, previews, export | import/export, optional duplicate merge, UV/material metrics |
| Environment | Static model, LODs, collision, engine test | LOD and real optional Godot import; collision generation pending |
| Character | Anatomy, retopology, rigging, deformation, animation | preserve existing rig/animations; synthesis/deformation test pending |
| Building | Modular parts, scale, collision | preserve imported separate meshes; modularity/collision pending |

The approved profile and visual criteria are stored per asset. The client must generate or revise geometry using a compatible external/local generator, not rely on the numeric checks to create visual quality. Static LOD ratios are explicitly supplied; skinned LOD generation is intentionally skipped to avoid damaging animation. LODs are separate files, not automatic engine LOD configuration.

## Storage
JSON atomic replacement, per-process lock. The server is single-operator; no distributed locking, no multi-process writer support. On interruption the stored 'processing' state must be recovered explicitly. Logs and artifacts remain local. The ledger records time/success/review scores and supports credit eligibility logic. Current enabled local providers consume zero service credits; external manual imports do not query remote balances. No automatic purchases exist. Operator-configured commands are trusted, not a security sandbox.

## Interfaces
MCP via official Python SDK; local provider commands accept JSON brief and output GLB. The brief includes reference copies, previous iteration findings and best version identifier. Blender worker is isolated in a background process and imports GLB rather than opening arbitrary scripts. Godot verifier uses a temporary project and an actual PackedScene check.

## Future work
Real AI inference benchmark on the target GPU; provider-specific capability discovery and verified free-balance handling only if a suitable API exists; creative Blender operation plugins (sculpt, retopology, UV/PBR bake, rig, animation, collision), visual loop skill and client integration, richer preview/render and deformation/performance tests, cross-platform installation and hardening.

## v0.2 remote Studio MCP extension
Two remote provider adapters use the official SDK over authenticated Streamable HTTP with provider-owned OAuth/PKCE. The account connection and remote operation state are intentionally outside the repository. Read-only calls use explicit allowlists and discovered live JSON schemas. A local operator approves a fresh Free-account credit quote and exact argument digest before a single outbound mutation; uncertainty stops retries and further approvals until reconciliation. Task/asset reads and returned artifact links feed the existing Blender pipeline. This preserves zero paid spend but currently introduces a manual remote credit gate and client-driven remote provider selection. See [remote-mcp.md](remote-mcp.md).
