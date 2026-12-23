# Verification report — 2026-12-18

Environment: Linux, Python 3.12.16, MCP SDK 1.29.0, Blender 4.3.2, Godot 4.8 stable. No paid provider API requests made.

## Automated tests

| Test suite | Result |
|---|---|
| `python -m unittest discover -s tests -v` | 18 passed |
| `python tests/native_smoke.py` | PASS, genuine stdio MCP transport |
| Blender native .blend reopening | PASS |
| GLB export/reimport with 4 native renders | PASS |
| Native Godot import and PackedScene instantiation | PASS (11 meshes) |
| Requested static LOD creation and reimport | PASS (346 and 132 triangles) |
| Rig and action-preservation test on animated fixture | PASS (1 armature, 1 bone, Idle_Armature action) |
| TripoSR wrapper subprocess contract | PASS with fake upstream CLI only |
| Actual TripoSR AI inference | BLOCKED: upstream environment/weights not provisioned |
| Cloud Meshy/Tripo API | NOT RUN: zero-cost policy |
| Production-grade sculpt, automatic retopo/UV/PBR bake, rig synthesis, collision, performance | NOT IMPLEMENTED / NOT TESTED |

Unit tests cover approval, criteria validation, technical constraints, best-version retention, anti-loop, version budget, restart, interrupted recovery, provider filtering, invalid import paths/header, error retention, revision notes, paid configuration rejection, CLI adapter and mocked TripoSR CLI wrapper.

## Native results

Original procedural test beacon created using Blender (not AI-generated): 11 meshes, 692 triangles, 1104 vertices, three materials, zero degenerate triangles/nonfinite vertices/missing UV meshes, unchanged after GLB roundtrip. LOD1 = 346 triangles, LOD2 = 132 triangles. Godot imported and instantiated 11 meshes. All four PNG preview files were returned as real image content through MCP. The smoke-test review scores are synthetic for verifying state transitions only.

A separate actual four-view inspection of the same kind of beacon reported clear symmetric silhouette and identifiable cyan core, amber rings, dark braces. Preview was noisy; simple test asset only, not a production or AAA quality assessment. Scores for that explicit simple brief: silhouette 87/100, material contrast 85/100. No reference image comparison for this fixture.

The animated block fixture reimported with 2 reported meshes, 92 triangles, 66 vertices, 1 armature, 1 bone, and an Idle_Armature action. These facts show preservation, not deformation, animation quality, or rig creation.

During development the native test caught missing world initialization and unavailable CPU denoising; both fixed. The MCP client smoke initially expected structuredContent exclusively; now accepts JSON text with real stdio client. The final rerun passed. MCP SDK emitted a Pydantic lifespan annotation warning, not a test failure.

## Reproduce

Use the install instructions and both test commands in README. Native smoke creates an isolated temporary workspace and source fixtures. The repository has no provider credentials, paid service configuration, model weights, or binary fixtures.

## v0.2 remote MCP integration — 2026-12-18
- Unit suite: 33 passed (18 original + 15 remote tests using synthetic credentials/mock MCP sessions).
- Native regression: PASS via actual stdio MCP, Blender and Godot, including static LOD triangle counts and rig/action preservation.
- Public remote service probes: Meshy initialize returned HTTP 401; Tripo endpoint returned HTTP 401. Public OAuth protected resource metadata resolves to the respective MCP resource and authorization server (Meshy api.meshy.ai, Tripo oauth.tripo3d.ai). These are unauthenticated checks, not account login or model generation.
- Verified remote guard behavior: no mutation without fresh operator approval, non-Free or insufficient balance denied, purchase/unknown tools denied, exact args hashed, expired and modified approvals denied, concurrent outstanding approvals denied, uncertain operation not replayed and blocks further approvals until reconciliation. Both provider mutation contracts tested against mocks; read evidence and safe URL extraction tested. Token write tested in a private temporary directory with fake token and POSIX 0600 permissions.
- OAuth login, authenticated tool schemas and real AI generation/download on the owner's accounts: pending local browser authorization. No actual user credentials were accessed or created. Zero real credits consumed. The cloud executor HTTPX SOCKS environment lacked socksio; dependency updated to httpx[socks] for installation.

## v0.3 — live Meshy balance contract
An authenticated Free Meshy account returned structured plan, entitlement, credit and price data; account-specific values and identifiers are not retained in the repository. The tests use deliberately synthetic values. 42 unit tests pass, including live-quote parsing, strict unknown-price refusal, paid/insufficient balance refusal, one-use bounded allowance, revocation and charged rig-check classification. Actual automatic generation has not yet been executed against an authenticated account.

## v0.4 — Local TRELLIS.2 adapter

47 unit tests pass (the prior 42 plus 5 new checks of graph/profile
wiring, schema preflight, PBR GLB header/texture metadata validation,
one-time OOM fallback, and idempotent local configuration registration).
The graph was checked against the official ComfyUI native template and
node definitions from commit f87f531462dd4dab331ee3ae66eeae4e21b73cd1.
The development machine is Linux without an NVIDIA GPU; the installer,
CUDA wheel/model downloads and real TRELLIS.2 inference cannot be
validated on the target Windows machine from this environment.
No weights or user configuration were committed. The installer's
real local GPU smoke test is the gate to registering the provider.

## Real low-poly character test fixture

The owner reported a successful real CUDA TRELLIS.2 smoke generation at
1024 geometry resolution and registration of the local provider. Added
an original synthetic librarian reference and a one-command live
character test, with optional advisory polygon targeting before texture
baking. 49 unit tests pass, covering the new target's checkpoint and
adapter propagation, including OOM fallback. The character generation
itself awaits execution on the owner's GPU; no character quality scores
or measured final triangle count are claimed.

### First real character result

The user provided the actual low-poly GLB. Native Blender multi-view
inspection showed disconnected head and torso and missing limbs. The
result has 3061 triangles, 1097 boundary edges, 1018 nonmanifold edges
and 10 edge-connected components after positional welding (1e-6
coordinate rounding). PBR maps are 1024px; valid file format does not
imply usable anatomy. Visual QA: FAIL. The cause was not isolated from
the final GLB alone. Added a diagnostic run without decimation, including
an independent raw shape export before texture/UV work. 51 unit tests
pass; real GPU diagnostic is pending.

### Second real character result and native repair experiment

The owner's subsequent full-resolution TRELLIS.2 export preserved the
character silhouette. Textured source: 2,826,394 triangles, 303,942,340 bytes.
Independent raw shape: 2,836,750 triangles. Native Blender 4.3.2 experiments
on both files, without another AI generation:

| Variant | Actual triangles | Visual outcome |
| --- | ---: | --- |
| Direct decimation, 15k target | 205,924 | Missed target |
| Voxel remesh, 3.5k target | 27,689 | Reject: damaged/irregular surface |
| Solid remesh, 15k target + PBR rebake | 14,985 | Full silhouette, some speckling and rough face |
| Solid remesh, 7.5k target + PBR rebake | 7,473 | Full silhouette, less geometric detail; similar texture defects |

Both final candidates reimported in Blender with valid UVs, zero
nonfinite vertices and zero degenerate triangles; base color and
metallic/roughness rebaked at 1024px. GLB sizes: 1,773,464 and 1,550,420
bytes. Pre-export topology was not fully manifold (748 and 751 nonmanifold
edges, excluding boundary edges); neither is certified for
animation or production acceptance. The 15k candidate passed actual Godot
4.8 mesh import/instantiation. Four-view renders inspected; no final visual
acceptance claimed. The 15k variant is preferred for detail retention.
No private inputs or generated models are included in Git.

53 unit tests pass including the repair revision chain, provenance,
best-version retention and failed repair behavior. Native MCP/Blender/Godot
regression smoke also passed. Repair job state transitions tested with a
mock worker; real native worker tested separately on the character.

## 2026-12-22: MCP safety contract and independent CPU integration run

- Fresh install of the PR into a clean Linux workspace (Python 3.12, MCP SDK 1.30): actual plugin stdio process advertised 43 tools, each with four explicit boolean safety annotations (172 total); all 10 packaged skills accessible. Both source test suites passed, except two Windows-only tests skipped on Linux (Task Scheduler and taskkill fallback).
- Real native Blender 4.3.2 and Godot 4.8 static-asset run passed: import, four renders, GLB roundtrip at 692 triangles, two LODs (346 and 132 triangles), editable blend reopen, Godot mesh instantiation; existing animated rig also survived roundtrip.
- Actual reference-to-animated CPU draft run using upstream TripoSR (CPU PyTorch, local weights), registered local provider, Blender humanoid fallback, and test-only local adapters invoking the existing `retarget.py` and `split_coherent.py` Blender routines directly on Linux. No online generation, paid credits or artificial inference output. Generation exposed an upstream output-directory prerequisite in no-background-removal mode, TripoSR coordinate and vertex-color material import mismatch, and missing OpenImageDenoise in the Linux Blender build. The adapter now creates the directory, originally assumed Z-up/+X-front (subsequently corrected to -X-front using the upstream camera convention) and retains vertex color with an explicit neutral material; preview rendering retries without denoising only on the explicit missing-OIDN error.
- Fresh inference after these fixes reached review (51.4 seconds for generation plus four previews); actual Blender UV/texture rebake and decimation produced 14,997 triangles, zero degenerate or nonfinite vertices. The 22-bone draft was aligned through explicit neck/head inputs. Retargeted a small head-nod clip: 33 pose samples, zero unweighted vertices, zero edges exceeding 2x stretch, endpoint returned to rest. Coherent separation: 49 paired seam vertices, 33 poses, zero seam gap. Final combined GLB and separate head exported; 15,089 triangles, two skinned primitives, albedo and metallic/roughness maps. Godot checked 22 joints and 162 samples before/after separation: duration unchanged, worst rotation difference 0.0001811 degrees, all configured preservation thresholds passed.
- This is a technical CPU draft E2E, not artistic acceptance: the CPU model retains a detached fragment and inferior facial/surface detail. Test-only Linux adapter manifests, generated assets and source images were not committed. The Windows GPU TRELLIS.2, UniRig, and native PowerShell stage launcher were not exercised in this test.
