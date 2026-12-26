"""Make a reversible trial by muting one explicitly named animated corrective morph."""
import math
from pathlib import Path
import struct
from export_quality import glb_document
from glb_data import parse_glb_header


def mute_trial(source: Path, output: Path, cfg):
    doc=glb_document(source)
    raw=bytearray(source.read_bytes())
    node_id,= [i for i,n in enumerate(doc['nodes']) if n.get('name')==cfg['mesh'] and 'mesh' in n]
    node=doc['nodes'][node_id]
    mesh=doc['meshes'][node['mesh']]
    names=mesh.get('extras',{}).get('targetNames',[])
    name=cfg['attenuate_morph']
    if not isinstance(name,str) or not name or names.count(name)!=1:
        raise ValueError('Corrective morph name missing or ambiguous')
    if not names or any(len(p.get('targets',[]))!=len(names) for p in mesh['primitives']):
        raise ValueError('Unsupported morph target layout')
    j=names.index(name)
    if any(w[j]!=0 for w in (mesh.get('weights',[0]*len(names)),node.get('weights',[0]*len(names)))):
        raise ValueError('Morph must already be neutral at rest')
    anim,=doc['animations']
    if anim.get('name')!=cfg['clip']:
        raise ValueError('The designated clip is not active')
    ch,=[c for c in anim['channels'] if c['target']=={'node':node_id,'path':'weights'}]
    sampler=anim['samplers'][ch['sampler']]
    out=sampler['output']
    if sampler.get('interpolation','LINEAR')!='LINEAR' or sum(s['output']==out or s['input']==out for s in anim['samplers'])!=1:
        raise ValueError('Only an independent LINEAR weights sampler is supported')
    access=doc['accessors'][out]
    v=access['bufferView']
    if sum(a.get('bufferView')==v for a in doc['accessors'])!=1 or any(x.get('bufferView')==v for x in doc.get('images',[])):
        raise ValueError('Weights must be stored in an independent view')
    if 'sparse' in access or access['componentType']!=5126 or access['type']!='SCALAR':
        raise ValueError('Only dense float weight tracks are supported')
    # Importers may use declared bounds; do not make a declaration stale.
    if 'min' in access or 'max' in access:
        raise ValueError('Weight tracks with explicit bounds are not edited')
    view=doc['bufferViews'][v]
    if view.get('buffer')!=0 or 'byteStride' in view or 'extensions' in view:
        raise ValueError('Unsupported binary weight storage')
    n=len(names)
    count=access['count']
    if count!=n*doc['accessors'][sampler['input']]['count']:
        raise ValueError('Weight count does not match clip samples')
    view_start=view.get('byteOffset',0)
    offset=view_start+access.get('byteOffset',0)
    if offset<0 or offset+4*count>view_start+view['byteLength']:
        raise ValueError('Invalid binary accessor bounds')
    for k,b in enumerate(doc['bufferViews']):
        s=b.get('byteOffset',0)
        if k!=v and b.get('buffer')==0 and s<offset+4*count and s+b['byteLength']>offset:
            raise ValueError('Overlapping binary views')
    _, json_length = parse_glb_header(raw[:20])
    pos=20+json_length
    size,tag=struct.unpack_from('<I4s',raw,pos)
    if tag!=b'BIN\0' or offset+4*count>size or pos+8+size>len(raw):
        raise ValueError('Invalid GLB binary chunk')
    pos+=8+offset
    track=[struct.unpack_from('<f',raw,pos+4*i)[0] for i in range(j,count,n)]
    if not track or abs(track[0])>1e-6 or not all(math.isfinite(x) for x in track) or not any(abs(x)>1e-6 for x in track):
        raise ValueError('The morph must be off at neutral and active during the bend')
    for i in range(j,count,n):
        struct.pack_into('<f',raw,pos+4*i,0.)
    with output.open('xb') as f:
        f.write(raw)
