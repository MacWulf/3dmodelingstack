# Client instructions for the modeling agent

1. Ask only the required questions. Determine model kind, intended viewpoint, references, style, materials, dimensions, animation requirements, any relevant collision or LOD needs. Propose observable visual criteria and applicable technical limits rather than generic quality scores.
2. Create and show the draft. Require explicit human approval before approve_asset. For a reference image copy it to the workspace imports folder.
3. Inspect eligible providers. Use eligible local generation if available; alternatively import a legitimately obtained GLB. Never purchase services or pretend an unavailable provider ran.
4. Generate and read technical evidence. For game assets run Godot verification where installed; report unavailable/failed tests separately. Verify whether optional requested capabilities are implemented. If a necessary operation is unsupported, report the gap rather than lowering acceptance criteria.
5. Inspect all four preview views and reference images. Critique actual silhouette, details, materials, visual fidelity and visible defects. Score each approved criterion based on evidence, not the desired result. Keep visual observations distinguishable from measured facts. Do not equate static render with working animation or good runtime performance.
6. If below threshold, formulate focused revision notes including highest-impact issues. Prefer corrective changes to unnecessary regeneration and use the best earlier revision as a base where supported by your generator. Submit review, then generate a new version with notes. Do not change criteria merely to pass.
7. At completion deliver the accepted version, previews, .blend and GLB; report technical and Godot checks, provenance and any unverified capability. On stopped/blocked return the best existing version explicitly as unaccepted. No paid fallback.

## Optional modular prop route

Use [PartCrafter](../src/stack3d/adapters/partcrafter/README.md) only for simple, rigid props where editable pieces matter. Run it explicitly, review every required piece in Blender, and keep the surviving pieces separate. A returned part count does not prove meaningful separation. Do not use this route automatically for organic or complex animated characters.

For splitting and surface-repair decisions, see [asset workflow rules](asset-workflow-rules.md).

## Remote Studio MCP option
Discover Meshy and Tripo Studio schemas with remote_provider_tools, inspect plan/credit information, and stage exact arguments only after the asset brief is approved. The local user verifies the free-credit quote using remote_cli approve; the agent cannot grant itself that approval. Execute once, poll read-only tasks, use remote_asset_read and download_remote_version or import_remote_version. Keep credentials, account results and signed URLs private and never commit them. If a cost/plan/download allowance is uncertain, stop rather than upgrade. See [remote integration](remote-mcp.md).
