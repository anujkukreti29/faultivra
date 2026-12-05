from __future__ import annotations
import hashlib, json, os, sqlite3, tempfile, time, uuid, gzip
from pathlib import Path
from contextlib import contextmanager, closing
from .tasks import registry,prepare,oracle_code
from .runtime import DockerRuntime,NativeRuntime,EpisodeCancelled
from .verify import verify

class Store:
    def __init__(self,root):
        self.root=Path(root).resolve(); self.root.mkdir(parents=True,exist_ok=True); self.db=self.root/'runs.sqlite3'; self.artifacts=self.root/'trajectories'; self.artifacts.mkdir(exist_ok=True)
        with self.connect() as db:
            db.execute('PRAGMA journal_mode=WAL'); db.execute('CREATE TABLE IF NOT EXISTS episodes(id TEXT PRIMARY KEY,task TEXT NOT NULL,agent TEXT NOT NULL,seed INTEGER NOT NULL,status TEXT NOT NULL,created REAL NOT NULL,result TEXT)'); db.execute('CREATE INDEX IF NOT EXISTS episodes_task ON episodes(task,created)')
    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.db,timeout=10)) as db:
            with db:
                yield db
    def start(self,id,task,agent,seed):
        with self.connect() as db: db.execute('INSERT INTO episodes VALUES (?,?,?,?,?,?,NULL)',(id,task,agent,seed,'PREPARING',time.time()))
    def status(self,id,status,result=None):
        with self.connect() as db: db.execute('UPDATE episodes SET status=?,result=? WHERE id=?',(status,json.dumps(result) if result is not None else None,id))
    def list(self,limit=50,offset=0):
        with self.connect() as db:
            return [{'id':i,'task':t,'agent':a,'seed':s,'status':st,'created':c,'result':json.loads(r) if r else None} for i,t,a,s,st,c,r in db.execute('SELECT * FROM episodes ORDER BY created DESC,id DESC LIMIT ? OFFSET ?', (max(1,min(limit,1000)),max(0,offset)))]
    def iter_rows(self):
        # Stream a single SQLite snapshot so concurrent writes cannot shift pages.
        with self.connect() as db:
            for i,t,a,s,st,c,r in db.execute('SELECT * FROM episodes ORDER BY created,id'):
                yield {'id':i,'task':t,'agent':a,'seed':s,'status':st,'created':c,'result':json.loads(r) if r else None}
    def get(self,id):
        with self.connect() as db: row=db.execute('SELECT result FROM episodes WHERE id=?',(id,)).fetchone()
        return json.loads(row[0]) if row and row[0] else None
    def iter_events(self,id):
        if len(id)!=32 or any(c not in '0123456789abcdef' for c in id): raise ValueError('invalid episode id')
        p=self.artifacts/(id+'.jsonl.gz')
        if p.exists():
            with gzip.open(p,'rt') as f:
                for line in f: yield json.loads(line)
            return
        p=self.artifacts/(id+'.jsonl')
        try:
            with p.open(encoding='utf-8') as f:
                for line in f:
                    if line.endswith('\n'): yield json.loads(line)
        except FileNotFoundError:
            final=self.artifacts/(id+'.jsonl.gz')
            if final.exists():
                with gzip.open(final,'rt') as f:
                    for line in f:yield json.loads(line)
    def events(self,id): return list(self.iter_events(id))

class Recorder:
    def __init__(self,store,id): self.path=store.artifacts/(id+'.jsonl'); self.id=id; self.step=0
    def event(self,kind,**data):
        self.step+=1
        with self.path.open('a',encoding='utf-8') as f: f.write(json.dumps({'episode_id':self.id,'step':self.step,'time':time.time(),'kind':kind,**data})+'\n')
    def finish(self):
        p=self.path.with_suffix('.jsonl.gz'); tmp=p.with_suffix('.tmp')
        with self.path.open('rb') as src,gzip.open(tmp,'wb') as dest:
            import shutil; shutil.copyfileobj(src,dest)
        os.replace(tmp,p); self.path.unlink()
        with p.open('rb') as data: return hashlib.file_digest(data,'sha256').hexdigest()

def run_episode(task_id,agent='oracle',seed=42,backend='docker',root='.agentforge',model=None,steps=25,*,on_start=None,cancel=None,provider="ollama",profile="eco"):
    # An already-cancelled request records a terminal result without waiting
    # for another episode's lock or contacting the model/daemon. The forced
    # cancellation callback prevents any environment from being initialized.
    if cancel and cancel():
        return _run_episode(task_id,agent,seed,backend,root,model,steps,on_start=on_start,cancel=lambda:True,provider=provider,profile=profile)
    # Acceptance runs trusted episodes; perform it outside the episode lock.
    model_bytes=None
    if agent=='local':
        if backend!='docker':raise ValueError('local LLM requires Docker; native backend is trusted-only')
        from .capabilities import require_autonomous
        require_autonomous(cancel)
        if not model:raise ValueError('installed model required')
        from .local_agent import discover_models
        model_bytes=discover_models(provider).get('model_sizes_bytes',{}).get(model)
    from .admission import Admission
    with Admission(root,cancel,backend=backend,agent=agent,profile=profile,model_bytes=model_bytes):
        return _run_episode(task_id,agent,seed,backend,root,model,steps,on_start=on_start,cancel=cancel,provider=provider,profile=profile)

def _run_episode(task_id,agent,seed,backend,root,model,steps,*,on_start,cancel,provider,profile):
    task=registry()[task_id]
    if agent not in ('oracle','noop','scripted','local','scripted-recovery'): raise ValueError('unknown agent')
    if backend not in ('docker','native'): raise ValueError('unknown backend')
    if agent in ('local',) and backend!='docker': raise ValueError('local LLM requires Docker; native backend is trusted-only')
    from .demonstrations import TRAINING_REPAIRS
    if agent=='scripted-recovery' and task_id not in TRAINING_REPAIRS:raise ValueError('scripted recovery is restricted to designated synthetic training tasks')
    if not 1<=steps<=60: raise ValueError('steps must be 1..60')
    if not -(2**63)<=seed<2**63: raise ValueError('seed outside SQLite integer range')
    store=Store(root); id=uuid.uuid4().hex; store.start(id,task_id,agent,seed); rec=Recorder(store,id); start=time.monotonic()
    result={'id':id,'task':task_id,'task_version':task.version,'task_digest':task.digest,'agent':agent,'seed':seed,'backend':backend,'model':model,'step_budget':steps}
    try:
        if on_start is not None: on_start(id)
        def check_cancel():
            if cancel is not None and cancel():raise EpisodeCancelled("episode cancelled")
        check_cancel()
        with tempfile.TemporaryDirectory(prefix='agentforge-') as temp:
            workspace=Path(temp)/'work'; expected=prepare(task,seed,workspace)
            runtime=NativeRuntime(workspace) if backend=='native' else DockerRuntime(workspace,id)
            runtime.cancel=cancel
            with runtime:
                check_cancel()
                if agent in ('local',):
                    from .capabilities import require_image
                    require_image(runtime.digest)
                result['image_digest']=runtime.digest; store.status(id,'RUNNING'); rec.event('started',task=task.id,backend=runtime.name)
                def action(argv,timeout=20,record_args=True):
                    r=runtime.command(argv,timeout=timeout); rec.event('action',argv=argv if record_args else ['trusted-reference'],exit_code=r.code,output=r.output if record_args else '[trusted reference output omitted]',duration=r.duration); return r
                if agent=='oracle':
                    r=action(['python','-c',oracle_code(task)],record_args=False)
                    if r.code: raise RuntimeError('reference solution failed')
                elif agent=='scripted':
                    # Deliberately limited deterministic baseline: diagnose, not repair.
                    action(['python','-c',"import sqlite3; print(sqlite3.connect('data.db').execute('SELECT name FROM sqlite_master WHERE type=\"table\"').fetchall())"])
                elif agent=='scripted-recovery':
                    from .demonstrations import recover_cache
                    recover_cache(action,rec.event,task.instruction,task.id)
                elif agent in ('local',):
                    from .local_agent import drive,HTTPProvider,PROFILES
                    result['agent_runtime']=drive(task.instruction,action,model,steps,provider=HTTPProvider(provider),profile=profile,token_budget=PROFILES[profile][2],cancel=cancel or (lambda:False),record=lambda kind,**kw:rec.event(kind,**kw))
                    result['provider']=provider;result['profile']=profile
                    if result['agent_runtime']['termination']=='cancelled':raise EpisodeCancelled('episode cancelled')
                check_cancel()
                store.status(id,'VERIFYING'); rec.event('submitted'); runtime.freeze()
                vstart=time.monotonic()
                if backend=='docker':
                    from .docker_verify import verify_docker
                    result.update(verify_docker(task,runtime,expected,seed))
                else: result.update(verify(task,runtime,expected,seed))
                check_cancel()
                result['verification_sec']=round(time.monotonic()-vstart,4)
                from .reward import Check,evaluate
                elapsed=time.monotonic()-start
                result.update(evaluate([Check(**c) for c in result['checks']],efficiency=min(1.,task.efficiency_budget_sec/max(elapsed,1e-9)),weights=task.reward_weights))
                result['efficiency_budget_sec']=task.efficiency_budget_sec; result['status']='COMPLETED'
                rec.event('verified',strict_success=result['strict_success'],reward=result['reward'])
    except EpisodeCancelled as e:
        result.update(status="CANCELLED",error=str(e),strict_success=None,reward=None)
        try:rec.event("cancelled")
        except OSError as record_error:result['trajectory_error']=str(record_error)
    except Exception as e:
        result.update(status='INFRASTRUCTURE_ERROR',error=f'{type(e).__name__}: {e}',strict_success=None,reward=None)
        try:rec.event('error',error=result['error'])
        except OSError as record_error:result['trajectory_error']=str(record_error)
    result['duration_sec']=round(time.monotonic()-start,4)
    try:result['trajectory_sha256']=rec.finish()
    except Exception as e:result.update(status='INFRASTRUCTURE_ERROR',error='trajectory finalization failed: '+str(e),strict_success=None,reward=None)
    store.status(id,result['status'],result)
    return result

def validate_task(task_id,seed=42,backend='docker',root='.agentforge'):
    # An actual baseline pair validates the initial broken state and recoverability.
    oracle=run_episode(task_id,'oracle',seed,backend,root); noop=run_episode(task_id,'noop',seed,backend,root)
    return {'task':task_id,'valid':oracle['strict_success'] is True and noop['strict_success'] is False,'oracle':oracle,'noop':noop}
