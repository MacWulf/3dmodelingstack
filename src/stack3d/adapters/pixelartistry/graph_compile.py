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
    if set(['327','335','341','358','364','387','388','386'])-api_graph.keys():raise ValueError('Core 08 nodes missing')
    return api_graph
