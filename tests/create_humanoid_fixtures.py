"""Create original, differently proportioned humanoids for native regressions."""
import sys
from pathlib import Path
import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "stack3d"))
from blender_worker import export_model, previews


def ellipsoid(center, scale):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=12, location=center)
    bpy.context.object.scale = scale
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)


def limb(a, b, radius):
    start, end = Vector(a), Vector(b)
    axis = end - start
    ellipsoid((start + end) / 2, (radius, radius, axis.length / 2 + radius * .62))
    bpy.context.object.rotation_euler = axis.to_track_quat("Z", "Y").to_euler()


def build(folder, stocky):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    breadth, height, head = (.33, 1.65, .21) if stocky else (.23, 2.05, .155)
    def p(x, z):
        return (x, 0, z * height)
    ellipsoid(p(0, .56), (breadth, breadth * .57, height * .21))
    ellipsoid(p(0, .80), (head, head * .87, head * 1.27))
    limb(p(0, .64), p(0, .78), breadth * .28)
    for side in (-1, 1):
        limb(p(side * breadth * .69, .65), p(side * (breadth + .13), .57), breadth * .28)
        limb(p(side * (breadth + .13), .57), p(side * (breadth + .26), .44), breadth * .23)
        ellipsoid(p(side * (breadth + .28), .43), (.075, .05, .085))
        limb(p(side * breadth * .40, .47), p(side * breadth * .50, .26), breadth * .39)
        limb(p(side * breadth * .50, .26), p(side * breadth * .50, .085), breadth * .30)
        ellipsoid((side * breadth * .50, -.045, height * .07), (breadth * .36, .12, .07))
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.join()
    target = bpy.context.object
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    mesh = target.data
    mesh.remesh_voxel_size = .012
    bpy.ops.object.voxel_remesh()
    palette = ((.06, .25, .48, 1), (.57, .21, .075, 1), (.04, .053, .075, 1),
               (.15, .55, .28, 1)) if stocky else (
        (.18, .13, .36, 1), (.63, .37, .22, 1), (.03, .04, .09, 1), (.71, .31, .035, 1))
    for index, color in enumerate(palette):
        material = bpy.data.materials.new(f"Palette {index}")
        material.use_nodes = True
        material.node_tree.nodes.get("Principled BSDF").inputs["Base Color"].default_value = color
        target.data.materials.append(material)
    for face in target.data.polygons:
        z = face.center.z / height
        face.material_index = 1 if z > .73 else 0 if .42 < z else 3 if .15 < z else 2
    active = bpy.context.view_layer.objects.active
    active.name = "Stocky mechanic" if stocky else "Tall courier"
    folder.mkdir(parents=True, exist_ok=True)
    export_model(folder / "source.glb")
    previews(folder)


if __name__ == "__main__":
    root = Path(sys.argv[sys.argv.index("--") + 1])
    build(root / "mechanic", True)
    build(root / "courier", False)
