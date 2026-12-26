# Stack3D

**A local 3D character workflow for AI coding agents.** Start with a prompt and a reference image. Stack3D gives your agent a reviewable path from that brief to a textured, rigged, animated GLB.

![Marcelline turntable preview: a textured 3D character with rabbit ears, glasses, and a teal vest](docs/media/marcelline-loop.gif)

*Marcelline, created with Stack3D from a single reference image and a single prompt.*

[Install](docs/installation.md) · [Agent setup](AGENTS.md) · [Windows GPU pipeline](src/stack3d/guides/character.md) · [Workflow reference](docs/workflow-reference.md)

## Continuous execution

[Queue approved projects](docs/workflow-reference.md#continuous-execution), change priorities while workers run and wait for review events through MCP. Independent projects share local resources. The scheduler survives client disconnects.

## Task-aware tool selection

Ask the agent to inspect a GLB, rig a mesh, animate a rig or check an asset in Godot. The MCP tool `recommend_tools` considers the imported file, local dependencies, GPU memory, [adapter traits and operator choices](docs/components.md#task-selection). Existing projects keep their pinned plans.

For an explicitly requested true low-poly character, [MeshAxiom](src/stack3d/guides/low-poly.md) is the optional direct image-to-mesh route. The agent can discover it through `recommend_tools(goal="low-poly", source_file=...)`. Model downloads require separate approval and are never part of the default install.

For video-driven animation, use [Motion Capture](src/stack3d/guides/motion-capture.md). The single `motion_capture` tool can drive bones, IK and morphs from selected MoCapAnything V2 or MediaPipe channels on one timeline. No weights are installed by default.

For interactive review, [enable Three.js](docs/installation.md#optional-offline-threejs-preview) once. `preview_glb` creates a standalone HTML file with orbit, zoom, wireframe and animation controls.

### Hybrid character construction

The vision-capable host agent inspects the image and records the evidence for each region. `plan_components` turns those observations into an editable project plan. Hands with covered wrists can receive a separate reconstruction budget. An irregular brooch can get its own crop, while repeated buttons and a pair of glasses can be built with Three.js and fitted to the actual mesh in Blender. The agent checks the result before binding accessories and testing their motion.

[Agent workflow and recipe examples](src/stack3d/platform/skills/part-assembly/SKILL.md) · [Local prerequisites](docs/installation.md#procedural-character-parts)

## Try a prompt

> Turn this reference into an animated 3D character. Keep the silhouette and colors, make the head a separate skinned part, and check the neck seam in motion. Export a textured GLB and verify it in Godot.

Give the prompt and a reference image to a local MCP-capable agent with Stack3D configured. You can also start from a GLB you already have.

1. **Reconstruct and texture.** Generate the mesh from the reference, clean it up and bake the textures. Reconstruct and fit independent pieces when the brief calls for them.
2. **Rig and animate.** Inspect the skeleton and skin weights, then retarget motion.
3. **Review and export.** Inspect previews and deformation, retry specific failed stages, then verify the GLB in Godot. Accepted work stays available as the project progresses.

Stack3D provides the local MCP tools, workflow instructions and checkpoints. Your agent supplies creative decisions and checks the evidence. A smoke test can verify that the export preserves motion; it can't tell you whether the character walks naturally.

## Start on Windows

From this checkout, with Python 3.11 or newer:

```powershell
python install.py
$launcher = Join-Path $HOME ".stack3d/launch.py"
python -I $launcher doctor
python -I $launcher self-test
```

Add `--codex` to the install command to register the local MCP server with Codex CLI. For another stdio MCP client, use the command in the generated `plugin/mcp.json`. See [agent setup](AGENTS.md) for the full handoff.

The core install does not include model weights. To generate characters, [set up the native Windows GPU backends](docs/installation.md#character-generation) separately. That route uses an NVIDIA GPU, the pinned ComfyUI stack and Blender. Use the Godot console executable for import and motion checks. For a test with configured Blender and Godot but **without model inference**, run:

```powershell
python -I $launcher self-test --head-nod
```

If something is missing, run `doctor` first. The [installation guide](docs/installation.md) covers paths, setup and Windows background-worker behavior. The [remesh notes](src/stack3d/guides/character.md#remesh-backends-native-windows) explain the default CuMesh route and optional CGAL/WTiVo routes.

## Explore the stack

- [Character workflow, MCP API and development tests](docs/workflow-reference.md)
- [Local models and component overrides](docs/components.md)
- [Mesh repair and quality checks](docs/repair-workflow.md)
- [Testing and verification](docs/verification.md)

The character pipeline builds on [PixelArtistry Split Character](https://github.com/pixelartistry/PixelArtistry-Split-Character) and components including [TRELLIS.2](https://github.com/microsoft/TRELLIS.2) and [UniRig](https://github.com/VAST-AI-Research/UniRig). See [provenance and redistribution](src/stack3d/guides/character.md#provenance-and-redistribution) before reusing upstream models or distributing assets. Model weights are not bundled, and license terms vary by component.
