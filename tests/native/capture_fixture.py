"""Blender-only generated linkage fixture and independent GLB readback."""
import json
from pathlib import Path
import sys

import bpy
from mathutils import Vector


def create(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.object.armature_add(enter_editmode=True)
    rig = bpy.context.object
    bones = rig.data.edit_bones
    bones.remove(bones[0])
    vertices, triangles, groups = [], [], {}
    for i, name in enumerate(("Vane", "Lever", "Rod", "Claw", "Fin")):
        b = bones.new(name)
        b.head = (i if i != 2 else 1, 0, int(i == 2))
        b.tail = b.head + Vector((0, 0, 1))
        if i == 2:
            b.parent = bones["Lever"]
            b.use_connect = True
        offset = len(vertices)
        groups[name] = [offset, offset+1, offset+2]
        vertices.extend((tuple(b.head), tuple(b.tail), tuple(b.tail + Vector((.1, 0, 0)))))
        triangles.append(groups[name])
    bpy.ops.object.mode_set(mode="OBJECT")
    mesh = bpy.data.meshes.new("Shell")
    mesh.from_pydata(vertices, [], triangles)
    uv = mesh.uv_layers.new()
    for i, loop in enumerate(uv.data):
        loop.uv = ((0, 0), (0, 1), (1, 1))[i % 3]
    painted = bpy.data.materials.new("Painted")
    painted.use_nodes = True
    tree = painted.node_tree
    shader = tree.nodes.get("Principled BSDF")
    for name, color in [("Base Color", (.3, .6, .1, 1)), ("Normal", (.5, .5, 1, 1))]:
        image = bpy.data.images.new(name, 4, 4)
        image.generated_color = color
        texture = tree.nodes.new("ShaderNodeTexImage")
        texture.image = image
        output = texture.outputs["Color"]
        if name == "Normal":
            image.colorspace_settings.name = "Non-Color"
            normal = tree.nodes.new("ShaderNodeNormalMap")
            tree.links.new(output, normal.inputs["Color"])
            output = normal.outputs["Normal"]
        tree.links.new(output, shader.inputs[name])
    mesh.materials.append(painted)
    solid = bpy.data.materials.new("Solid")
    solid.diffuse_color = (.35, .1, .2, 1)
    solid.roughness = .65
    mesh.materials.append(solid)
    mesh.polygons[-1].material_index = 1
    obj = bpy.data.objects.new("Shell", mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.parent = rig
    for name, indices in groups.items():
        obj.vertex_groups.new(name=name).add(indices, 1, "REPLACE")
    obj.modifiers.new("Skin", "ARMATURE").object = rig
    obj.shape_key_add(name="Basis")
    obj.shape_key_add(name="Pulse").data[-1].co.x += .4
    obj.shape_key_add(name="Fold").data[1].co.y += .2
    bpy.ops.export_scene.gltf(filepath=str(path), export_format="GLB", export_animations=False)


def sample(count):
    scene = bpy.context.scene
    rig, = [o for o in scene.objects if o.type == "ARMATURE"]
    obj, = [o for o in scene.objects if o.type == "MESH" and o.data.shape_keys]
    result = []
    for frame in range(count):
        scene.frame_set(frame)
        deps = bpy.context.evaluated_depsgraph_get()
        points = [obj.matrix_world @ v.co for v in obj.evaluated_get(deps).data.vertices]
        angles = {b.name: b.matrix_basis.to_quaternion().angle for b in rig.pose.bones}
        angles.update({k.name: k.value for k in obj.data.shape_keys.key_blocks})
        result.append((points, angles))
    return result


def verify(folder):
    plan = json.loads((folder / "layers.json").read_text())
    bpy.ops.wm.open_mainfile(filepath=str(folder / "capture.blend"))
    expected = sample(plan["count"])
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.fps = round(plan["fps"])
    sc.render.fps_base = sc.render.fps / plan["fps"]
    bpy.ops.import_scene.gltf(filepath=str(folder / "capture.glb"))
    # Blender imports GLB timestamps from zero.
    actual = sample(plan["count"])
    error = max(min((p - q).length for q in got[0]) for ref, got in zip(expected, actual) for p in ref[0])
    assert error < .001, error
    for row in plan["layers"]:
        key = row["target"]["name"]
        values = [frame[1][key] for frame in actual]
        assert max(values) - min(values) > .00001, (key, values)
    print(f"Verified {len(actual)} poses including mesh and morph deformation. Peak error {error:.8f}")


op, file = sys.argv[sys.argv.index("--") + 1:]
(create if op == "create" else verify)(Path(file))
