"""Run author-pinned Comfy workflows, starting an isolated localhost instance."""
import os,sys,json,time,subprocess,shutil,argparse,socket,urllib.request
from pathlib import Path

import runpy
_process_policy = runpy.run_path(str(Path(__file__).resolve().parents[2] / "process.py"))
hidden_popen = _process_policy["hidden_popen"]
hidden_check_output = _process_policy["hidden_check_output"]
w=Path(os.environ.get('CHARACTER_RUN_DIR','character-run')).resolve()
comfy=Path(os.environ.get('CHARACTER_COMFY_DIR','ComfyUI')).resolve()
src=Path(os.environ.get('CHARACTER_SPLIT_DIR','PixelArtistry-Split-Character')).resolve()
models=os.environ.get('CHARACTER_MODELS_YAML')
def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        return sock.getsockname()[1]
def api(port, route, payload=None):
    url=f'http://127.0.0.1:{port}'+route
    data=json.dumps(payload).encode('utf-8') if payload is not None else None
    r=urllib.request.Request(url,data,{'Content-Type':'application/json'} if data else {})
    try:
        # Comfy validates the complete graph before acknowledging POST /prompt.
        # A cold large graph may exceed the read-only polling timeout.
        # Do not retry an uncertain submission (the isolated server may already have queued it).
        timeout=120 if route=="/prompt" and data is not None else 10
        with urllib.request.urlopen(r,timeout=timeout) as f:return json.load(f)
    except urllib.error.HTTPError as e:
        if e.code < 500: raise RuntimeError(e.read().decode("utf-8","replace")[:2000]) from e
        raise
def session(run, disable=True, cpu=False, remesh=False, wtivo_threads=None):
    run.mkdir(exist_ok=True,parents=True)
    for k in ('input','output','user','temp'):(run/k).mkdir(exist_ok=True)
    port=free_port()
    (run/'port').write_text(str(port))
    cmd=[sys.executable,'-u',str(comfy/'main.py'),'--listen','127.0.0.1','--port',str(port),'--disable-auto-launch','--disable-metadata','--lowvram','--reserve-vram','1.25']
    if remesh:
        private = run / "stack3d-nodes"
        node = private / "stack3d_remesh"
        node.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(__file__).with_name("remesh_node.py"), node / "__init__.py")
        shutil.copyfile(Path(__file__).with_name("cgal_worker.py"), node / "cgal_worker.py")
        shutil.copyfile(Path(__file__).with_name("budget_policy.py"), node / "budget_policy.py")
        shutil.copyfile(Path(__file__).resolve().parents[2] / "process.py", node / "process_policy.py")
        config = run / "stack3d-model-paths.yaml"
        config.write_text(json.dumps({"stack3d": {"custom_nodes": str(private.resolve())}}), encoding="utf-8")
        cmd += ["--extra-model-paths-config", str(config.resolve())]
    if wtivo_threads is not None:
        cmd.insert(2, str(Path(__file__).with_name("comfy_wtivo.py").resolve()))
    if models: cmd+=['--extra-model-paths-config',models]
    if cpu:cmd[cmd.index('--lowvram')]='--cpu'
    if disable:cmd+=['--disable-all-custom-nodes']
    for k in ('input','output','user','temp'):cmd.extend(['--'+k+'-directory',str(run/k)])
    env={**os.environ,'HF_HUB_OFFLINE':os.environ.get('HF_HUB_OFFLINE','1'),'TRANSFORMERS_OFFLINE':os.environ.get('TRANSFORMERS_OFFLINE','1'),'HF_HUB_DISABLE_TELEMETRY':'1','DO_NOT_TRACK':'1','TRITON_CACHE_DIR':str(w/'triton-cache'),'TMP':str(run/'temp'),'TEMP':str(run/'temp')}
    if remesh:
        env.update(STACK3D_REMESH_LOG_DIR=str((run/"remesh").resolve()), PYTHONIOENCODING="utf-8:replace")
    if wtivo_threads is not None:
        env.update(WTIVO_SUBPROCESS="1", STACK3D_WTIVO_LOG_DIR=str((run/"wtivo").resolve()), STACK3D_WTIVO_THREADS=str(wtivo_threads))
    log=(run/'comfy.log').open('w',encoding='utf-8')
    proc=hidden_popen(cmd,cwd=run,env=env,stdout=log,stderr=subprocess.STDOUT)
    start=time.monotonic()
    try:
        while time.monotonic()-start<180:
            if proc.poll() is not None:raise RuntimeError('Comfy quit; see '+log.name)
            try:
                schema=api(port,'/object_info')
                (run/'object-info.json').write_text(json.dumps(schema),encoding='utf-8')
                if remesh and "Stack3DRemesh" not in schema:
                    raise RuntimeError("Stack3D remesh node did not load; see comfy.log")
                if wtivo_threads is not None and "[Stack3D WTiVo] bounded subprocess adapter active" not in (run/"comfy.log").read_text(encoding="utf-8", errors="replace"):
                    raise RuntimeError("WTiVo timeout/affinity adapter did not load")
                return proc,log,port,schema
            except OSError:time.sleep(2)
        raise TimeoutError('Comfy startup')
    except BaseException:
        proc.terminate();log.close();raise
def submit(port,nodes,where,timeout=3600):
    where.mkdir(exist_ok=True)
    (where/'graph.json').write_text(json.dumps(nodes,indent=2),encoding='utf-8')
    stamp=time.monotonic()
    res=api(port,'/prompt',{'prompt':nodes}); pid=res['prompt_id']
    peak=0
    while time.monotonic()-stamp<timeout:
        try:
            v=int(hidden_check_output(['nvidia-smi','--query-gpu=memory.used','--format=csv,noheader,nounits'],text=True).strip())
            peak=max(v,peak)
        except (OSError,ValueError,subprocess.SubprocessError):pass
        try:
            data=api(port,'/history/'+pid).get(pid)
        except (OSError, TimeoutError) as e:
            print(f'History temporarily unavailable; inference left running: {e}',flush=True)
            time.sleep(8)
            continue
        if data:
            (where/'history.json').write_text(json.dumps(data,indent=2),encoding='utf-8')
            final=dict(seconds=round(time.monotonic()-stamp,2),peak_total_vram_mib=peak,status=data['status']['status_str'])
            (where/'summary.json').write_text(json.dumps(final,indent=2),encoding='utf-8');print(final)
            if final['status']!='success':raise RuntimeError(str(data['status'])[:2500])
            return
        time.sleep(2)
    raise TimeoutError('Comfy inference')
def qwen(image=None, spec=None, label="character"):
    run=w/(label+'-qwen')
    if (run/'output'/'split_parts').exists(): raise FileExistsError('Split already exists; choose an empty run or reuse its PNGs')
    proc,log,port,schema=session(run)
    try:
        source=Path(image) if image else src/'examples/source_cyclops.png'
        shutil.copyfile(source,run/'input'/source.name)
        workflow=json.loads(next((src/'workflows').glob('*07b*')).read_text(encoding='utf-8-sig'))
        links={x[0]:[str(x[1]),x[2]] for x in workflow['links']}
        names={'UNETLoader':'unet_name weight_dtype','CLIPLoader':'clip_name type device','VAELoader':'vae_name','QwenImage21Cache':'device dtype','LoadImage':'image _','ImageCrop':'width height x y','TextEncodeQwenImage21':'prompt negative_prompt resolution','KSampler':'seed _ steps cfg sampler_name scheduler denoise','VAEDecode':'','SaveImage':'filename_prefix'}
        nodes={}
        for n in workflow['nodes']:
            t=n['type']
            if t not in names:continue
            i={item['name']:links[item['link']] for item in n.get('inputs',[]) if item.get('link') is not None}
            i.update({k:v for k,v in zip(names[t].split(),n.get('widgets_values') or []) if k!='_'})
            nodes[str(n['id'])]={'class_type':t,'inputs':i}
        for n in nodes.values():
            if n['class_type']=='LoadImage': n['inputs']['image']=source.name
        if spec is not None:
            config=json.loads(Path(spec).read_text(encoding="utf-8-sig"))
            from PIL import Image
            with Image.open(source) as im:
                for part,row in config.items():
                    if part!='body':
                        box=row['crop']
                        if box['x']+box['width']>im.width or box['y']+box['height']>im.height:
                            raise ValueError(f'{part}: crop outside source')
            nodes=configure_split(nodes,config)
        elif image is not None:
            raise ValueError("Custom image requires --spec; the author's fixed crops are for the cyclops only")
        submit(port,nodes,run)
    finally:
        proc.terminate(); proc.wait(timeout=30); log.close()
def configure_split(nodes, config):
    """Keep 07b model and sampling; replace only character framing and per-part instructions."""
    try: from recipes import BUDGETS
    except ImportError: from stack3d.adapters.pixelartistry.recipes import BUDGETS
    if not config or config.keys()-BUDGETS.keys():
        raise ValueError('Unknown or empty part request')
    keep=set()
    by_output={n['inputs']['filename_prefix'].split('/')[-1]:k for k,n in nodes.items() if n['class_type']=='SaveImage'}
    def marked(k):
        if k not in keep:
            keep.add(k)
            for v in nodes[k]['inputs'].values():
                if isinstance(v,list) and len(v)==2 and str(v[0]) in nodes:marked(str(v[0]))
    def chain(k, typ, visited=None):
        visited=set() if visited is None else visited
        if k in visited:return None
        visited.add(k)
        if nodes[k]['class_type']==typ:return nodes[k]['inputs']
        for v in nodes[k]['inputs'].values():
            if isinstance(v,list) and len(v)==2 and str(v[0]) in nodes:
                hit=chain(str(v[0]),typ,visited)
                if hit is not None:return hit
    for part,c in config.items():
        # Reuse an independent 07b crop row for one accessory per isolated worker.
        if part not in by_output and len(config)!=1:
            raise ValueError('Custom parts need their own crop run')
        key=by_output.get(part,by_output['head'])
        nodes[key]['inputs']['filename_prefix']='split_parts/'+part
        prompt=chain(key,'TextEncodeQwenImage21')
        prompt['prompt']=c['prompt']
        if part!='body':
            crop=chain(key,'ImageCrop')
            if not crop:raise ValueError(f'No crop node for {part}')
            for field in ('x','y','width','height'):crop[field]=int(c['crop'][field])
            if min(crop['x'],crop['y'])<0 or min(crop['width'],crop['height'])<=0:raise ValueError('Invalid crop')
        marked(key)
    return {k:v for k,v in nodes.items() if k in keep}

if __name__=='__main__':
    a=argparse.ArgumentParser()
    a.add_argument('--image');a.add_argument('--spec');a.add_argument('--label',default='character')
    opts=a.parse_args()
    if not opts.label.replace('-','').replace('_','').isalnum(): a.error('Invalid label')
    if opts.image and not opts.spec: a.error('--image needs --spec')
    qwen(opts.image,opts.spec,opts.label)
