"""Shared single-clip export for rig actions and shape keys."""
import bpy


def export_action(out, clip_name, animations):
    # Keep actions active in the editable file. Merge named tracks for glTF.
    bpy.ops.wm.save_as_mainfile(filepath=str(out.with_suffix(".blend")))
    for anim in animations:
        action = anim.action
        anim.action = None
        track = anim.nla_tracks.new()
        track.name = clip_name
        track.strips.new(clip_name, int(action.frame_range[0]), action)
    bpy.ops.export_scene.gltf(
        filepath=str(out), export_format="GLB", use_selection=True,
        export_animations=True, export_animation_mode="NLA_TRACKS", export_force_sampling=True,
    )
