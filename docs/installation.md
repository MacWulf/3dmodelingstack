# Install Stack3D

Use Python 3.11 or newer. From a checkout or an extracted installer ZIP, run these commands in PowerShell. Choose an empty, user-writable installation directory. The first install needs internet access to resolve Python dependencies. The installer uses uv if available, otherwise venv and pip.

~~~powershell
python install.py --home "$HOME/.stack3d"
$launcher = "$HOME/.stack3d/launch.py"
python -I $launcher doctor
python -I $launcher paths
python -I $launcher self-test
~~~

On Linux, use the same commands with `launcher="$HOME/.stack3d/launch.py"` and quote `"$launcher"`. The wrapper scripts are `install.ps1` and `sh install.sh`. The core includes the MCP server, ten skills and workflow resources. Model weights require separate setup.

## Connect a local agent

For Codex CLI, add `--codex` to the install command. For another stdio client, use the exact command and arguments from `plugin/mcp.json` or import `stack3d-plugin.zip` if the client supports local plugins. Choose one registration method. The plugin contains machine-specific paths. Keep it local and regenerate it after moving the installation.

Restart the client if needed. Confirm that `get_capabilities` and `check_environment` respond. Use `get_guidance("3d-modeling")` for the workflow and `get_guidance("character-guide")` for the detailed pipeline. The previous topic `baseline` remains available for existing clients. Your agent needs access to local files and executables.

## Workspace and checks

Use `doctor` to inspect disk space, GPU availability and missing components. Before creating a project, set the paths for `blender`, `godot`, `install` and `unirig` in `workspace/settings.json`. Use the Godot console executable. Place authorized inputs in `workspace/imports`. Character projects live under `workspace/projects` and general assets under `workspace/jobs`.

With Blender installed, run `python -I $launcher self-test --native` or add `--native` to the installer. With Blender and Godot available, run `python -I $launcher self-test --head-nod` to exercise retargeting, separate head export, seam checks and pose preservation. Both use procedural fixtures. Confirm model inference separately.

On Windows, workers use on-demand Task Scheduler entries under the signed-in user. Disconnecting the client leaves an active worker running. If policy blocks dispatch, inspect the failed attempt. Reconnect with `list_projects` and `get_status`. These calls can reconcile interrupted workers and remove their scheduler entries. Review retained logs before retrying. No request is automatically replayed.

**Windows worker permission prerequisite:** the local MCP host must be allowed to create, start and remove its own on-demand Task Scheduler entries as the signed-in Windows user. Administrator rights are not inherently required. A restricted agent sandbox can deny this operation (`Access denied`, `0x80070005`) even when the models, installer and GPU are configured correctly. Use the host’s supported permission or approval flow for this specific worker operation, or an authorized local MCP host running under the normal user account. Do not disable system security policies or bypass the MCP review gates. After correcting the permission, inspect the recorded failed attempt and retry the pending step through `run_next_step`; no model output from a failed launch is assumed.

## Character generation

Install only the required backends. Allow at least 100 GiB free for the full native Windows GPU route. Actual downloads depend on the cache. Read the component licenses before downloading weights. The runtime directory printed by `paths` contains `guides/character.md`, the pinned sources and the model checksums.

1. For PixelArtistry, check NVIDIA CUDA 12.8 driver support, Git, curl, tar, Visual Studio 2022 C++ Build Tools, Python 3.12 and Blender. Set `install` to an existing compatible installation or provision a new one. Provisioning includes a preflight.
2. Native UniRig requires Windows x64, an NVIDIA driver, Git and uv. Use an absolute path without commas. Provisioning creates a separate Python 3.11 environment and verifies the weights. If migrating from WSL, provision the Windows runtime separately.
3. For secondary motion, configure a trusted Godot 4.8 scene under `physics_projects`. Each scene ID maps to `project` (directory), `scene` (res:// path) and `asset` (absolute GLB path). The scene asset must match the approved file.

~~~powershell
python -I $launcher provision character --python (py -3.12 -c "import sys; print(sys.executable)")
python -I $launcher provision unirig
python -I $launcher doctor
~~~

Resolve missing prerequisites on the target machine. Provisioning does not modify drivers or global execution policy. A complete first install on an empty Windows GPU machine still needs validation.

## Plan a character

For independent glasses, hands or clothing, consult `get_guidance("part-assembly")`. Preserve the camera pose when cropping parts. Supply at least three matching landmarks and check overlap, attachment and motion. Reopen only a rejected part and its dependent assembly. Use the garment part with the cloth stage for editable Blender simulation. Godot physics runs in a separate scene.

Quality `auto` uses available VRAM during planning. Use `preview` for a quick trial, `high` for 25 steps and 2048-pixel textures, or `production` for 4096-pixel textures. If UniRig is unavailable, the planner can offer a Blender humanoid rig that needs joint placement. Explicit model selections stay pinned.

For supported symmetric rigs, `get_status` reports a proposed walk mapping and neck plane or a reason for manual review. With no override, `run_next_step` can use high-confidence inputs. Custom clips require a bone map. Inspect deformation, seam continuity and motion before approval.

## Components and maintenance

See [component configuration](components.md) for existing TRELLIS.2 installations and trusted adapters. Compare a component via `plan_workflow` overrides before promotion with `set_default_component`. Use `rollback_component` to restore the previous selection.

Run only the operation you need. Use the same `--home` for each installer command if you chose a custom location.

~~~powershell
python -I $launcher install-component .\my-model.json
python -I $launcher remove-component my-model
python install.py update
python install.py rollback
python install.py uninstall
~~~

Finish or recover active work and close the client before maintenance. Existing projects pin the runtime version, settings and adapters. Finish them before upgrading or roll back to the matching version to resume. Update any provider commands pointing at the old checkout layout. Uninstall removes managed runtimes and keeps models and workspaces. Remove manually imported plugins in the client. Verify the ZIP checksum against a trusted release source before installation.

### Geometry backend

`workspace/settings.json` defaults to `"remesh_backend": "cumesh"`. Use `"remesh_backend": "cgal"` for a new project only when explicitly choosing the optional GPL CGAL Alpha Wrapping runtime. `stack3d provision character` installs the pinned CGAL package when that setting is selected; direct bootstrap users can pass `-WithCGAL`. Existing projects keep their settings fingerprint. Native Windows and NVIDIA CUDA are still required for the image-generation and texture stages in both routes.

To explicitly use legacy WTiVo, set `"remesh_backend": "wtivo"` and optionally `"wtivo_cpu_limit": 8` in the workspace before provisioning and creating a project. Direct bootstrap users can pass `-WithWTiVo`. The native worker is affinity-limited to the requested logical CPU count (default eight); full-core runs on some hardware can stall. See the measured Windows results in the character guide.

## Optional offline Three.js preview

Run `python launch.py provision threejs` from the installed home (or `stack3d provision threejs` for a source install). This downloads the pinned Three.js 0.180.0 npm archive once and verifies its SHA-256. No Node runtime, web server, model upload or CDN access is needed for playback. Confirm the threejs entry in list_components.

Call `recommend_tools(goal="preview", source_file="character.glb")` for an import, then `preview_glb(source_file="character.glb")`. For a completed character use `preview_glb(job="…")`. Open the returned HTML in a WebGL2 browser. Each file in workspace/previews embeds a full copy of the model and the licensed viewer. Keep it private and delete it when finished. Use self-contained GLBs without Draco, Meshopt or KTX2 requirements. Engine physics and separate project files are outside the GLB.

## Procedural character parts

For the optional ornaments stage, put Node.js and Blender on the worker's PATH (or configure Blender in settings) and run `python launch.py provision threejs` once. The stage uses the same verified archive as preview. Check the three-fit row of list_components. No npm install is required. The built-in generator runs locally without a browser. Ordinary projects and preview-only installations do not require Node. Provision the reference reconstruction backends separately for image inputs.

Use a vision-capable client for automatic inspection. The host agent reads the picture via inspect_reference and submits observations to plan_components. The MCP server does not run its own image classifier. Image projects with procedural details require the built-in PixelArtistry preparation and reviewed clean reference; other generators can be used via an explicitly cleaned static GLB. Existing GLB hosts must be static, upright, facing Blender -Y and free of geometry you intend to replace with an overlay. A mesh import needs separate replacement GLBs for organic parts. Pin blender-humanoid for rigged procedural assemblies. If an ornament carrier is wrong, retry the rig step with an explicit `humanoid.rigid` override for the fitted object; the approved effective binding is retained for motion checks. Use a fresh project for this release. Retain the previous runtime for unfinished pinned jobs.
