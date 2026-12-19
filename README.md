# 3D Asset Orchestrator MCP

A local, single-operator workflow for AI-assisted game asset production with zero paid API spend. The MCP server checkpoints work and runs native processing and verification tools.

## Install / run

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

No paid AI API is called. Remote Studio credit-consuming operations require local one-use free-credit approval except supported Meshy standard-geometry operations covered by an optional locally approved bounded allowance and live-price verification. The connected AI client must remain active to inspect images and issue the next tools. The default job workflow does not issue LLM requests or invent review scores.

For static mesh repair and reduction without a new generation, see the [repair and quality loop](docs/repair-workflow.md).

## Generators

- **TRELLIS.2 INT8 (recommended local image-to-3D)**: setup script downloads the official native ComfyUI runtime and public model files, verifies real CUDA inference and a textured PBR GLB, and registers the local provider only on success. Run `git pull` then `python scripts/install_local_model.py` on your NVIDIA PC. See [local setup and limitations](docs/local-model.md). Actual GPU inference on the target PC is pending.
- **TripoSR (local, image-to-3D)**: explicit adapter for an existing upstream CLI and locally downloaded weights. Install upstream yourself in a compatible Python/CUDA environment and install this package in the same environment. Copy `examples/providers.example.json` into the workspace as `providers.json` and update absolute paths. It uses a single, pre-cleaned foreground reference image and writes vertex-color GLB; texture baking is not implemented. No real TripoSR inference was executed in the development environment.
- **Other local AI or Blender generators**: configure a trusted command with `{brief}` and `{output}` placeholders. It must read the supplied brief and produce GLB at the output path. The configuration is operator-controlled; commands are not sandboxed and must not invoke paid or network services.
- **Meshy / Tripo Studio remote MCP**: OAuth integration, live tool discovery, allowlisted read tools, staged one-time free-credit approval, remote task evidence and GLB download/import. No paid developer API calls. Free remote access is subject to live account eligibility; see [remote MCP setup and credit/privacy rules](docs/remote-mcp.md).

## Test

For the installed local TRELLIS.2 model, run the original low-poly character smoke test: `python scripts/test_librarian.py`. See [local setup](docs/local-model.md).

```bash
python -m unittest discover -s tests -v
python tests/native_smoke.py
```

The native smoke generates an original fixture in Blender, exercises the MCP stdio protocol, reopens the blend file, checks GLB roundtrip and previews, tests Godot import, and exercises review transitions with explicitly synthetic scores. Separate visual inspection is documented in [test results](docs/test-results.md).

## Scope

The general asset workflow supports persistent state, provider adapters, imports, version history, visual evidence, technical limits, Blender processing and Godot imports. See [architecture](docs/architecture.md).

## Character refinement and animation

Start with the [executable quality workflow](docs/quality-workflow.md) (`asset-character-finish`). Diagnose geometry and color separately; the optional decomposition stage does not replace the character refinement or motion checks.

Run the [local character workflow](docs/character-workflow.md) to create and compare bounded Blender repair, PBR and rigging candidates through CLI or MCP. The [target-laptop experiments](docs/character-experiments.md) document measured librarian comparisons and two differently proportioned humanoids.

Use the [local UltraTex texture stage](docs/ultratex-character-texturing.md) to replace a faulty Base Color on a matched UV atlas and retain the existing skin and animation.

## Optional: generic asset decomposition

Use [the decomposition workflow](docs/asset-decomposition.md) to plan, assemble and compare independent 3D asset parts. The shared policy is available through the `asset-decompose` CLI and the existing MCP server. The optional visual observation stage calls a configured local vision endpoint; the comparison stage requires explicit review rather than inventing visual scores.
