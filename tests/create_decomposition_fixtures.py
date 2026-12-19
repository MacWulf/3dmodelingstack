"""Blender fixture construction for native non-humanoid and character tests."""
from pathlib import Path
import sys
import bpy

out = Path(sys.argv[sys.argv.index("--") + 1])
out.mkdir(parents=True, exist_ok=True)

def clear():
    bpy.ops.wm.read_factory_settings(use_empty=True)

def primitive(name, loc, scale, color, sphere=False):
    if sphere:
        bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=8, location=loc)
    else:
        bpy.ops.mesh.primitive_cube_add(size=1, location=loc)
    o = bpy.context.object
    o.name = name
    o.scale = scale
    m = bpy.data.materials.new(name)
    m.diffuse_color = (*color, 1)
    o.data.materials.append(m)

def export(name):
    bpy.ops.export_scene.gltf(filepath=str(out / (name + ".glb")), export_format="GLB")

for tag, scale, accessory, loc in (
    ("portrait", (1.1, .84, 1.24), "visor", (0, -.77, .35)),
    ("robot", (1.4, .8, 1.2), "inspection panel", (0, -.42, .12)),
    ("case", (1.8, 1.1, .75), "handle", (0, -.54, .12)),
):
    clear()
    primitive(tag, (0, 0, 0), scale, (.18, .34, .43), tag == "portrait")
    export(tag + "-control")
    export(tag + "-base")
    clear()
    primitive(accessory, (0, 0, 0), (.95, .18, .28), (.8, .26, .08))
    export(tag + "-part")
