"""Reproducible context measurements; never calls a Studio service or generation model.

Development dependency: tiktoken. Tokenizer vocabulary files may download on first use.
"""
from __future__ import annotations

import argparse
import importlib.metadata
import json
from pathlib import Path
import subprocess
import sys
import types

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def measure(base='79af441be9d0760f02b2a91b9cef373126377905'):
    import tiktoken
    from studio_mcp import server as current
    encodings = {name:tiktoken.get_encoding(name) for name in ('cl100k_base','o200k_base')}

    def size(text):
        return {'utf8_bytes':len(text.encode()), 'characters':len(text),
                'tokens':{name:len(enc.encode(text)) for name,enc in encodings.items()}}

    def old(path):
        return subprocess.check_output(['git','show',f'{base}:{path}'],cwd=ROOT,encoding='utf-8')

    baseline = types.ModuleType('baseline_mcp_measurement')
    baseline.__file__ = str(ROOT/'studio_mcp/server.py')
    exec(compile(old('studio_mcp/server.py'), baseline.__file__, 'exec'), baseline.__dict__)
    schemas = {}
    for name,tools in [('baseline_full',baseline.TOOLS),('updated_full',current.TOOLS),('updated_slim',current.tools_for_profile('slim'))]:
        schemas[name] = {'tools':len(tools), **size(canonical(tools))}
    skills = {}
    for name in ('game-asset-studio','2d-game-art-direction','godot4-2d-polish-and-shaders'):
        path=f'skills/{name}/SKILL.md'
        refs=sorted((ROOT/'skills'/name/'references').glob('*.md'))
        baseline_refs = subprocess.check_output(['git','ls-tree','-r','--name-only',base,'--',f'skills/{name}/references'],
                                                cwd=ROOT, encoding='utf-8').splitlines()
        skills[name]={'baseline_entry':size(old(path)), 'updated_entry':size((ROOT/path).read_text(encoding='utf-8')),
                      'baseline_reference_library':size('\n'.join(old(p) for p in baseline_refs if p.endswith('.md'))),
                      'updated_reference_library':size('\n'.join(p.read_text(encoding='utf-8') for p in refs))}
    history=[{'job_id':f'completed_{i}', 'status':'complete', 'kind':'stills', 'project_id':'demo',
              'items_total':4,'items_done':4,'created_at':1000+i,'ended_at':1100+i,
              'manifest_path':f'output/studio_jobs/completed_{i}/manifest.json',
              'summary_path':f'output/studio_jobs/completed_{i}/batch_summary.json',
              'extra_args':['--quality','standard']} for i in range(12)]
    pending=[{'job_id':f'pending_{i}','status':'queued','kind':'stills','project_id':'demo',
              'items_total':4,'extra_args':['--quality','standard'],'manifest_path':f'output/studio_jobs/pending_{i}/manifest.json'} for i in range(27)]
    running={'job_id':'active','status':'running','running':True,'stage':'generate',
             'log_tail':['[Batch:stills] item 1/4; waiting for output']*30}
    scenarios=[('studio_busy','get_studio_status',{},running,history+pending+[running]),
               ('job_busy','get_job_status',{},running,history+pending+[running]),
               ('requested_terminal','get_job_status',{'job_id':'completed_0'},running,history+pending+[running]),
               ('studio_idle','get_studio_status',{}, {'running':False},history)]
    statuses={}
    for name,tool,args,active,items in scenarios:
        queue={'active_job_id':active.get('job_id'),'queued_count':sum(i['status']=='queued' for i in items),'items':items}
        def http(path, **kwargs):
            if path.split('?')[0]=='/api/state':return {'job':active,'queue':queue,'jobs':history,'capabilities':{'audio_studio':True}}
            if path=='/api/packs':return {'packs':[]}
            if path.startswith('/api/job_state'):return {'job':active,'queue':queue,'queried_item':history[0] if 'job_id=' in path else None}
            if path.startswith('/api/job_assets/'):return {'job_id':'completed_0','assets':[], 'review_counts':{},'log_tail':['done']}
            raise AssertionError(path)
        row={}
        for label,module in [('baseline',baseline),('updated',current)]:
            original=module._http_json
            try:
                module._http_json=http
                row[label]=size(canonical(module._handle_tool_call(tool,args)))
            finally:
                module._http_json=original
        statuses[name]=row
    reductions={}
    for name in encodings:
        before=schemas['baseline_full']['tokens'][name];after=schemas['updated_slim']['tokens'][name]
        reductions[name]={'baseline_to_slim_tokens_saved':before-after,'baseline_to_slim_percent':round(100*(before-after)/before,2),
            'updated_full_to_slim_percent':round(100*(1-after/schemas['updated_full']['tokens'][name]),2)}
    return {'public_base':base,'serialization':'JSON ensure_ascii=False, sort_keys=True, compact separators; tools array only',
            'tiktoken_version':importlib.metadata.version('tiktoken'), 'schemas':schemas,'reductions':reductions,
            'skills':skills,'status_fixtures':{'busy_completed':12,'busy_pending':27,'busy_active':1,'idle_completed':12,'api_queue_window':40},'statuses':statuses,
            'limits':'Tokenizer counts exclude client wrappers/system prompts. Statuses use synthetic identical data, not production telemetry.'}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base',default='79af441be9d0760f02b2a91b9cef373126377905')
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    result=json.dumps(measure(args.base),indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(result+'\n',encoding='utf-8')
    else:
        print(result)
