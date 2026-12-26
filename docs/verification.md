# Verification

From the repository root in an isolated Python 3.11 or 3.12 environment, run the following commands. The first dependency install and clean installer check require package index access. No model or provider account is required.

~~~sh
python -m pip install -e ".[dev]"
python -m unittest discover -s tests -v
python scripts/package.py
python tests/distribution_smoke.py
~~~

The offline suite covers project recovery, adapter selection, MCP requests and annotations, geometry validation, motion policy, PartCrafter export and remesh graph routing and backend selection. Windows runs the Task Scheduler checks. The installer check verifies the ZIP checksum, installs outside the checkout, starts the generated stdio plugin, checks guidance and tools, updates the installation, then uninstalls while preserving an import.

## Queue integration

Run `python tests/queue_control_smoke.py` from the installed development environment. The test starts two slow local adapters in a temporary workspace. It terminates only the disposable scheduler, rebuilds the MCP server to recover ownership, checks the active attempt and heartbeat, edits pending work, cancels one worker and aborts the other. The adapters are fixtures.

With Blender on PATH, run `python tests/queue_smoke.py`. The test builds a textured beacon, starts the queue over stdio and disconnects. After reconnect it rejects the first material edit, retries, approves the second edit and verifies automatic progression through GLB validation and export. The two material decisions are scripted. Passing verification advances to export without a third review. This test exercises real Blender and detached workers. GPU inference, host-driven visual review and release acceptance require separate runs.

## Native checks

With Blender and Godot on PATH, run the following from the installed development environment. The secondary motion check requires Bash and Godot 4.8.

~~~sh
stack3d self-test --native
stack3d self-test --head-nod
python tests/native/native_smoke.py
python tests/native/parts_smoke.py
blender -b --factory-startup --python-exit-code 1 --python tests/native/preview_framing_smoke.py
bash tests/native/test_secondary_motion.sh
~~~

When Godot is installed outside PATH, pass its absolute executable path as the optional argument to `tests/native/native_smoke.py`; the test checks routing and the actual import using that setting.

The head nod uses a procedural rig. It exercises animation, a separately skinned head, the neck seam, and Godot pose preservation. The asset check reopens a Blender file, inspects LODs and verifies existing animation. The parts check covers assembly, a humanoid fallback and cloth. Visual approval still requires playback.

## Release checks on target hardware

Use a fresh Windows installation for the native GPU route. Provision the pinned dependencies, run an authorized reference through generation, rigging, animation, split and export, inspect every review checkpoint, and repeat the installed checks outside the checkout. Run `python tests/installed_worker_disconnect.py <install-home>` against a disposable Windows installation to exercise worker recovery. Record the revision, environment, component versions and results in the pull request. Keep generated assets, logs and private inputs out of Git.

The native generation gate must exercise the selected remesh backend, verify `remesh.json` and the saved UV/bake/texture output, and inspect open edges, non-manifold edges, self-intersections and visual detail. Test optional CGAL separately when enabled; the default must not silently switch to it.

In the provisioned Windows character Python environment, run `python tests/native/remesh_smoke.py --backend cumesh`. If CGAL was explicitly provisioned, run the same command with `--backend cgal`. This checks the actual native node, budget, finite geometry, and restoration of the input coordinate system; it does not replace the image-to-GLB generation gate.

For the optional legacy WTiVo route also run `python tests/native/wtivo_affinity_smoke.py` using the provisioned character Python. This asserts the actual process CPU affinity and the native thread argument agree; then run the WTiVo route with a bounded 8-logical-CPU budget. Do not treat other hardware as stable solely because the original laptop passed.

For the optional browser check, install Python Playwright in the development environment and run `python tests/native/three_smoke.py <workspace>/three-0.180.0.tgz <chromium-executable>` after provisioning Three.js. This generates a textured, animated Blender fixture, routes it via MCP and tests playback controls with Chromium offline.

Run `python tests/native/hybrid_smoke.py <workspace>/three-0.180.0.tgz` with Blender and Node.js available. This offline test imports a synthetic host and replacement hand, performs mirrored cuts, fits all six generator types, revises the recipe, rigs the named parts, checks rigid motion at 33 samples and verifies the exported GLB. The fixture does not test image inference or certify visual quality.

For the installed worker gate, use a fresh disposable installation and run `python tests/native/hybrid_mcp_smoke.py <installed-home> <three-archive> <chromium-executable> <blender-executable>` with Node and Python Playwright available. This calls the actual installed stdio server, tests the calibrated geometry tool, runs real worker attempts including a recipe revision and recovery from an invalid carrier name, checks rigid bindings during 33 animation samples, exports the finished project and loads it with Chromium offline. On Windows the worker needs the normal Task Scheduler permissions described in installation.md. The test deliberately uses synthetic fixtures, not a model-quality benchmark.

### Marcelline GPU validation, 2026-12-24

Windows, RTX 4080 Laptop GPU, Blender 5.2.3 and Godot 4.7.2. Started from 9e21ede with the original reference, isolated custom rig, explicit walk mapping, coherent head split and High CuMesh route. A separate cancellation trial terminated the preparation worker. In the main run all seven queue items completed in 1,400 seconds. Six project reviews passed, three candidates were rejected and one repair worker failed. The connected agent inspected rendered views and samples and submitted the decisions. No user prompts were required. The agent invoked four repair attempts outside queue dispatch through MCP and updated the queued walk from measured sole positions.

The first generated GLB had 146 open edges and 102 non-manifold edges after welding. The first repair exposed an unavailable Blender node. A voxel-only attempt produced a visibly fragmented mesh. The two-stage repair yielded one closed 18,500-triangle component. A smaller bake cage did not remove minor skirt texture marks. Technical approval excludes final art acceptance.

The split GLB has 18,652 triangles, two skinned primitives and a 1.25-second loop. The seam test measured 76 pairs over 33 poses with zero gap. A 61-sample Blender readback found zero unweighted vertices and zero loop gap. Godot preserved the clip over 151 poses and 23 joints. No terrain traversal or normal-map validation. The repair code changed during this run. Scheduler readback was corrected after completion and rechecked against the saved project without re-running inference. This is diagnostic evidence, not an uninterrupted release test on a single revision.

## Native ground contact

Run `python tests/native/ground_contact_smoke.py <blender-executable>` for two procedural regression fixtures (six-legged support and winged landing). The fixtures test explicit chains, airborne windows, preserved triangle/material counts, bounded timing and interpolated mesh contact. They are not real animal motion benchmarks. Run an actual animated import through the installed MCP `extras=["ground"]`, inspect every review step, and verify export/engine import independently. For a human, generate a fresh ARDY prompt with the local encoder, retarget using the actual joint map and confirm deformation and ground contact.

### Motion-design regression, 2026-12-25 (Windows)

RTX 4080 Laptop GPU, Blender 5.2.3, Godot 4.7.2. The selected ARDY SOMA30
checkpoint completed real 120-frame inference on CUDA. A newly encoded
walking prompt using the native Q8 Kimodo.cpp LLM2Vec encoder also generated
120 ARDY frames on CPU. The converter's absolute hip-height regression
rejects double-counting the neutral-rest floor offset. The clean-install
ZIP verification passed; 180 Python tests passed. Native procedural insect
support and bird landing fixtures passed 749/749 and 170/170 intended
support samples, respectively, including quarter-frame checks; these are
technical stress fixtures, not biological examples.

An existing textured quadruped clip completed the installed MCP ground
stage and export. Reimport of the corrected GLB measured 3,187/3,187
support samples within 0.3% body height and maximum sampled penetration
0.116% (under 1 mm for that model); Godot loaded 32 joints and sampled 226
poses. This is native animation-stage E2E, not new image inference. The
direct MCP subprocess trial stalled on Windows; the shipped correction
uses the existing persistent project worker. No test assets or weights
are included. The renderer reported a normal-map tangent advisory; keep
visual texture review separate.

The fresh-reference diagnostic uncovered a cold Comfy graph acknowledgement
timeout (POST /prompt, previously 10 seconds). The revised explicit
120-second acknowledgement budget is separate from the 10-second polling
requests and does not retry potentially queued submissions. The full
image-to-animation release gate requires a complete run on one pinned
build, with every visual review and native export verified.

### Fresh reference / native Windows continuation

A fresh simple human reference was prepared and generated with TRELLIS.2, CuMesh
and UltraTex on the RTX 4080 Laptop GPU. The resulting textured body had 17,738
triangles. Native UniRig predicted 52 bones and skin weights; a fresh ARDY
walking clip was mapped to those reviewed bones. The ground stage, using the
explicit left/right leg support chains, passed 2,034/2,034 reimported support
samples at factor 4 (1,525 time samples), zero sampled mesh penetration and
0.004168 s duration difference. The coherent neck split retained 75 seam pairs
at 33 poses with zero gap.

The first native Godot verification rejected the split: Blender's forced
integer-frame resampling changed duration by 0.012501 s and joint rotations by
15.527 degrees. The geometry-only split now exports imported animation keys
without forced resampling. The same corrected source in a freshly installed
rebuilt ZIP completed split, verify and MCP export: 17,816 triangles, two
skinned primitives, PBR textures, 52 joints, 478 native Godot poses, zero
duration difference, maximum rotation difference 0.000125 degrees and
translation difference 0.000000135 asset units. The new
`tests/native/split_animation_smoke.py` reproduces fractional-key preservation
with generated geometry and real Blender/Godot. The full 180-test suite passed
against the source tree again. The final package's clean-install self-test passed.

These are staged real native end-to-end diagnostics: image generation ran in
an isolated earlier runtime with the cold acknowledgement fix, then rigging,
motion, contact, and split ran through installed 0.11.0 MCP, with the final
split/verify rerun in a rebuilt clean 0.11.0 ZIP. An uninterrupted image-to-export
run from a single final pinned release is not claimed. The deformation report
flagged 146 stretched edges (maximum 6.91x); hands and texture art still need
refinement. The normal-map lighting advisory remains. No test assets are
published. The scope is technical workflow readiness for independent review,
not final art or universal animal-motion acceptance.

### Motion review regression on Windows

A clean Python 3.11 CPU install with torch 2.7.1, torchvision 0.22.1 and
the corrected ARDY requirements passed dependency checks. The pinned
kmd-encode Q8 runtime and local SOMA30 checkpoint produced 120 frames from
one prompt through the integrated encoder option. On an existing human rig
and reviewed map, the native animate and ground handlers passed 2,030/2,030
support measurements with zero sampled penetration. The 33-pose deformation
check found 146 edges above 2x before correction and 149 afterward (peak
6.91x). Keep visual acceptance open and inspect the rig before delivery.

The Blender 5.2.3 ground smoke now exercises the stage and deformation report.
It also verifies automatic rate escalation for a short explicit contact that
falls between keys. The SOMA smoke checks preservation of an existing
companion map. The proxy fixture and fractional-key Blender/Godot 4.7.2
comparison passed, as did 180 unit tests and the ZIP install/update/uninstall
smoke. These checks do not cover a fresh image-to-export GPU run, interactive
host decisions or final visual acceptance.

### Queue continuation regression

On Windows, two jobs used the same animated GLB over MCP stdio with a
detached scheduler. One waited for ground inputs without creating an
attempt. The independent job verified and exported while the client was
disconnected. On reconnect, queue_update supplied the chains and started
correction without queue_retry. The new GLB waited for agent inspection.
Its hash matched the previously inspected take, with 2,028/2,028 support
samples passing and 56 stretched edges still flagged. After review, verify
and export completed without further intervention. All five tasks finished.
This test starts with animated input and does not cover queued image inference.

### T-arm / A-leg queue validation

A new full-body image ran through the Windows MCP queue on an RTX 4080
Laptop, including Qwen, TRELLIS.2, CuMesh, UltraTex, UniRig, retarget,
ground, split, verify and export. All nine tasks completed after review
and revision. The host generated a 120-frame ARDY clip separately on CPU,
reviewed the map, calculated explicit windows and supplied the neck plane.
This was a development run starting at 9cd4aa6 with two fixes applied
during retries. It does not certify unattended execution on a single build.

The default inferred support pass incorrectly classified nearly the entire
walk as double support. Explicit model labels on the import scene grid
missed transition tolerances even at 8x. Using the source rate of 30 fps
with 2x sampling preserved all 968 measured support contacts within 0.3%
of body height. Maximum sampled penetration was 0.040%. A localized neck
cut avoided raised thumbs. All 3,332 tested arm/hand triangles matched
within 0.000000282 units. The seam stayed closed at 80 pairs across 33
poses. Godot compared 478 poses on 52 joints successfully. The final take
retains 43 stretched edges above 2x. Artistic acceptance remains open.

The ground_contact_smoke and split_animation_smoke native tests include
source cadence and raised-hand regressions. Use the latter with the Blender
and Godot executable paths as positional arguments.

## Motion capture through stdio

Use a disposable initialized workspace and the optional setup in the
[agent guide](../src/stack3d/guides/motion-capture.md). Add only authorized
videos to imports. The native test generates a private mechanical linkage,
calls discovery and motion_capture over stdio, then compares the deformed
mesh in the editable Blender file and reimported GLB on every source frame.
Use --download-missing only after approving selected Google task downloads.

~~~sh
python tests/native/capture_smoke.py WORKSPACE reference.mp4 --origin Wikitongues --license CC0 --face-only --godot godot
python tests/native/capture_smoke.py WORKSPACE sign.mp4 --origin Wikitongues --license CC0
python tests/native/capture_smoke.py WORKSPACE eagle16.mp4 --origin kehong/MoCapAnythingV2-data-sample --license research --v2-profile eagle
~~~

Linux CPU, Python 3.12, Blender 4.3.2 and MediaPipe 0.10.32.
[Michael speaking Esperanto](https://commons.wikimedia.org/wiki/File:Michael_speaking_Esperanto.webm),
8–15 s at 24 fps, yielded 167 detections and one interpolated sample,
168/168 poses verified. A separate four-second excerpt from 1.4 s at
768×432 and 24 fps exercised head rotation, mouth morph, both finger bends
and pose-driven two-bone IK. Left-hand tracking required three interpolated
samples. 96/96 poses verified. The V2 Eagle#Eagle_Act2 research sample
(first 16 frames at 480×480 and 15 fps) drove three dissimilar linkage bones
with the Eagle reference and real CPU inference, 16/16 poses verified.
Peak sampled vertex discrepancy was below 0.000001 scene units on all
three runs. These are round-trip checks. No quality claim for unseen rigs,
animal gait, long footage, concurrent V2 and MediaPipe inference, CUDA,
Windows or artistic acceptance. Keep inputs and outputs out of Git.

The capture fixture pairs a textured, normal-mapped surface with solid PBR,
skin and two morphs. With `--godot godot`, the test also mutes only the second
weight in a temporary copy and requires Godot 4 to detect the loss. Offline
tests cover reindexing, lost slots, changed samplers, pixels, UVs, PBR factors,
invalid tangents and separate objects sharing the same morph names.

For an independent check of a new mapped clip, run

~~~sh
python src/stack3d/quality/verify-glb.py capture.glb --animated --new-clip --appearance-from target.glb --strict-tangents --report audit.json
~~~

Use the original static target for appearance. Without one, solid materials need
review. External assets without tangents receive an advisory by default.
For an existing approved clip replace `--new-clip` with
`--preserve-from approved.glb --godot godot`. Verify the same named clips,
bone poses and each blend shape path in Godot. The maximum absolute weight
difference is 0.0001. Use independent files. For a geometry-changing split,
omit `--appearance-from` and review the seam and materials separately.

On a CUDA host replay the original MCP request in an isolated workspace with
the same input hashes, reviewed rig, mapping and pinned V2 profile. Confirm
CUDA availability in the profile interpreter and the configured runtime device.
Check provenance.json for the actual device, revision and hashes. Use the
direct MCP output without manual re-export, run the command above and review
playback, contacts, mouth interiors and normal shading under fixed lighting.
