"""Run inside Blender against the saved sample .blend to check its walk keys.

blender --background Penguin-animated.blend --python-exit-code 2 --python baseline/tests/check_walk.py
"""
from itertools import pairwise
import bpy
from mathutils import Quaternion

scene = bpy.context.scene
rig, = [o for o in scene.objects if o.type == "ARMATURE"]
action = rig.animation_data.action
bag = action.layers[0].strips[0].channelbag(rig.animation_data.action_slot)
curves = {}
for curve in bag.fcurves:
    if curve.data_path.endswith(".rotation_quaternion"):
        curves.setdefault(curve.data_path, {})[curve.array_index] = curve

assert len(curves) >= 15, f"Expected keyed bones, got {len(curves)}"
times = range(scene.frame_start, scene.frame_end + 1)
for name, channels in curves.items():
    def at(t):
        return Quaternion([channels[i].evaluate(t) for i in range(4)]).normalized()

    for a, b in pairwise(times):
        first, last = at(a), at(b)
        assert first.dot(last) >= 0, (name, a, "quaternion sign changed")
        angle_limit = first.rotation_difference(last).angle + 0.1
        for frac in (0.25, 0.5, 0.75):
            assert first.rotation_difference(at(a + frac)).angle <= angle_limit, (
                name, a + frac, "interpolated rotation overshot the key poses"
            )

print(f"Walk interpolation PASS: {len(curves)} joints, {len(times)} frames")
