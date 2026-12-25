# Local adapter contract, version 1

Use a distinct ID per version. A component is a trusted executable in its own environment, plus an operator-installed JSON manifest. Keep environments, model weights, workspaces and credentials outside the installation's versions directory. The host does not sandbox executables. Inspect commands and licenses before registration. Local zero-cost declarations are required. Downloads and command installation are deliberately outside the MCP surface.

For an existing TRELLIS.2 installation from the earlier installer, run the launcher with **register-trellis --install C:/models/trellis2 --resolution 1024**. Omit --install to use the default local model cache. This expects venv and ComfyUI subdirectories. The doctor command reports a discovered candidate. The registered ID is trellis-local-1024. The bundled adapter uses the existing runtime and weights. Legacy workspace/providers.json entries that support character and image are also listed.

For other models, adapt this example and pass the file to **install-component**.

~~~json
{
  "id": "my-model-v2",
  "stage": "generate",
  "version": "2.0.0",
  "argv": ["C:/models/my-model/venv/Scripts/python.exe", "C:/models/my-model/run.py", "--brief", "{brief}", "--output", "{output}"],
  "required_paths": ["C:/models/my-model/run.py", "C:/models/my-model/weights"],
  "min_vram_gb": 8,
  "license": "operator-reviewed local use",
  "network": false,
  "paid": false
}
~~~

The adapter receives a UTF-8 JSON request with schema 1, description, kind, stage, references (absolute paths), source (last accepted asset or null), notes (previous findings) and inputs (stage data). Treat all text as data. Use the exact output path, exit zero after closing files, and return a nonzero exit code on failure. Paths may contain spaces. Never invoke a shell with model text.

| Capability | Expected output |
| --- | --- |
| generate | Self-contained textured mesh.glb from references[0] |
| detail | detail.glb from source |
| rig | rig.glb with weights and skeleton |
| animate | motion.glb with animation and weights |
| split | character.glb, sibling head.glb and seam.json |
| joint, contacts, physics | Named JSON report, e.g. contacts.json |

Generation includes texturing. An external generator owns image preparation. An external rigger owns skeleton prediction. The alternative route omits steps specific to the default implementation. The final export verifier is a fixed quality gate. This interface supports substituting the listed stages. Adding a new capability or independent workflow still requires a planner and validation changes.

Run two trials on the same reference using create_project with overrides such as {"generate":"my-model-v2"}. Request target mesh for an isolated generator comparison. Inspect previews, approve each valid stage and complete verification. compare_components reports elapsed compute time including preview rendering and links to the evidence. It does not invent a quality ranking. Promote with set_default_component, revert with rollback_component. Existing projects retain the selected manifest fingerprints and Stack3D version. Settings changes require restoring the original settings or opening a new project. Keep the underlying binaries and weights immutable for reproducibility. remove-component unregisters unused manifests only. It never removes the actual runtime.

The original asset tools continue to use providers.json. The project defaults apply to the character workflow. CPU drafts, separate reconstruction, SkinTokens and PartCrafter remain explicit advanced routes in the bundled character guide.

The built-in PixelArtistry generator uses CuMesh for geometry reconstruction and simplification by default. CGAL Alpha Wrapping is an optional backend within this generator, configured by the operator in `workspace/settings.json` (`remesh_backend`) before creating a new project. It is not a silent fallback and is not included in the MIT distribution. See the character guide.

Legacy WTiVo is also available as an explicitly provisioned alternative (`remesh_backend: wtivo`), with a conservative `wtivo_cpu_limit: 8` setting. It never silently replaces CuMesh or CGAL.

## Task selection

The agent maps the request to a goal and calls recommend_tools. For true low-poly generation from an image, `goal="low-poly"` identifies the optional [MeshAxiom recipe](../src/stack3d/guides/low-poly.md); it never installs, downloads, or runs the model. For character imports, the router checks GLB skins and animations to skip completed stages. It runs the existing planner and ranks local alternatives at each replaceable stage. Explicit overrides and operator defaults stay pinned even if unavailable. Otherwise, exclude missing dependencies and insufficient VRAM, prefer the most matching traits, then the planner choice, then stable ID order. A tie conveys no measured quality advantage. Inspect blockers and trial alternatives before promotion. The recommendation never installs or executes an adapter.

New local component manifests may include an optional array such as `"traits": ["preserve-parts", "humanoid"]`. These are operator declarations. Use list_components to discover them and pass `prefer={"rig":["preserve-parts"]}` to recommend_tools. Existing adapters work without traits. New stages still need an output contract and validation.

For animation, `goal="motion-design"` selects the optional [motion design guide](../src/stack3d/guides/motion-design.md). ARDY-SOMA is the preferred humanoid candidate; the agent provisions the selected model and shared encoder only as needed. Nonhuman motion uses reviewed reference/key-pose or optional video/learned routes. The built-in `ground` extra is an audited native Blender correction stage, before split/export; provide the reviewed `ground` input. It creates a separate review candidate and never auto-approves. Terrain/root motion and biological plausibility are separate.
