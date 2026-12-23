def substitute_remesh(data, backend, target, report_name, resolution=1024, wtivo_cpu_limit=8):
    """Replace only pinned geometry stages; retain UV, bake, texture and export."""
    nodes = {n['id']: n for n in data['nodes']}
    expected = {327: 'WTiVoNativeMeshToMesh', 328: 'LODTailorTheMeshTrimmer', 335: 'LODTailorTheMeshTrimmer', 333: 'MeshToFile3D', 337: 'UnwrapMesh', 342: 'WTiVoFastMergeByDistance'}
    if any(nodes.get(k, {}).get('type') != t for k, t in expected.items()):
        raise ValueError('Pinned geometry graph changed')
    if backend not in ('cumesh', 'cgal', 'wtivo'):
        raise ValueError('Unknown remesh backend')
    node = nodes[327]
    if backend == 'wtivo':
        if type(wtivo_cpu_limit) is not int or not 1 <= wtivo_cpu_limit <= 64:
            raise ValueError('WTiVo CPU limit must be 1..64')
        v = node['widgets_values']
        v[0] = v[1] = resolution
        if report_name == 'body':
            v[2] = 6_000_000
        v[6] = wtivo_cpu_limit
        nodes[335]['widgets_values'][1] = target
    else:
        node.update(type='Stack3DRemesh', title='Stack3D geometry reconstruction and optimization', properties={'Node name for S&R': 'Stack3DRemesh'}, widgets_values=[backend, 1024, target, report_name], outputs=[{'name': 'dense_mesh', 'type': 'MESH', 'links': []}, {'name': 'optimized_mesh', 'type': 'MESH', 'links': []}])
    # Fast Merge also translated Bake Forger's legacy file wrapper. Keep a
    # byte-preserving File3D bridge, not its adaptive geometry mutation.
    incoming = [l for l in data['links'] if l[3] == 342]
    if len(incoming) != 1 or incoming[0][1:5] != [341, 0, 342, 0]:
        raise ValueError('Pinned bake-to-texture link changed')
    nodes[342].update(type='Stack3DBakedFile', title='Stack3D lossless GLB bridge', properties={'Node name for S&R':'Stack3DBakedFile'}, inputs=[{'name':'file','type':'FILE_3D_GLB','link':incoming[0][0]}], widgets_values=[], outputs=[{'name':'glb','type':'FILE_3D_GLB','links':[]}])
    links = []
    for link in data['links']:
        link = list(link)
        if backend != "wtivo" and link[3] in (328, 335):
            continue
        if backend != "wtivo" and link[1] in (328, 335):
            link[2] = int(link[1] == 335)
            link[1] = 327
        links.append(link)
    removed = (329,) if backend == 'wtivo' else (328, 335, 329)
    data['nodes'] = [n for n in data['nodes'] if n['id'] not in removed]
    data['links'] = links
    for n in data['nodes']:
        for i, out in enumerate(n.get('outputs', [])):
            out['links'] = [x[0] for x in links if x[1] == n['id'] and x[2] == i] or None
    dense = [328, 0, 333, 0] if backend == "wtivo" else [327, 0, 333, 0]
    low = [335, 0, 337, 0] if backend == "wtivo" else [327, 1, 337, 0]
    if not any(x[1:5] == dense for x in links) or not any(x[1:5] == low for x in links):
        raise ValueError('Dense/optimized output wiring changed')
    return data

def compile_upstream(d,schema):
    links={l[0]: [str(l[1]),l[2]] for l in d['links']}
    node_ids={str(n['id']) for n in d['nodes'] if n['mode']==0 and n['type'] in schema}
    api_graph={}
    for n in d['nodes']:
        k=str(n['id']); t=n['type']
        if k not in node_ids:
            if n['mode']==0 and t not in ('Note','MarkdownNote'):
                raise ValueError(f'Missing active node {t}')
            continue
        def add(kind):
            rows=schema[t]['input'].get(kind,{})
            names=schema[t].get('input_order',{}).get(kind,list(rows))
            return [(name,rows[name]) for name in names]
        inputs={}
        fields=add('required')+add('optional')
        inputs.update({v['name']:links[v['link']] for v in n.get('inputs',[]) if v.get('link') is not None and links[v['link']][0] in node_ids})
        names=[]
        vals=n.get('widgets_values') or []
        for field,row in fields:
            ty=row[0]
            options=row[1] if len(row)>1 else {}
            if isinstance(ty,list) or ty in ('STRING','INT','FLOAT','BOOLEAN','COMBO','COLOR','LOAD_3D'):
                if not options.get('forceInput'):
                    names.append(field)
                    if options.get('control_after_generate'):names.append('_ui')
        if t in ('LoadImage','SaveGLB'):names.append('_ui')
        if len(vals)>len(names):raise ValueError((k,t,names,vals))
        req=dict(add('required'))
        for field,row in fields:
            if field not in inputs and len(row)>1 and 'default' in row[1]:
                inputs[field]=row[1]['default']
        for field,v in zip(names,vals):
            if field not in ('_ui',) and not any(link.get('name')==field and link.get('link') is not None and links[link['link']][0] in node_ids for link in n.get('inputs',[])):
                inputs[field]=v
        missing=set(req)-inputs.keys()
        if missing:raise ValueError((k,t,missing))
        api_graph[k]={'class_type':t,'inputs':inputs}
    if set(['327','333','337','341','342','358','364','387','388','386'])-api_graph.keys():raise ValueError('Core 08 nodes missing')
    return api_graph
