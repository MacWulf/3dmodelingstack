# Optional secondary motion in Godot

After rigging, retargeting and approving the base animation, opt in only where a part needs independent motion. Keep the approved GLB unchanged. The character's Godot wrapper scene, profile and engine settings own the simulation; a GLB export does not package it. This is report-only, independent of joint correction, and does not change the default generation flow.

## Wire a project

1. Use Godot 4.8 and Jolt for cloth. Import your existing animated asset into your game project normally. Work in a separate review scene with no gameplay, project side effects or scripts that drive the same nodes.
2. Copy [secondary_motion.gd](../engines/godot/secondary_motion.gd) and the [version 1 profile template](../resources/templates/secondary-motion.template.json) into the project. Make a plain `Node` named `SecondaryMotion` a direct child of the wrapper scene; attach the script and assign its `profile_path`. All profile node paths are relative to that node. Start with `enable_on_ready` off. After visual review, enable it explicitly in the intended runtime scene, or call `prepare()` and `set_effects()` from the scene's own controller. If using the API, call `update_pins()` once per physics tick after moving the anchors; after teleporting or hard-cutting a pose, reset the spring simulator and reinitialize or reload the cloth in a settled pose rather than dragging live pins across the world.
3. For each spring, map a non-overlapping root-to-tip bone chain. Tune stiffness and drag independently; accessory, hair and ear should not share a preset just because they use the same solver. Check that the selected skeleton/root driver actually excites each chain and that faster steps or a turn do not produce unintended motion. See [SpringBoneSimulator3D](https://docs.godotengine.org/en/4.8/classes/class_springbonesimulator3d.html).
4. For cloth, author a separate, low-cost indexed triangle mesh with one surface and no editor pins. Set the `SoftBody3D` node `top_level` and leave its world transform at identity. Author the rest geometry with the scene and anchors aligned to the reviewed clip's first pose. Map selected pinned vertex IDs to directly animated `Node3D` anchors or directly to following `BoneAttachment3D` nodes on authored bones, not spring-deformed bones. The review binds after applying the first frame; if starting runtime manually, apply the matching pose before calling `prepare()`. Map unique *free* hem vertices for the settling metric. The profile owns collision masking; select one or more enabled unit-scale spheres on dedicated `AnimatableBody3D` layers, with `sync_to_physics` off, and animate their parent transforms in the same clip. Leave the cloth pressure at zero for open cloth; use appropriate two-sided display material. See [SoftBody3D](https://docs.godotengine.org/en/4.8/classes/class_softbody3d.html) and [pinned-point moves](https://docs.godotengine.org/en/stable/classes/class_physicsserver3d.html#class-physicsserver3d-method-soft-body-move-point). Omit `cloth` or `springs` if you do not need that effect.
5. Give the review scene one explicit non-looping clip with start, stop and turn, plus a still hold through the end. Use `stop_seconds` to mark the final stop and allow settling time. The review driver uses manual animation sampling; animated bodies and anchors must be driven directly by this clip. An existing spring modifier on the reviewed skeleton and editor-authored cloth pins are rejected to avoid running two drivers.

## Run the A/B before enabling

From an character run, use the same run arguments and pass the Godot console binary:

```powershell
& $runner @runArgs -Stage secondary-physics -Godot $godot -PhysicsProject $godotProject -PhysicsScene 'res://physics-review.tscn' -PhysicsHz 60 -ReviewEvidence "$run/physics-60.json"
& $runner @runArgs -Stage secondary-physics -Godot $godot -PhysicsProject $godotProject -PhysicsScene 'res://physics-review.tscn' -PhysicsHz 120 -ReviewEvidence "$run/physics-120.json"
```

The cross-platform equivalent, from the repository root with an already imported Godot review project:

```bash
repo="$PWD"
godot --headless --fixed-fps 60 --path /path/to/project \
  --script "$repo/src/stack3d/engines/godot/check_secondary_motion.gd" -- \
  res://physics-review.tscn /path/to/new-evidence.json 60
```

Both passes use the same animation, from fresh scene instances. The control keeps the cloth solver and moving pins active but excludes the configured solid contacts in both directions while retaining its layer for Area3D forces, and leaves the spring modifier off. The candidate uses native Jolt contact and SpringBone. The report measures maximum sphere-to-triangle penetration, frames over the chosen threshold, pinned-point drift and initial pin shift, late hem speed, and world-space spring tip movement relative to the control. The default 5 mm threshold is a starting point for meter-scale fixtures, not a universal target. The output is always **review**. Check matched playbacks by eye for silhouette, contact, and settling before keeping anything. Contacts with unconfigured body parts, capsule/mesh collision, visual shading, self-collision, the joint gate and multi-character performance are not certified by this report. Never overwrite an earlier report or use one as an automatic approval.

Character-independent test (a generated sphere, cloth rectangle and three-bone chain; it does not store a scene or render in Git):

```bash
bash tests/native/test_secondary_motion.sh
```

Keep generated assets, review profiles specific to a character, runtime captures and results outside this repository.
