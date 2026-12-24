import argparse, importlib.util, json, shutil
from pathlib import Path
import os
from recipes import BUDGETS, PROFILES, apply_texture, resolve_budget
from split import session, submit, src, w
from graph_compile import substitute_remesh, record_final_budget
from PIL import Image

B=Path(os.environ.get('CHARACTER_BLENDER','blender.exe'))
PARTS={k: (1536 if k=='body' else 1024,n) for k,n in BUDGETS.items()}

def workflow(part, filename, character="character", body_1024=False, backend="cumesh", wtivo_cpu_limit=8, triangle_budget=None, max_triangle_budget=None):
    T=next((src/'workflows').glob('*08*'))
    data=json.loads(T.read_text(encoding='utf-8-sig'))
    size, _ = PARTS[part]
    tris, maximum = resolve_budget(part, backend, triangle_budget, max_triangle_budget)
    if part=='body' and body_1024: size=1024
    for node in data['nodes']:
        k=node['id']; v=node.get('widgets_values')
        if k==122: v[0]=filename
        elif k==324: v[0]=B.as_posix()
        elif k==94: v[0]=str(size)
        elif k==325: v[1]=size
        elif k==335 and backend=="wtivo": v[10]=.0015 if part=="body" else .005
        elif k in (343,386,361,362,366,367): v[0]=v[0].replace('PixelArtistry_part',character+'_'+part)
    return substitute_remesh(data, backend, tris, part, size, wtivo_cpu_limit, maximum)

def execute(parts, prepare=False, character="character", body_1024=False, preset=None,variation=0, backend="cumesh", wtivo_cpu_limit=8, triangle_budget=None, max_triangle_budget=None):
    if (triangle_budget is not None or max_triangle_budget is not None) and len(parts) != 1:
        raise ValueError("Specify budgets for one component at a time")
    dependency = {"cumesh":"cumesh", "cgal":"CGAL", "wtivo":"trimesh"}[backend]
    if importlib.util.find_spec(dependency) is None:
        raise RuntimeError(f"Missing {dependency}; provision the selected remesh backend first.")
    run=w/('preflight-08' if prepare else character+'-08'); proc,log,port,schema=session(run,False,cpu=prepare,remesh=True,wtivo_threads=wtivo_cpu_limit if backend=="wtivo" else None)
    try:
        # Ensure all active upstream dependencies registered before submission.
        needed={'MeshReconstructWithQuad','MemoryCleaner','Stack3DRemesh','Stack3DBakedFile','LODTailorBakeForger','UTXGenerateTextureViewsV23','UTXApplyMaterials','UTXFastSurfaceTextureBaker','UTXConfigureRuntime','UnetLoaderGGUF','CLIPLoaderGGUF'}
        if backend=="wtivo": needed.update({"WTiVoNativeMeshToMesh", "LODTailorTheMeshTrimmer"})
        absent=needed-schema.keys()
        if absent:raise RuntimeError('missing upstream nodes: '+str(absent))
        from graph_compile import compile_upstream
        for part in parts:
            if not prepare and list((run/'output/3d').glob(f"{character}_{part}_final_*.glb")):
                raise FileExistsError(f"Final {part} already exists. Skip it or use a new run.")
            where=run/part
            where.mkdir(exist_ok=True)
            name=part+'.png'
            if prepare:
                Image.new('RGB',(64,64),'white').save(run/'input'/name)
            else:
                images=list((w/(character+'-qwen/output/split_parts')).glob(part+'_*.png'))
                if len(images)!=1: raise RuntimeError(f'{part}: expected one new image, found {images}')
                shutil.copyfile(images[0],run/'input'/name)
            data=workflow(part,name,character,body_1024,backend,wtivo_cpu_limit,triangle_budget,max_triangle_budget)
            (where/'workflow.json').write_text(json.dumps(data,indent=2),encoding='utf-8')
            graph=compile_upstream(data,schema)
            if preset:apply_texture(graph,preset,variation)
            (where/'graph.json').write_text(json.dumps(graph,indent=2),encoding='utf-8')
            print(part,'compiled',len(graph),flush=True)
            if not prepare:
                if (where/"remesh.json").exists() or (run/"remesh"/(part+".json")).exists():
                    raise FileExistsError("Existing remesh evidence; start a fresh run")
                prior=set((run/"wtivo").glob("*/attempts.jsonl"))
                try:
                    submit(port,graph,where)
                finally:
                    if backend=="wtivo":
                        logs=sorted(set((run/"wtivo").glob("*/attempts.jsonl"))-prior)
                        attempts=[json.loads(line) for path in logs for line in path.read_text(encoding="utf-8").splitlines()]
                        record={"backend":"wtivo","target_triangles":resolve_budget(part,backend,triangle_budget,max_triangle_budget)[0],"logical_cpu_limit":wtivo_cpu_limit,"attempts":attempts}
                        if attempts:
                            (where/"remesh.json").write_text(json.dumps(record,indent=2),encoding="utf-8")
                    else:
                        evidence=run/"remesh"/(part+".json")
                        if evidence.exists():
                            shutil.copyfile(evidence,where/"remesh.json")
                if not (where/"remesh.json").exists():
                    raise RuntimeError("Missing remesh evidence")
                final = list((run/"output/3d").glob(f"{character}_{part}_final_*.glb"))
                if len(final)!=1:
                    raise RuntimeError("Expected exactly one final exported GLB")
                print("[Stack3D final budget]",json.dumps(record_final_budget(where/"remesh.json",final[0])),flush=True)
    finally:
        proc.terminate();proc.wait(timeout=30);log.close()

if __name__=='__main__':
    a=argparse.ArgumentParser()
    a.add_argument('--prepare',action='store_true')
    a.add_argument('--backend',choices=['cumesh','cgal','wtivo'],default='cumesh')
    a.add_argument('--wtivo-cpu-limit',type=int,default=8)
    a.add_argument('--triangle-budget',type=int)
    a.add_argument('--max-triangle-budget',type=int)
    a.add_argument('--character',default='character')
    a.add_argument('--variation',type=int,default=0)
    a.add_argument('--quality',choices=list(PROFILES))
    a.add_argument('parts',nargs='*',default=['body','head','loincloth','arm','leg'])
    a.add_argument('--body-1024',action='store_true')
    q=a.parse_args()
    if not q.character.replace('-','').replace('_','').isalnum(): a.error('Invalid character label')
    if set(q.parts)-PARTS.keys():a.error("Unknown part")
    if not 1<=q.wtivo_cpu_limit<=64:a.error("WTiVo CPU limit must be 1..64")
    execute(q.parts,q.prepare,q.character,q.body_1024,q.quality,q.variation,q.backend,q.wtivo_cpu_limit,q.triangle_budget,q.max_triangle_budget)
