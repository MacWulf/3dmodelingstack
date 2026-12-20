# Stack3D

**A local 3D character workflow for AI coding agents.** Start with a prompt and a reference image. Stack3D gives your agent a reviewable path from that brief to a textured, rigged, animated GLB.

![Marcelline turntable preview: a textured 3D character with rabbit ears, glasses, and a teal vest](docs/media/marcelline-loop.gif)

*Marcelline, a turntable preview from the Stack3D workflow. One prompt starts the project; the agent reviews each stage before continuing.*

[Install](docs/installation.md) · [Agent setup](AGENTS.md) · [Windows GPU pipeline](baseline/README.md) · [Workflow reference](docs/workflow-reference.md)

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

The core install does not include model weights. To generate characters, [set up the native Windows GPU backends](docs/installation.md#karaktergenerálás) separately. That route uses an NVIDIA GPU, the pinned ComfyUI stack and Blender. Use the Godot console executable for import and motion checks. For a test with configured Blender and Godot but **without model inference**, run:

```powershell
python -I $launcher self-test --head-nod
```

If something is missing, run `doctor` first. The [installation guide](docs/installation.md) covers paths, setup and Windows background-worker behavior. The [WTiVo notes](baseline/README.md#wtivo-timeout-and-fallback-native-windows) explain the mesh-repair timeout and retry behavior.

## Explore the stack

- [Character workflow, MCP API and development tests](docs/workflow-reference.md)
- [Local models and component overrides](docs/components.md)
- [Mesh repair and quality checks](docs/repair-workflow.md)
- [What's been tested](docs/test-results.md)

The character pipeline builds on [PixelArtistry Split Character](https://github.com/pixelartistry/PixelArtistry-Split-Character) and components including [TRELLIS.2](https://github.com/microsoft/TRELLIS.2) and [UniRig](https://github.com/VAST-AI-Research/UniRig). See [provenance and redistribution](baseline/README.md#provenance-and-redistribution) before reusing upstream models or distributing assets. Model weights are not bundled, and license terms vary by component.
