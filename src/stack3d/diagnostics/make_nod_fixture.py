import bpy
import sys
import math


def textured(mesh):
    uv = mesh.data.uv_layers.new()
    for loop in mesh.data.loops:
        x, _, z = mesh.data.vertices[loop.vertex_index].co
        uv.data[loop.index].uv = (x + .5, z / 2 + .5)
    mat = bpy.data.materials.new("TestMaterial")
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.new("FixturePixel", width=2, height=2)
    tex.image.pack()
    mat.node_tree.links.new(tex.outputs["Color"], nodes.get("Principled BSDF").inputs["Base Color"])
    mesh.data.materials.append(mat)


def head_nod_fixture(out):
    """Build a reproducible closed test mesh, with a blended neck and no character asset."""
    sc = bpy.context.scene
    rig = bpy.data.objects.new("TestRig", bpy.data.armatures.new("NodRig"))
    sc.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    pelvis = rig.data.edit_bones.new("Body")
    pelvis.head, pelvis.tail = (0, 0, -.8), (0, 0, .32)
    head = rig.data.edit_bones.new("Nod")
    head.head, head.tail, head.parent = (0, 0, .32), (0, 0, .92), pelvis
    bpy.ops.object.mode_set(mode="OBJECT")

    rings = [(-1., .30), (-.55, .38), (.05, .34), (.23, .15),
             (.42, .15), (.58, .28), (.8, .30), (1., .23)]
    n = 12
    verts = [(r * math.cos(j * 2 * math.pi / n),
              r * math.sin(j * 2 * math.pi / n), z) for z, r in rings for j in range(n)]
    faces = [tuple(reversed(range(n))), tuple(range((len(rings)-1)*n, len(rings)*n))]
    for k in range(len(rings)-1):
        for j in range(n):
            a, b = k*n+j, k*n+(j+1)%n
            faces.append((a, b, b+n, a+n))
    data = bpy.data.meshes.new("ClosedFixture")
    data.from_pydata(verts, [], faces)
    data.update()
    mesh = bpy.data.objects.new("ClosedFixture", data)
    sc.collection.objects.link(mesh)
    mesh.parent = rig
    body_group = mesh.vertex_groups.new(name="Body")
    head_group = mesh.vertex_groups.new(name="Nod")
    for i, (_, _, z) in enumerate(verts):
        mix = min(1., max(0., (z-.05)/.53))
        if mix < 1:
            body_group.add([i], 1-mix, "REPLACE")
        if mix > 0:
            head_group.add([i], mix, "REPLACE")
    mesh.modifiers.new("Rig", "ARMATURE").object = rig
    textured(mesh)
    bpy.ops.export_scene.gltf(filepath=out, export_format="GLB", export_animations=False)



bpy.ops.wm.read_factory_settings(use_empty=True)
head_nod_fixture(sys.argv[sys.argv.index("--") + 1])
