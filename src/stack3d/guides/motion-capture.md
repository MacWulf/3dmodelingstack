# Motion capture from local video

Call `get_capabilities`, `check_environment`, then
`recommend_tools(goal="motion-capture", source_file="take.mp4")` and
`get_guidance(topic="motion-capture-guide")`. Check the returned model URLs,
checksums, local presence, operator profiles and video interpreter. Discovery
does no inference or downloads. Presence alone does not confirm compatibility.

## Plan by anatomy

Inspect the actual static, self-contained GLB, rest axes, weights, allowed
ranges, morph names, origins and video rights first. Names below are examples.
Use a single visible performer. Choose only the source channels needed for the
action and the exact target control for each channel. This selects independent
backends on one video clock. For a first measurement omit target_file and all
target objects. Inspect the ranges in motion.json before setting gain and offset.

| Source | Selection and units | Confidence proxy |
| --- | --- | --- |
| `v2.BN_Wing_L_01.x` | MoCapAnything V2 on a prepared skeleton. Exact BVH joint name plus x/y/z, local ZYX rotation components in radians. Prefer for animals and unusual bodies. | Sample present |
| `pose.15.y` | [Pose Lite](https://developers.google.com/edge/mediapipe/solutions/vision/pose_landmarker), human landmarks 0–32, x/y/z in normalized image coordinates | Visibility |
| `hand.Left.8.x` | [Hand](https://developers.google.com/edge/mediapipe/solutions/vision/hand_landmarker), Left or Right, indices 0–20, normalized x/y/z | Handedness score |
| `hand.Right.6.bend` | Unsigned adjacent-segment bend in radians from 3D hand coordinates. Indices 2,3,6,7,10,11,14,15,18,19. | Handedness score |
| `head.x` | [Face](https://developers.google.com/edge/mediapipe/solutions/vision/face_landmarker) transformation matrix, x/y/z Euler components in radians | Face present |
| `face.jawOpen` | Same Face task, exact blendshape category such as mouthPucker or eyeBlinkLeft, unit score | Face present |

Presence means 1 for an available sample. Expression strength is not detection
confidence. Check handedness against actual mirrored footage. Highest handedness
score wins duplicate side labels. Separate tasks can follow different people.
Image x increases right, y down, depth is relative. These are not world-space
IK coordinates. Inspect each side, facing and camera motion. No automatic
axis matching, joint correspondence, identity tracking, phonemes, tongue,
root travel reconstruction or foot locking. This uses separately selectable
tasks instead of a mandatory [Holistic](https://developers.google.com/edge/mediapipe/solutions/vision/holistic_landmarker) bundle.

## MCP arguments

Place inputs in workspace/imports. Use relative filenames. Send the JSON as
arguments to `motion_capture`. For a head and mouth measurement only, use

```json
{"request":{"video_file":"take.mp4","origin":"own recording","license":"authorized private use",
 "tracks":[{"source":"head.x"},{"source":"face.jawOpen"}]}}
```

For one synchronized mechanical linkage clip with two finger controls and
a two-bone IK chain, use the following mapping on the generated smoke rig.
Replace source rights, names, axes, proportions and ranges for your character.

```json
{"request":{"video_file":"take.mp4","target_file":"linkage.glb",
 "origin":"own recording","license":"authorized private use",
 "tracks":[
  {"source":"face.jawOpen","target":{"kind":"morph","mesh":"Shell","name":"Pulse"}},
  {"source":"head.x","target":{"kind":"rotation","name":"Vane","axis":"x"}},
  {"source":"hand.Left.6.bend","gain":0.3,"target":{"kind":"rotation","name":"Claw","axis":"z"}},
  {"source":"hand.Right.6.bend","gain":0.3,"target":{"kind":"rotation","name":"Fin","axis":"z"}},
  {"source":"pose.11.x","gain":0.5,"target":{"kind":"ik","name":"Rod","axis":"x","chain":2}},
  {"source":"pose.15.y","gain":-0.5,"target":{"kind":"ik","name":"Rod","axis":"z","chain":2}}
 ]}}
```

For a single region keep only its rows. For a V2 profile on an Eagle reference,
map the captured wing to a different pivot as follows.

```json
{"request":{"video_file":"flight.mp4","target_file":"linkage.glb","v2_profile":"eagle",
 "origin":"licensed flight footage","license":"research sample",
 "tracks":[{"source":"v2.BN_Wing_L_01.x","minimum":-1.2,"maximum":1.2,
 "target":{"kind":"rotation","name":"Vane","axis":"x"}}]}}
```

A combined request may also include MediaPipe sources where the **same**
video supports them. Avoid driving animal landmarks from human detectors.
For a human V2 body with a detailed face view, give `head.x` priority 10
and the corresponding V2 neck axis priority 0 on the same target axis.
Higher priority wins per sample. Equal priorities on one destination fail.
Each selected component runs once per take.

- Values use `gain * measurement + offset`, then optional minimum and maximum.
  Rotation axes are Blender local XYZ Euler components relative to rest, baked
  to quaternions. IK axes offset the named bone's rest tail in armature space
  in asset units. Specify chain length 1–8 including that bone. Unspecified
  axes are zero. Overlapping IK chains and direct rotations on solved bones
  are rejected. No stretch or pole control. Check reach and elbow flips.
  Morphs use existing Blender mesh object and non-Basis key names, clamped
  to 0–1. Use one rig for bone motion. Existing clips are rejected.
- Use MP4/MOV/AVI/MKV with verifiable constant rate 1–120 fps, 2–4000 frames
  or at most 301 with V2. Trim deliberately. Each detector uses the source
  frame index. V2 writes a nominal 30 Hz BVH even for other rates. A reviewed
  `v2_bvh` import can replace `v2_profile` only for the exact same decoded frames.
  Frame count and ZYX layout are checked. Confirm temporal correspondence yourself.
- `motion.json` version 1 stores fps, integer timestamps_ms from zero and
  named channels with one [finite value, confidence 0–1] or null per frame.
  Raw samples are preserved. For mapped output `min_confidence` defaults to
  0.5. Unwrap angles and interpolate internal holes up to `max_gap` (3 frames)
  before trying lower-priority layers. Remaining holes use `missing` set to
  error (default), hold (previous output required), or neutral (zero).
  Entirely absent destinations fail. Inspect stats and layer usage.
- The synchronous call creates a private capture directory under imports.
  Keep provenance.json (request, source hashes, models and versions), report.json,
  motion.json, layers.json, the editable blend and single-animation GLB together.
  Allow for long CPU runs. Do not retry blindly on client timeout. Check the
  directory and logs. Inspect playback, contact, deformation and timing. Use the
  returned source_file with preview_glb or the animated verification workflow.
  Avoid ground correction on morph clips. Technical checks never grant visual approval.

## Export checks

For mapped output, inspect `appearance.status`, `channels.rotations` and
`channels.morphs` in report.json. The reference is the approved static target.
A solid material can remain solid. Its factors, texture bindings where present,
decoded image content, UVs and assignments to rendered triangles must survive.
Normal-mapped native output requires explicit tangent frames. Check the bake
orientation in directional light even after this passes. The comparison expects
embedded, uncompressed triangle geometry and supported embedded images, stable
object and shape names and the same surface. Reindexing is allowed. A topology
edit needs its own review. Unsupported representations can fail verification.

If strict tangent validation fails despite tangents being exported, use the
reported POSITION accessor and primitive-local sample vertex indices to locate
incident triangles in the rejected GLB. Inspect both geometry and UVs, including
zero-area, nearly collinear or tiny short-edge triangles. A zero tangent can be
caused by a numerically unstable surface even when the exporter is configured
correctly. Do not disable the gate or replace the tangent vectors blindly.
Where local cleanup is justified, use Blender's existing Degenerate Dissolve on
an explicitly selected region of a new source candidate, with a threshold based
on its measured edge lengths and scale. Inspect adjacent faces, UVs, symmetry,
materials, skin weights and shape keys; do not globally dissolve fine details.
Review and approve the repaired source separately before animating. Repeat
import/export and strict tangent checks; an apparently valid first export does
not guarantee a valid second one. If cleanup would change meaningful geometry
or weights, stop and request a more appropriate repair. Keep the original and
compare animations in Godot against approved motion, not just against itself.

Each requested shape is checked on its named object against the packed GLB
weights at the source times. Rotations are checked for joint identity, coverage
and sample layout. Confirm axes, IK reach and motion quality in playback.
For CUDA, select the configured V2 profile and verify `v2.device` in
provenance.json after inference. A supplied BVH cannot demonstrate GPU execution.

## Optional setup and rights

Use only approved, licensed dependencies. Core installation stays model-free.
Set `motion_python` in the operator's workspace/settings.json to the absolute
path of an isolated Python 3.12 interpreter with OpenCV for video and, when
needed, `mediapipe==0.10.32` and `opencv-contrib-python`. A development install
can use `python -m pip install -e ".[capture]"` in its environment. With no
override, the server interpreter is used. Blender must be available for export.

The [MediaPipe code](https://github.com/google-ai-edge/mediapipe/blob/master/LICENSE)
is Apache-2.0. Review the linked Google model cards and applicable terms for
each task and deployment. The code license does not establish redistribution
rights for inputs or weights. After approval, set `download_missing` to true
only on the intended request, or put selected pinned Google float16 v1 task
files under workspace/models/motion. Face is about 3.6 MiB, Hand 7.5 MiB
and Pose Lite 5.6 MiB. The tool checks SHA-256 on download and reuse.
For proxied hosts pass the required HTTPS proxy and CA configuration to the
stdio process. No video or model results are uploaded.

For live V2 use a **trusted operator-owned checkout, environment, config and
reference data**. Upstream imports code, instantiates configured classes and
loads serialized rig caches. Never point settings at untrusted imports.
The revision is an operator declaration. Verify the checkout yourself.
Use [this revision](https://github.com/phongdaot/MocapAnything/tree/c99fb22c2f6001958c73c197065322b98ca0b93b)
and its [custom rig procedure](https://github.com/phongdaot/MocapAnything/blob/c99fb22c2f6001958c73c197065322b98ca0b93b/examples/custom_rig/README.md)
with a base and reference action, reviewed facing and joint labels.

Provision only for a selected V2 route. Use local files at these paths under
the checkout. No V2 model downloads occur during inference.

- [V2 code and checkpoint](https://huggingface.co/kehong/MoCapAnythingV2-weights)
  MIT, checkpoints/video2pos2rot_epoch60.pt, 464 MB.
- [DINOv2 large](https://huggingface.co/facebook/dinov2-large) Apache-2.0,
  facebook/dinov2-large, 1.22 GB. [RMBG-1.4](https://huggingface.co/briaai/RMBG-1.4)
  has separate BRIA non-commercial terms, commercial license required for
  commercial use, briaai/RMBG-1.4, 176 MB. Use config.json, preprocessor_config.json
  and model.safetensors for each. Checksum pins are in capture/v2.py.
- [Demo reference data](https://huggingface.co/datasets/kehong/MoCapAnythingV2-data-sample)
  is for research, with original terms including Truebones restrictions.
  For the Eagle example use demo/data/zoo1030 with species_info_dict.npy,
  cache/__mesh2pose1002_species_scale_cache.pkl, characters_fix_facezplus/Eagle/Eagle_ffs.bvh,
  and Eagle#Eagle-Landing/y0 under bvh (.bvh), bvh_pose and npz_train_image_only (.npz).
  No training dataset required.

Use upstream dependencies in a separate environment. CPU tested with PyTorch
2.7.1, torchvision 0.22.1, transformers 4.51.3, OpenCV, Pillow, numpy, scipy,
matplotlib, scikit-image, trimesh, roma, PyYAML, tqdm, einops and imageio-ffmpeg.
An operator settings fragment for the demo is

```json
{"motion_v2":{"eagle":{"python":"/path/to/v2/python","repo":"/path/to/MocapAnything",
 "revision":"c99fb22c2f6001958c73c197065322b98ca0b93b",
 "config":"demo/configs/demo_zoo.yaml","reference":"Eagle#Eagle-Landing/y0"}}}
```

The adapter uses the pinned V2 batch builder, model and BVH converter.
To support CPU it computes the foreground crop with RMBG and encodes each
frame with DINOv2 on the selected device. Cropping and precision can differ
from the upstream CUDA CLI. Review the result on each new rig.
