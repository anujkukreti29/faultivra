"""Fresh trusted verifier containers; candidate code runs only in disposable candidate containers.
All Docker paths are experimental until daemon-backed acceptance tests pass.
"""
import json,random
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from .runtime import run_process,MAX_ARTIFACT
from . import application_incidents,advanced_incidents

REMOTE_API='''import json,sys,time,urllib.request,urllib.error
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
def get(path,auth):
 req=urllib.request.Request('http://127.0.0.1:8080'+path,headers={'Authorization':'Bearer demo-token'} if auth else {})
 try:
  with opener.open(req,timeout=2) as r: return [r.status,json.loads(r.read(65536))]
 except urllib.error.HTTPError as e: return [e.code,json.loads(e.read(65536))]
for _ in range(60):
 try: get('/health',True); break
 except Exception: time.sleep(.05)
try: print(json.dumps([get(*p) for p in json.loads(sys.argv[1])]))
except Exception: print('[]')
'''

def command(rt,name,argv,timeout=20,limit=65536):
    if not rt._owned(name):raise RuntimeError('container ownership mismatch')
    r=run_process(['docker','exec','-w','/work',rt.owned[name],*argv],timeout=timeout,limit=limit,hard_limit=True)
    if r.code in (124,125):rt._remove(name);raise RuntimeError('probe exceeded time/output limit; container removed')
    return r

def start(rt,name,files,network='none'):
    rt._start(name,rt.digest,network=network);rt._copy_in(name,files)

def api_probe(rt,expected,idx):
    candidate=rt.container+f'-app{idx}';probe=rt.container+f'-probe{idx}'
    start(rt,candidate,rt.submission)
    try:
        # Separate PID/mount namespace; share only the isolated network namespace.
        start(rt,probe,{},network='container:'+rt.owned[candidate])
        rt._docker('exec','-d','-w','/work',rt.owned[candidate],'python','-I','-B','app.py')
        rows=expected['invoices'];paths=[['/invoices/'+str(i),True] for i,_,_ in rows]+[['/invoices/0',True],['/invoices/'+str(rows[0][0]),False],['/health',True]]
        r=command(rt,probe,['python','-I','-B','-c',REMOTE_API,json.dumps(paths)],timeout=15)
        try:return json.loads(r.output) if r.code==0 else []
        except ValueError:return []
    finally:rt._remove(probe);rt._remove(candidate)

def job_probe(rt,seed):
    new_id=10000+random.Random(seed^0x123456).randint(0,1000000);amount=random.Random(seed^0x789).randint(1,90000)
    prep=rt.container+'-jobprep';candidate=rt.container+'-job';checker=rt.container+'-jobcheck'
    start(rt,prep,{'data.db':rt.submission['data.db']})
    try:
        r=command(rt,prep,['python','-I','-B','-c',"import sqlite3,sys\nwith sqlite3.connect('data.db') as db: db.execute(\"INSERT INTO jobs VALUES (?,?,'pending')\",(int(sys.argv[1]),int(sys.argv[2])))",str(new_id),str(amount)])
        if r.code:return {}
        files=rt.collect(prep,{'data.db'})
    finally:rt._remove(prep)
    start(rt,candidate,{**files,'worker.py':rt.submission['worker.py']})
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures=[pool.submit(command,rt,candidate,['python','-I','-B','worker.py'],10) for _ in range(2)]
            codes=[f.result().code for f in futures]
        codes.append(command(rt,candidate,['python','-I','-B','worker.py'],10).code)
        snapshot=rt.collect(candidate,{'data.db','worker.py'})
    finally:rt._remove(candidate)
    start(rt,checker,{'data.db':snapshot['data.db']})
    try:
        r=command(rt,checker,['python','-I','-B','-c',"import sqlite3,json\nwith sqlite3.connect('file:data.db?mode=ro&immutable=1',uri=True) as db:\n db.execute('PRAGMA trusted_schema=OFF'); db.set_progress_handler(lambda:1,500000); print(json.dumps({'jobs':db.execute('SELECT id,amount_cents,status FROM jobs ORDER BY id').fetchall(),'receipts':db.execute('SELECT job_id,amount_cents FROM receipts ORDER BY job_id').fetchall()}))"])
        if r.code:return {}
        result=json.loads(r.output);result['codes']=codes;return result
    finally:rt._remove(checker)

def application_probe(task,rt,expected,seed,idx):
    candidate=rt.container+f'-candidate{idx}'; checker=rt.container+f'-state{idx}'
    requests,_,_=application_incidents.cases(task,expected,seed,idx)
    start(rt,candidate,rt.submission)
    try:
        r=command(rt,candidate,['python','-I','-B','app.py',json.dumps(requests)],timeout=15)
        if r.code:return None
        try:answers=json.loads(r.output)
        except ValueError:return None
        files=rt.collect(candidate,{'data.db','app.py'})
    finally:rt._remove(candidate)
    start(rt,checker,{'data.db':files['data.db']})
    try:
        r=command(rt,checker,['python','-I','-B','-c',"import sqlite3,json; db=sqlite3.connect('file:data.db?mode=ro&immutable=1',uri=True); db.execute('PRAGMA trusted_schema=OFF'); db.set_progress_handler(lambda:1,500000); print(json.dumps(db.execute('SELECT id,owner,balance FROM accounts ORDER BY id').fetchall()))"])
        return {'answers':answers,'state':json.loads(r.output)} if r.code==0 else None
    finally:rt._remove(checker)


def _memory_bytes(rt,name):
    import re
    r=rt._docker('stats','--no-stream','--format','{{.MemUsage}}',rt.owned[name],timeout=10)
    match=re.fullmatch(r'\s*([0-9.]+)\s*(B|KiB|MiB|GiB)\s*',r.output.split('/')[0])
    if not match:raise RuntimeError('unrecognized Docker memory telemetry')
    return int(float(match[1])*{'B':1,'KiB':1024,'MiB':1048576,'GiB':1073741824}[match[2]])

def advanced_probe(task,rt,expected,seed,idx):
    import os,select,signal,subprocess,time
    name=rt.container+f'-advanced{idx}'; checker=rt.container+f'-advcheck{idx}'
    requests,_=advanced_incidents.cases(task,expected,seed,idx)
    start(rt,name,rt.submission); proc=None
    try:
        if task.id=='dependency-conflict-recovery':
            install=command(rt,name,['python','-m','pip','install','--disable-pip-version-check','--no-index','--no-deps','--no-cache-dir','--find-links','/work','--target','/tmp/forge-deps','-r','requirements.txt'],timeout=25)
            if install.code:return None
            app=['env','PYTHONPATH=/tmp/forge-deps','python','-u','-B','app.py']
        else:app=['python','-u','-B','app.py']
        if not rt._owned(name):raise RuntimeError('candidate ownership mismatch')
        proc=subprocess.Popen(['docker','exec','-i','-w','/work',rt.owned[name],*app],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,start_new_session=True,bufsize=0)
        deadline=time.monotonic()+35; buf=bytearray()
        def read():
            until=min(deadline,time.monotonic()+3)
            while b'\n' not in buf:
                if rt.cancel and rt.cancel():
                    from .runtime import EpisodeCancelled
                    raise EpisodeCancelled('probe cancelled')
                remaining=until-time.monotonic()
                if remaining<=0:raise TimeoutError('candidate reply timeout')
                if not select.select([proc.stdout],[],[],min(.1,remaining))[0]:continue
                chunk=os.read(proc.stdout.fileno(),4096)
                if not chunk:raise ValueError('candidate terminated')
                buf.extend(chunk)
                if len(buf)>8192:raise ValueError('candidate reply too large')
            line,_,rest=buf.partition(b'\n');buf[:]=rest
            return json.loads(line)
        if read()!={'status':'ready'}:return None
        measured=task.id=='memory-leak-recovery'; before=_memory_bytes(rt,name) if measured else 0
        answers=[]
        for request in requests:
            proc.stdin.write((json.dumps(request)+'\n').encode());answers.append(read())
        growth=max(0,_memory_bytes(rt,name)-before) if measured else 0
        proc.stdin.close();proc.wait(timeout=3)
        if proc.returncode:return None
        files=rt.collect(name,set(rt.submission))
    except (OSError,ValueError,subprocess.TimeoutExpired):return None
    finally:
        if proc is not None:
            try:os.killpg(proc.pid,signal.SIGKILL)
            except ProcessLookupError:pass
            proc.wait()
            for stream in (proc.stdin,proc.stdout):
                if stream and not stream.closed:stream.close()
        rt._remove(name)
    start(rt,checker,{'data.db':files['data.db']})
    try:
        code="import sqlite3,json; db=sqlite3.connect('file:data.db?mode=ro&immutable=1',uri=True); db.execute('PRAGMA trusted_schema=OFF'); db.set_progress_handler(lambda:1,500000); print(json.dumps({'state':db.execute('SELECT id,amount FROM items ORDER BY id').fetchall(),'receipts':db.execute('SELECT id,amount FROM receipts ORDER BY id').fetchall()}))"
        r=command(rt,checker,['python','-I','-B','-c',code])
        if r.code:return None
        return {**json.loads(r.output),'answers':answers,'growth_bytes':growth}
    finally:rt._remove(checker)

def verify_docker(task,rt,expected,seed):
    if not rt.frozen:raise RuntimeError('freeze before verification')
    # No agent code or writable agent-controlled paths enter the final checker.
    probes=None
    if task.id in advanced_incidents.IDS:probes=[advanced_probe(task,rt,expected,seed,i) for i in range(2)]
    elif task.id in application_incidents.APP_TASKS:probes=[application_probe(task,rt,expected,seed,i) for i in range(2)]
    elif task.category=='api':probes=[api_probe(rt,expected,i) for i in range(2)]
    elif task.category=='jobs':probes=job_probe(rt,seed)
    checker=rt.container+'-trusted';source=Path(__file__).parent
    files={'data.db':rt.submission['data.db']}
    for name in ('__init__.py','tasks.py','extra_incidents.py','application_incidents.py','advanced_incidents.py','runtime.py','verify.py','reward.py'):files['agentforge/'+name]=(source/name).read_bytes()
    files['agentforge/task_assets/'+task.id+'/task.toml']=(task.path/'task.toml').read_bytes()
    start(rt,checker,files)
    try:
        code="import sys,json; sys.path.insert(0,'/work'); from pathlib import Path; from agentforge.tasks import registry,fixtures; from agentforge.runtime import NativeRuntime; from agentforge.verify import verify; t=registry()[sys.argv[1]]; seed=int(sys.argv[2]); print(json.dumps(verify(t,NativeRuntime(Path('/work')),fixtures(t,seed),seed,probe_results=json.loads(sys.argv[3]))))"
        r=command(rt,checker,['python','-I','-B','-c',code,task.id,str(seed),json.dumps(probes)],timeout=20)
        if r.code:raise RuntimeError('trusted checker failed')
        result=json.loads(r.output)
        if not isinstance(result,dict) or type(result.get('strict_success'))!=bool or not isinstance(result.get('checks'),list):raise RuntimeError('invalid checker result')
        return result
    finally:rt._remove(checker)
