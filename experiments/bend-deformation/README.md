# Bend deformation experiments

Reproducible, opt-in experiments only. They are not wired into the main character workflow. No generated characters, stock photos, renders, or third-party add-on code are shipped here. Anatomy photos are qualitative checks, not templates to trace or textures to project.

## Blender-to-Godot replay

Tested with Blender 4.3.2 and Godot 4.8, CPU-only. Install the separate Blender Studio [Pose Shape Keys](https://studio.blender.org/tools/addons/pose_shape_keys) add-on source at revision `b299ac6205b954f8fa01247bf777b52e613c0634` (version 1.0.0, compatible with Blender 4.3). The [upstream repository](https://projects.blender.org/studio/blender-studio-tools) is GPL-3.0-or-later for this add-on. Use the directory **containing** `pose_shape_keys` for `POSE_SHAPE_KEYS_ADDON_PATH`. Do not substitute current upstream main if reproducing with Blender 4.3.

From this directory, in Bash (use an empty scratch output directory outside the repo):

```sh
export POSE_SHAPE_KEYS_ADDON_PATH=/path/to/blender-studio-tools/scripts-blender/addons
OUT=/tmp/bend-deformation-proof
mkdir -p "$OUT"
blender -b -t 6 --python-exit-code 1 --python lab.py -- "$OUT"
blender -b --python-exit-code 1 --python roundtrip.py -- "$OUT"
cp godot/{project.godot,verify.gd} "$OUT/"
godot --headless --path "$OUT" --script res://verify.gd
```

- **Elbow:** the stock two-bone weighting flattens the sample at 90° to 71% of its neutral diameter. Pose Shape Keys transfers an authored target into a corrective shape; a native Blender driver blends it by bone angle. The synthetic example returns to 100% thickness at 90°. This proves the transfer and timing, not anatomical fidelity. The add-on does not synthesize a target for a new character.
- **Foam hose:** a 16-segment B-Bone spreads the bend; the example still lengthens by about 2.5% at the strongest pose. Direct GLB loses the curve. Blender's native Apply as Shape Key preserves it as a baked clip (below 0.01 scene units maximum vertex error at sampled frames). This is not a freely bendable Godot rig.
- **Wrinkles:** the Blender-native material adds localized, pose-driven shading; it is optional and is not preserved by the exported GLB. The earlier Godot shader is saved separately as a prototype. Headless checks verify animation channels, not the shader's rendered appearance.

## Earlier comparison scripts

`earlier/elbow_study.py` reproduces the synthetic geometry/shading controls: original, corrective shape, and wrinkle strength based on angle or compression. Blender takes an output directory after `--`. `earlier/real_sleeve_local.py` repeats the native baseline / Preserve Volume / localized Corrective Smooth comparison for a supplied, compatible clothed GLB; pass the GLB and output directory after `--`. Neither Preserve Volume nor smoothing was a universal improvement. Private production assets are prerequisites for rerunning their exact comparisons and are not included.

## Next comparison

Use the same clothed character and view for a no-correction/control pair. Match anatomical cues, not a particular reference photo: retain the outer elbow point and nearby volume, allow inner compression, and avoid pinching or self-intersections. Compare intermediate angles as well as deep bends. Prefer the Blender workflow unless a test shows a specific gap it cannot fill.
