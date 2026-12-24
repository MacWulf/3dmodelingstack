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

def expect_outside_failure(before,after,description):
    try:
        audit.verify_unaffected(before,after)
    except ValueError:
        return
    raise AssertionError(description+' escaped audit')

mesh,mat=fixture()
color=mesh.color_attributes.new(name='COLOR_0',type='FLOAT_COLOR',domain='CORNER')
for i in color.data: i.color=(1,0,0,1)
baseline=audit.unaffected(mesh)
for i in color.data: i.color=(0,1,0,1)
expect_outside_failure(baseline,audit.unaffected(mesh),'Outside corner color change')
mesh,mat=fixture(); baseline=audit.unaffected(mesh)
shader=mat.node_tree.nodes.get('Principled BSDF')
shader.inputs['Emission Color'].default_value=(0,1,0,1); shader.inputs['Emission Strength'].default_value=1
expect_outside_failure(baseline,audit.unaffected(mesh),'Emission')
mesh,mat=fixture(); baseline=audit.unaffected(mesh)
mesh.normals_split_custom_set([(1,0,0)]*len(mesh.loops))
expect_outside_failure(baseline,audit.unaffected(mesh),'Custom normals')
mesh,mat=fixture(); baseline=audit.unaffected(mesh); mesh.flip_normals()
expect_outside_failure(baseline,audit.unaffected(mesh),'Reversed winding')
mesh,mat=fixture(); shader=mat.node_tree.nodes.get('Principled BSDF')
tex=mat.node_tree.nodes.new('ShaderNodeTexImage'); tex.image=bpy.data.images.new('tex',width=4,height=4)
mat.node_tree.links.new(tex.outputs['Color'],shader.inputs['Base Color']); baseline=audit.unaffected(mesh)
mat.node_tree.links.remove(shader.inputs['Base Color'].links[0]); mat.node_tree.links.new(tex.outputs['Color'],shader.inputs['Roughness'])
expect_outside_failure(baseline,audit.unaffected(mesh),'Texture channel binding')
print('PASS scoped audit: corner color, emission, customized normals, winding, texture bindings')


# Verify raw handedness on actual GLB bytes, including internally exported
# patch preservation (Blender's re-import alone omits TANGENT).
import tempfile, hashlib, json, shutil, struct, sys
sys.path.insert(0,str(script.parent))
from raw_scope import RawSurface, preserve_or_verify
with tempfile.TemporaryDirectory() as directory:
    folder=Path(directory)
    mesh,mat=fixture(); bsdf=mat.node_tree.nodes.get('Principled BSDF')
    tex=mat.node_tree.nodes.new('ShaderNodeTexImage'); tex.image=bpy.data.images.new('normal',width=4,height=4)
    tex.image.generated_color=(.2,.8,.6,1); tex.image.colorspace_settings.name='Non-Color'; tex.image.pack()
    n=mat.node_tree.nodes.new('ShaderNodeNormalMap'); mat.node_tree.links.new(tex.outputs['Color'],n.inputs['Color']); mat.node_tree.links.new(n.outputs['Normal'],bsdf.inputs['Normal'])
    source=folder/'original.glb'; submitted=folder/'submitted.glb'; req=folder/'patch.json'
    bpy.ops.export_scene.gltf(filepath=str(source),export_format='GLB',export_tangents=True)
    raw=RawSurface(source); assert raw.has_tangents
    digest=hashlib.sha256(source.read_bytes()).hexdigest()
    base=dict(bounds=audit.bounds,joins=[[0,0,-1]],tolerance=.001,original=str(source),budget=12,source_attempt=1,source_digest=digest)
    # First prove an unmodified raw normal-mapped asset is accepted.
    shutil.copyfile(source,submitted)
    req.write_text(json.dumps(dict(base,method='import'))); sys.argv=['smoke','--',str(req)]; audit.main()
    assert json.loads((folder/'patch_report.json').read_text())['unchanged_raw_tangent_corners']==30
    # Flip handedness; orientation and all Blender-visible inputs unchanged.
    changed=RawSurface(source)
    addresses={c[3] for face in changed.faces for c in face if c[3] is not None}
    for addr in addresses:
        w=struct.unpack_from('<f',changed.data,addr+12)[0]; struct.pack_into('<f',changed.data,addr+12,-w)
    submitted.write_bytes(changed.data)
    try:
        audit.main()
    except ValueError as exc:
        assert 'tangent basis changed' in str(exc),exc
    else:
        raise AssertionError('Changed raw tangent handedness escaped audit')
    # Unknown rendering features fail closed before Blender can discard them.
    def alter_json(change):
        doc=json.loads(json.dumps(raw.doc)); change(doc)
        content=json.dumps(doc,separators=(',',':')).encode(); content+=b' ' *((-len(content))%4)
        tail=raw.data[raw.bin-8:]
        submitted.write_bytes(struct.pack('<4sII I4s',b'glTF',2,20+len(content)+len(tail),len(content),b'JSON')+content+tail)
    for change in (lambda d:d['meshes'][0]['primitives'][0]['attributes'].update(_CUSTOM=0),
                   lambda d:d.update(extensionsUsed=['KHR_materials_variants'])):
        alter_json(change)
        try: audit.main()
        except ValueError as exc: assert 'Unsupported rendering' in str(exc),exc
        else: raise AssertionError('Unsupported rendering feature accepted')
    alter_json(lambda d:d['samplers'][0].update(minFilter=9729))
    try: audit.main()
    except ValueError as exc: assert 'texture sampler/binding changed' in str(exc),exc
    else: raise AssertionError('Changed raw texture sampler accepted')
    # Use a valid alternate tangent basis as the immutable source. The
    # internally exported color patch must preserve that handedness rather
    # than replacing it with Blender's recomputed tangent basis.
    alternate=folder/'alternate.glb'; alternate.write_bytes(changed.data)
    altered_source=RawSurface(alternate); altered_source.doc['samplers'][0]['minFilter']=9729; altered_source.write()
    alternate_digest=hashlib.sha256(alternate.read_bytes()).hexdigest()
    req.write_text(json.dumps(dict(base,original=str(alternate),source_digest=alternate_digest,method='patch',remove=False,smooth=0,color=[.3,.5,.7])))
    audit.main(); result=RawSurface(folder/'piece.glb')
    assert preserve_or_verify(RawSurface(alternate),result,base['bounds'])==30
    assert hashlib.sha256(alternate.read_bytes()).hexdigest()==alternate_digest
    assert hashlib.sha256(source.read_bytes()).hexdigest()==digest
    print('PASS actual GLB: unchanged tangent source, adversarial handedness rejected, internal patch tangent preservation')


with tempfile.TemporaryDirectory() as directory:
    folder=Path(directory); req=folder/'patch.json'; audit.bounds=[[-1.1,-1.1,.9],[1.1,1.1,1.1]]
    def patch_file(source):
        digest=hashlib.sha256(source.read_bytes()).hexdigest()
        req.write_text(json.dumps(dict(bounds=audit.bounds,joins=[[0,0,-1]],tolerance=.001,
            original=str(source),budget=12,source_attempt=1,source_digest=digest,
            method='patch',remove=False,smooth=0,color=[.3,.5,.7])))
        sys.argv=['smoke','--',str(req)]; audit.main()
        assert hashlib.sha256(source.read_bytes()).hexdigest()==digest
        return RawSurface(folder/'piece.glb')
    def export(name,tangents=False):
        path=folder/name; bpy.ops.export_scene.gltf(filepath=str(path),export_format='GLB',export_tangents=tangents); return path
    # A legitimate UV float32 V crosses the old rounded-key boundary.
    mesh,mat=fixture(); src=export('uv.glb'); raw=RawSurface(src)
    prim=raw.mesh['primitives'][0]; uv=prim['attributes']['TEXCOORD_0']
    positions=raw.accessor(prim['attributes']['POSITION'],'VEC3',{5126})
    index=next(i for i,p in enumerate(positions) if p[1]<-.9)
    address,fmt=raw.location(uv,index); u,v=struct.unpack_from(fmt,raw.data,address)
    struct.pack_into('<2f',raw.data,address,u,.010005000047)
    src.write_bytes(raw.data); patched=patch_file(src)
    assert preserve_or_verify(RawSurface(src),patched,audit.bounds)==0
    # Large UV change still fails after the numerical tolerance match.
    altered=folder/'uv-adversarial.glb'; shutil.copyfile(src,altered); bad=RawSurface(altered)
    struct.pack_into('<2f',bad.data,address,u,.02); altered.write_bytes(bad.data)
    try: preserve_or_verify(RawSurface(src),RawSurface(altered),audit.bounds)
    except ValueError as exc: assert 'UV' in str(exc),exc
    else: raise AssertionError('Changed outside UV accepted')
    # Missing NORMAL is legitimate flat shading, not missing evidence.
    mesh,mat=fixture(); src=export('implicit-normal.glb'); raw=RawSurface(src)
    raw.mesh['primitives'][0]['attributes'].pop('NORMAL'); raw.write()
    patched=patch_file(src)
    assert preserve_or_verify(RawSurface(src),patched,audit.bounds)==0
    assert any('NORMAL' in p['attributes'] for p in patched.mesh['primitives'])
    wrong=folder/'changed-normal.glb'; shutil.copyfile(folder/'piece.glb',wrong); bad=RawSurface(wrong)
    for primitive in bad.mesh['primitives']:
        idx=primitive['attributes']['NORMAL']
        for i in range(bad.doc['accessors'][idx]['count']):
            at,_=bad.location(idx,i); struct.pack_into('<3f',bad.data,at,1,0,0)
    wrong.write_bytes(bad.data)
    try: preserve_or_verify(RawSurface(src),RawSurface(wrong),audit.bounds)
    except ValueError as exc: assert 'normal/color' in str(exc),exc
    else: raise AssertionError('Changed outside shading accepted')
    # Mixed tangent presence on two primitives sharing the same material:
    # Blender may merge them while importing and export tangent on all faces.
    mesh,mat=fixture(); bsdf=mat.node_tree.nodes.get('Principled BSDF')
    tex=mat.node_tree.nodes.new('ShaderNodeTexImage'); tex.image=bpy.data.images.new('normal',width=4,height=4)
    tex.image.generated_color=(.2,.8,.6,1); tex.image.colorspace_settings.name='Non-Color'; tex.image.pack()
    n=mat.node_tree.nodes.new('ShaderNodeNormalMap'); mat.node_tree.links.new(tex.outputs['Color'],n.inputs['Color']); mat.node_tree.links.new(n.outputs['Normal'],bsdf.inputs['Normal'])
    src=export('mixed.glb',True); raw=RawSurface(src); primitive=raw.mesh['primitives'][0]
    import copy
    ids=[int(x[0]) for x in raw.accessor(primitive['indices'],'SCALAR',{5121,5123,5125})]
    # Alternate triangle groups to put both present and absent tangent faces
    # on the very same exported base material, outside the recolored top.
    a=[v for i in range(0,len(ids),6) for v in ids[i:i+3]]
    b=[v for i in range(3,len(ids),6) for v in ids[i:i+3]]
    other=copy.deepcopy(primitive); primitive['indices']=raw.append_indices(a); other['indices']=raw.append_indices(b)
    other['attributes'].pop('TANGENT'); raw.mesh['primitives'].append(other); raw.write()
    original=RawSurface(src); patched=patch_file(src)
    assert preserve_or_verify(original,patched,audit.bounds)>0
    assert any('TANGENT' in p['attributes'] for p in patched.mesh['primitives'])
    assert any('TANGENT' not in p['attributes'] for p in patched.mesh['primitives'])
    print('PASS native UV quantization, implicit normal equivalence, mixed tangent primitive preservation')
