import argparse, importlib.util, json, shutil
from pathlib import Path
import os
from recipes import BUDGETS, PROFILES, apply_texture
from split import session, submit, src, w
from PIL import Image

B=Path(os.environ.get('CHARACTER_BLENDER','blender.exe'))
PARTS={k: (1536,n,.0015) if k=='body' else (1024,n,.005) for k,n in BUDGETS.items()}

def workflow(part, filename, reduced=False, character="character", body_1024=False):
    T=next((src/'workflows').glob('*08*'))
    data=json.loads(T.read_text(encoding='utf-8-sig'))
    size, tris, voxel = PARTS[part]
    if part=='body' and body_1024: size=1024
    for node in data['nodes']:
        k=node['id']; v=node.get('widgets_values')
        if k==122: v[0]=filename
        elif k==324: v[0]=B.as_posix()
        elif k==94: v[0]=str(size)
        elif k==325: v[1]=size
        elif k==327:
            v[0]=v[1]=size
            if reduced and part=="body":v[2]=6000000
        elif k==335: v[1],v[10]=tris,voxel
        elif k in (343,386,361,362,366,367): v[0]=v[0].replace('PixelArtistry_part',character+'_'+part)
    return data

def execute(parts, prepare=False, reduced=False, character="character", body_1024=False, preset=None,variation=0):
    if importlib.util.find_spec('trimesh') is None:
        raise RuntimeError('WTiVo subprocess needs trimesh: install the pinned src/stack3d/adapters/pixelartistry/windows-lock.txt before generation.')
    run=w/('preflight-08' if prepare else character+'-08'); proc,log,port,schema=session(run,False,cpu=prepare,wtivo=True)
    try:
        # Ensure all active upstream dependencies registered before submission.
        needed={'MeshReconstructWithQuad','MemoryCleaner','WTiVoNativeMeshToMesh','LODTailorTheMeshTrimmer','LODTailorBakeForger','WTiVoFastMergeByDistance','UTXGenerateTextureViewsV23','UTXApplyMaterials','UTXFastSurfaceTextureBaker','UTXConfigureRuntime','UnetLoaderGGUF','CLIPLoaderGGUF'}
        absent=needed-schema.keys()
        if absent:raise RuntimeError('missing upstream nodes: '+str(absent))
        from graph_compile import compile_upstream
        for part in parts:
            if not prepare and list((run/'output/3d').glob(f"{character}_{part}_final_*.glb")):
                raise FileExistsError(f"Final {part} already exists. Skip it or use a new run.")
            where=run/(part+('-reduced' if reduced else ''))
            where.mkdir(exist_ok=True)
            name=part+'.png'
            if prepare:
                Image.new('RGB',(64,64),'white').save(run/'input'/name)
            else:
                images=list((w/(character+'-qwen/output/split_parts')).glob(part+'_*.png'))
                if len(images)!=1: raise RuntimeError(f'{part}: expected one new image, found {images}')
                shutil.copyfile(images[0],run/'input'/name)
            data=workflow(part,name,reduced,character,body_1024)
            (where/'workflow.json').write_text(json.dumps(data,indent=2),encoding='utf-8')
            graph=compile_upstream(data,schema)
            if preset:apply_texture(graph,preset,variation)
            (where/'graph.json').write_text(json.dumps(graph,indent=2),encoding='utf-8')
            print(part,'compiled',len(graph),flush=True)
            if not prepare:
                old=set((run/"wtivo").glob("*/attempts.jsonl"))
                try:
                    submit(port,graph,where)
                finally:
                    logs=sorted(set((run/"wtivo").glob("*/attempts.jsonl"))-old)
                    evidence=[json.loads(line) for path in logs for line in path.read_text(encoding="utf-8").splitlines()]
                    (where/"wtivo.json").write_text(json.dumps(evidence,indent=2),encoding="utf-8")
    finally:
        proc.terminate();proc.wait(timeout=30);log.close()

if __name__=='__main__':
    a=argparse.ArgumentParser()
    a.add_argument('--prepare',action='store_true')
    a.add_argument('--reduced',action='store_true')
    a.add_argument('--character',default='character')
    a.add_argument('--variation',type=int,default=0)
    a.add_argument('--quality',choices=list(PROFILES))
    a.add_argument('parts',nargs='*',default=['body','head','loincloth','arm','leg'])
    a.add_argument('--body-1024',action='store_true')
    q=a.parse_args()
    if not q.character.replace('-','').replace('_','').isalnum(): a.error('Invalid character label')
    if set(q.parts)-PARTS.keys():a.error("Unknown part")
    execute(q.parts,q.prepare,q.reduced,q.character,q.body_1024,q.quality,q.variation)
