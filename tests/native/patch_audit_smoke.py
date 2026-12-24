"""Blender-native tests for immutable outside-scope surface semantics."""
import importlib.util
from pathlib import Path
import bpy

script = Path(__file__).resolve().parents[2] / "src/stack3d/engines/blender/patch_part.py"
spec = importlib.util.spec_from_file_location("patch_audit", script)
audit = importlib.util.module_from_spec(spec); spec.loader.exec_module(audit)
audit.bounds = [[-1.1,-1.1,.9],[1.1,1.1,1.1]]

def fixture():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.mesh.primitive_cube_add()
    mesh=bpy.context.object.data
    mat=bpy.data.materials.new('test'); mat.use_nodes=True; mesh.materials.append(mat)
    return mesh,mat

mesh,mat=fixture()
color=mesh.color_attributes.new(name='COLOR_0',type='FLOAT_COLOR',domain='CORNER')
for i in color.data: i.color=(1,0,0,1)
baseline=audit.unaffected(mesh)
for i in color.data: i.color=(0,1,0,1)
assert baseline!=audit.unaffected(mesh), 'Outside corner color change escaped audit'
mesh,mat=fixture(); baseline=audit.unaffected(mesh)
shader=mat.node_tree.nodes.get('Principled BSDF')
shader.inputs['Emission Color'].default_value=(0,1,0,1); shader.inputs['Emission Strength'].default_value=1
assert baseline!=audit.unaffected(mesh), 'Emission escaped audit'
mesh,mat=fixture(); baseline=audit.unaffected(mesh)
mesh.normals_split_custom_set([(1,0,0)]*len(mesh.loops))
assert baseline!=audit.unaffected(mesh), 'Custom normals escaped audit'
mesh,mat=fixture(); baseline=audit.unaffected(mesh); mesh.flip_normals()
assert baseline!=audit.unaffected(mesh), 'Reversed winding escaped audit'
mesh,mat=fixture(); shader=mat.node_tree.nodes.get('Principled BSDF')
tex=mat.node_tree.nodes.new('ShaderNodeTexImage'); tex.image=bpy.data.images.new('tex',width=4,height=4)
mat.node_tree.links.new(tex.outputs['Color'],shader.inputs['Base Color']); baseline=audit.unaffected(mesh)
mat.node_tree.links.remove(shader.inputs['Base Color'].links[0]); mat.node_tree.links.new(tex.outputs['Color'],shader.inputs['Roughness'])
assert baseline!=audit.unaffected(mesh), 'Texture channel binding escaped audit'
print('PASS scoped audit: corner color, emission, customized normals, winding, texture bindings')
