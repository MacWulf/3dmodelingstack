# Verification

From the repository root in an isolated Python 3.11 or 3.12 environment, run the following commands. The first dependency install and clean installer check require package index access. No model or provider account is required.

~~~sh
python -m pip install -e ".[dev]"
python -m unittest discover -s tests -v
python scripts/package.py
python tests/distribution_smoke.py
~~~

The offline suite covers project recovery, adapter selection, MCP requests and annotations, geometry validation, motion policy, PartCrafter export and WTiVo retries. Windows runs the Task Scheduler and taskkill checks. The installer check verifies the ZIP checksum, installs outside the checkout, starts the generated stdio plugin, checks guidance and tools, updates the installation, then uninstalls while preserving an import.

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

The head nod uses a procedural rig. It exercises animation, a separately skinned head, the neck seam, and Godot pose preservation. The asset check reopens a Blender file, inspects LODs and verifies existing animation. The parts check covers assembly, a humanoid fallback and cloth. Visual approval still requires playback.

## Release checks on target hardware

Use a fresh Windows installation for the native GPU route. Provision the pinned dependencies, run an authorized reference through generation, rigging, animation, split and export, inspect every review checkpoint, and repeat the installed checks outside the checkout. Run `python tests/installed_worker_disconnect.py <install-home>` against a disposable Windows installation to exercise worker recovery. Record the revision, environment, component versions and results in the pull request. Keep generated assets, logs and private inputs out of Git.
