# Stack3D

**From a single reference image to an animated 3D asset, with your AI agent in control.**

[![CI](https://github.com/MacWulf/3dmodelingstack/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/MacWulf/3dmodelingstack/actions/workflows/ci.yml) [![MIT License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE) [![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)](https://www.python.org/)

Stack3D is a modular, local 3D asset production toolkit for MCP-capable AI agents. It combines image-to-3D generation, mesh processing, texturing, rigging, motion design, and technical verification into a resumable workflow. The agent chooses the right tools for the asset, instead of forcing every project through the same pipeline.

![Marcelline slow dance preview](docs/media/marcelline-loop.gif)

*Marcelline, created with Stack3D from a single reference image and a single prompt, then animated with ARDY and refined using the motion workflow.*

[Quick start](#quick-start) · [Agent setup](AGENTS.md) · [Workflow reference](docs/workflow-reference.md) · [Component catalog](docs/components.md)

## What you can build

| Capability | What Stack3D provides |
| --- | --- |
| **3D generation** | Detailed textured characters and props from reference images; import existing meshes and rigs. |
| **Hybrid construction** | Independently reconstruct detailed parts; build geometric accessories procedurally with Three.js; fit and assemble them in Blender. |
| **Mesh and textures** | Per-component triangle budgets, optional true low-poly generation, PBR textures and targeted repairs that preserve approved regions. |
| **Rigging and animation** | Skeletons and skin weights, humanoid motion, reference-driven creature motion and retargeting. |
| **Video-driven motion** | Capture body, head, hands and facial expressions; map selected tracks to bones, IK or morph targets on one timeline. |
| **Deformation and physics** | Joint-quality checks, optional contact correction, coherent head splitting, cloth and secondary-motion workflows. |
| **Preview and delivery** | Multi-view evidence, interactive Three.js HTML previews, textured GLB export and Godot import/motion verification. |

## How it works

```mermaid
flowchart TD
    A["Prompt + reference image / existing 3D asset"] --> B["Agent: inspect, choose tools and plan"]
    B --> C["Generate or import geometry"]
    C --> D["Refine parts, assemble and texture"]
    D --> E["Rig and animate (if requested)"]
    E --> F["Review and verify"]
    F -->|Revise| G["Targeted repair"]
    G --> F
    F -->|Pass| H["Export GLB + review evidence"]
```

The agent makes creative decisions and reviews the actual evidence. Stack3D executes the selected local tools, records provenance, and preserves approved results. Independent projects can run in a durable queue while other projects await review; compatible tasks share available resources. Windows background workers run without unsolicited console windows and persist across client disconnects.

## Quick start

Install the core on a local machine with Python 3.11 or newer. From a checkout or extracted installer ZIP, on Windows:

```powershell
python install.py --codex
$launcher = Join-Path $HOME ".stack3d/launch.py"
python -I $launcher doctor
python -I $launcher self-test
```

For another local stdio MCP client, omit `--codex` and use the exact command from the generated `plugin/mcp.json`. Restart the client and confirm `get_capabilities` and `check_environment` respond.

The core installer includes the server, workflow guidance and skills, not model weights. [Configure the selected native Windows GPU backends](docs/installation.md#character-generation) for generation. The full route uses NVIDIA CUDA, Blender and optional Godot verification; no WSL is required. Install optional models only when the chosen task needs them, after checking compatibility and licenses.

Then give your agent a reference image and a prompt, for example:

> Create a symmetric 3D character from this reference. Preserve the silhouette and colors, reconstruct details separately where appropriate, keep the total under 70,000 triangles, and create walk and idle animations. Review the asset, check deformation and ground contact, and export a textured GLB verified in Godot.

## MCP: describe the result, not a fixed pipeline

The host agent calls `describe_capabilities()` to discover available stages, registered components and the requirements schema. It uses `recommend_tools`, `plan_components`, `plan_workflow` and `create_project` to choose and pin a plan appropriate to the brief.

Optional final-asset requirements can be expressed in JSON. For example:

```json
{
  "schema_version": 1,
  "max_triangles": 70000,
  "texture": {
    "required_maps": ["base_color"],
    "min_size_px": 1024,
    "max_size_px": 2048
  },
  "symmetry": {
    "axis": "X",
    "plane_offset": 0.0,
    "max_distance_ratio": 0.005,
    "min_coverage": 0.98
  },
  "rig": { "required": true },
  "animation": { "required_clips": ["Walk", "Idle"] }
}
```

These requirements are **measured at verification**, not automatic geometry edits or guarantees of artistic quality. Unsupported or subjective goals remain in the brief and are assessed through review. Trusted local adapters and reviewed imports extend the documented workflow.

[Requirements schema and MCP workflow](docs/workflow-reference.md#explicit-final-asset-requirements-optional-schema-version-1)

## The toolkit

| Stage | Primary route | Optional or task-specific routes |
| --- | --- | --- |
| Detailed image-to-3D | [TRELLIS.2](https://github.com/microsoft/TRELLIS.2) + PixelArtistry workflow | TripoSR draft, PartCrafter for separate multipart props |
| Geometry processing | CuMesh + Blender | CGAL Alpha Wrapping, WTiVo |
| Texture generation | UltraTex | Blender baking and localized repairs |
| True low-poly | [MeshAxiom](src/stack3d/guides/low-poly.md) (opt-in) | Manual mesh optimization |
| Rigging | [UniRig](https://github.com/VAST-AI-Research/UniRig) | SkinTokens, reviewed Blender rig |
| Motion design | ARDY-SOMA for humanoids | Creature reference/key poses, Kimodo.cpp text conditioning |
| Motion capture | MoCapAnything V2 + MediaPipe | Select only required body, face, head or hand channels |
| Assembly, physics and review | Blender + Three.js | Godot engine checks and configured physics scenes |

[Component details and overrides](docs/components.md) · [Motion design](src/stack3d/guides/motion-design.md) · [Motion capture](src/stack3d/guides/motion-capture.md)

## Verification and reproducibility

- Resume approved projects and inspect retained attempts, logs and evidence through MCP.
- Verify geometry, materials, UVs, rig weights, animation clips and scoped repair boundaries; required checks must pass before export.
- Review multiple views, seam continuity and motion; agents provide real visual findings rather than invented scores.
- Run automated core checks on Windows and Linux; native Windows GPU diagnostics and Blender/Godot integration verify the selected routes separately.

Technical validation is not a guarantee of AAA art quality or natural motion for every anatomy. Full GPU installation prerequisites and optional model availability depend on the target machine.

[Verification guide](docs/verification.md) · [Repair workflow](docs/repair-workflow.md) · [Installation](docs/installation.md)

## License and credits

Stack3D's own code is released under the [MIT License](LICENSE). The character workflow builds on [PixelArtistry Split Character](https://github.com/pixelartistry/PixelArtistry-Split-Character) and the projects linked above. Upstream code, weights, data and generated assets remain subject to their own terms; models are not bundled. See the [provenance and redistribution notes](src/stack3d/guides/character.md#provenance-and-redistribution) before redistribution or commercial use.
