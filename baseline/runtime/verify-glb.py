"""Verify self-contained static/rigged/animated deliverables, independent of Blender."""
import argparse, json, struct
from pathlib import Path
def inspect(path):
    with path.open('rb') as f:
        magic,version,length=struct.unpack('<4sII',f.read(12))
        if (magic,version,length)!=(b'glTF',2,path.stat().st_size): raise ValueError('Invalid GLB header/length')
        n,kind=struct.unpack('<I4s',f.read(8))
        if kind!=b'JSON': raise ValueError('First GLB chunk is not JSON')
        g=json.loads(f.read(n))
    if any('uri' in b for b in g.get('buffers',[])):raise ValueError('External buffer')
    if any('uri' in i for i in g.get('images',[])):raise ValueError('External texture')
    access=g.get('accessors',[])
    prims=[p for m in g.get('meshes',[]) for p in m['primitives'] if p.get('mode',4)==4]
    triangles=sum(access[p.get('indices',p['attributes']['POSITION'])]['count']//3 for p in prims)
    skinned=sum({'JOINTS_0','WEIGHTS_0'}<=p.get('attributes',{}).keys() for p in prims)
    mats=[{'albedo':'baseColorTexture' in m.get('pbrMetallicRoughness',{}),
           'metal_rough':'metallicRoughnessTexture' in m.get('pbrMetallicRoughness',{}),
           'normal':'normalTexture' in m} for m in g.get('materials',[])]
    return dict(triangles=triangles,materials=mats,skinned_primitives=skinned,skins=len(g.get('skins',[])),animations=[a.get('name','(unnamed)') for a in g.get('animations',[]) if a.get('channels')])
def main():
    a=argparse.ArgumentParser()
    a.add_argument('asset',type=Path);a.add_argument('--rigged',action='store_true');a.add_argument('--animated',action='store_true')
    q=a.parse_args();d=inspect(q.asset); print(json.dumps(d,indent=2))
    if not d['triangles'] or not all(any(m.values()) for m in d['materials']) or not d['materials']: a.error('Missing textured mesh')
    if (q.rigged or q.animated) and not (d['skins'] and d['skinned_primitives']): a.error('Missing skin weights')
    if q.animated and not d['animations']: a.error('Missing animation')
if __name__=='__main__':main()
