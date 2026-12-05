"""Validated, bounded trajectory exports. Only explicitly reviewed synthetic actions qualify."""
import ast,hashlib,json,os,re,tempfile
from pathlib import Path
from .tasks import registry
from .demonstrations import TRAINING_TASK,DIAGNOSTIC,REPAIR,TRAINING_REPAIRS
SCRIPTED_ARGV=['python','-c',"import sqlite3; print(sqlite3.connect('data.db').execute('SELECT name FROM sqlite_master WHERE type=\"table\"').fetchall())"]

def split(task):
    n=int(hashlib.sha256(task.encode()).hexdigest()[:8],16)%10
    return 'train' if n<8 else 'validation' if n==8 else 'test'

def export_training(store,path,kind='offline-rl'):
    if kind not in ('offline-rl','sft','preference','failure-analysis'):raise ValueError('unknown training export format')
    path=Path(path); mp=path.with_suffix(path.suffix+'.manifest.json')
    if path.exists() or mp.exists():raise FileExistsError('export already exists')
    manifest={'schema':'agentforge-training-v2','kind':kind,'records':0,'splits':{},'exclusions':{},'eligibility':'Known synthetic diagnostic actions and explicit reviewed training-task demonstrations; no Oracle or unreviewed LLM logs. Designated training tasks are not held-out tasks.'}
    def exclude(reason):manifest['exclusions'][reason]=manifest['exclusions'].get(reason,0)+1
    seen=set(); tasks=registry(); pairs={}
    def candidates():
        for row in store.iter_rows():
            r=row['result']
            if not r or r.get('status')!='COMPLETED' or r.get('agent') not in ('scripted','scripted-recovery'):exclude('not-eligible-agent-or-status');continue
            task=tasks.get(r['task'])
            if not task or r.get('task_digest')!=task.digest:exclude('task-version-changed');continue
            artifact=store.artifacts/(r['id']+'.jsonl.gz')
            if not artifact.is_file():exclude('missing-trajectory');continue
            with artifact.open('rb') as stream:digest=hashlib.file_digest(stream,'sha256').hexdigest()
            if digest!=r.get('trajectory_sha256'):exclude('checksum-mismatch');continue
            try:
                from itertools import islice
                events=list(islice(store.iter_events(r['id']),100))
                if len(events)>=100 or not any(e['kind']=='submitted' for e in events):raise ValueError()
                actions=[e for e in events if e['kind']=='action']
                if r['agent']=='scripted':
                    if len(actions)!=1 or actions[0].get('argv')!=SCRIPTED_ARGV:raise ValueError()
                    a=actions[0];tables=ast.literal_eval(a['output'].strip())
                    if not isinstance(tables,list) or not all(isinstance(x,tuple) and len(x)==1 and isinstance(x[0],str) and re.fullmatch('[a-z_]{1,64}',x[0]) for x in tables):raise ValueError()
                    transitions=[{'observation':task.instruction,'action':{'tool':'execute_command','argv':a['argv']},'next_observation':{'output':a['output'],'exit_code':a['exit_code']}}]
                else:
                    if task.id not in TRAINING_REPAIRS or [a.get('argv') for a in actions]!=[DIAGNOSTIC,TRAINING_REPAIRS[task.id]]:raise ValueError()
                    transitions=[{k:e[k] for k in ('observation','action','next_observation')} for e in events if e['kind']=='transition']
                    if len(transitions)!=2:raise ValueError()
                    # Match exact public synthetic source, not arbitrary potentially private outputs.
                    if transitions[0]['next_observation']['output'].strip()!=(task.path/'app.py').read_text().strip() or transitions[1]['next_observation']['output'].strip():raise ValueError()
                    if transitions[0]['observation']!=task.instruction or transitions[1]['observation']!=transitions[0]['next_observation']:raise ValueError()
                    for t,a in zip(transitions,actions):
                        if t['action']!={'tool':'execute_command','argv':a['argv']} or t['next_observation']!={'output':a['output'],'exit_code':a['exit_code']} or a['exit_code']!=0:raise ValueError()
            except (ValueError,SyntaxError,TypeError,KeyError,OSError,EOFError):exclude('unsafe-or-unrecognized-observation');continue
            meta={'task':task.id,'task_version':task.version,'task_digest':task.digest,'seed':r['seed'],'agent':r['agent'],'backend':r['backend'],'model':r.get('model'),'split':'train' if task.id in TRAINING_REPAIRS else split(task.id),'strict_success':r['strict_success'],'provenance':{'episode_id':r['id'],'trajectory_sha256':digest}}
            yield meta,transitions,r['reward']
    def emit(f,record):
        key=hashlib.sha256(json.dumps({k:v for k,v in record.items() if k!='provenance'},sort_keys=True).encode()).hexdigest()
        if key in seen:exclude('duplicate');return
        seen.add(key);f.write(json.dumps(record,sort_keys=True)+'\n');manifest['records']+=1;sp=record['split'];manifest['splits'][sp]=manifest['splits'].get(sp,0)+1
    path.parent.mkdir(parents=True,exist_ok=True)
    # Stage files on same filesystem; reserve final names with hard links to avoid overwrites.
    with tempfile.TemporaryDirectory(dir=path.parent) as d:
        data=Path(d)/'data';mf=Path(d)/'manifest'
        with data.open('w',encoding='utf-8') as f:
            for meta,ts,reward in candidates():
                if kind=='preference':
                    if meta['task'] not in TRAINING_REPAIRS:exclude('no-comparable-eligible-positive-negative-pair');continue
                    key=(meta['task'],meta['task_digest'],meta['seed'],meta['backend']); sides=pairs.setdefault(key,{})
                    sides.setdefault(meta['strict_success'],(meta,ts,reward))
                    continue
                if kind=='sft' and not meta['strict_success']:exclude('unsuccessful-demonstration');continue
                if kind=='failure-analysis' and meta['strict_success']:exclude('successful-demonstration');continue
                for i,t in enumerate(ts):
                    terminal=i==len(ts)-1
                    emit(f,{**meta,**t,'transition_index':i,'terminal_reward':reward if terminal else 0.,'terminated':terminal,'truncated':False})
            if kind=='preference':
                for sides in pairs.values():
                    if set(sides)!={True,False}:exclude('no-comparable-eligible-positive-negative-pair');continue
                    a,at,ar=sides[True];b,bt,br=sides[False]
                    emit(f,{'task':a['task'],'task_version':a['task_version'],'task_digest':a['task_digest'],'seed':a['seed'],'backend':a['backend'],'split':'train','prompt':tasks[a['task']].instruction,'chosen':at,'rejected':bt,'chosen_reward':ar,'rejected_reward':br,'provenance':{'chosen':a['provenance'],'rejected':b['provenance']}})
        with data.open('rb') as f:manifest['sha256']=hashlib.file_digest(f,'sha256').hexdigest()
        manifest['path']=str(path);mf.write_text(json.dumps(manifest,indent=2))
        os.link(data,path)
        try:os.link(mf,mp)
        except BaseException:path.unlink();raise
    return manifest
