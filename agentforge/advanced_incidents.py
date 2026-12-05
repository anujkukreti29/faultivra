"""Application incidents. Native probes are trusted-only; Docker probes fail closed until supported."""
import json, random, sqlite3, tempfile, subprocess, sys, os, time, zipfile
from pathlib import Path
FIXES={
 'dependency-conflict-recovery': [('requirements.txt','forgeprice==1.0','forgeprice==2.0')],
 'memory-leak-recovery': [('app.py','retained.append(bytearray(b"x" * 262144))','pass')],
 'deployment-rollback-recovery': [('app.py','RELEASE = "broken"','RELEASE = "stable"')],
 'multi-service-communication-recovery': [('app.py','PROTOCOL = "v1"','PROTOCOL = "v2"')],
 'cascading-incident-recovery': [('app.py','ENABLED = False','ENABLED = True'),('app.py','FACTOR = 2','FACTOR = 1'),('app.py','INSERT INTO receipts VALUES (?,?)','INSERT INTO receipts VALUES (?,?) ON CONFLICT(id) DO NOTHING')]}
IDS=set(FIXES)
def fixtures(task,seed):
 r=random.Random(seed); return {'items':[(i,r.randrange(100,2000)) for i in r.sample(range(10,1000),8)]}
def prepare(task,db,data,workspace):
 db.execute('CREATE TABLE items(id INTEGER PRIMARY KEY, amount INTEGER NOT NULL CHECK(amount>=0))');db.executemany('INSERT INTO items VALUES (?,?)',data['items'])
 db.execute('CREATE TABLE receipts(id INTEGER PRIMARY KEY REFERENCES items(id), amount INTEGER NOT NULL)')
 if task.id=='dependency-conflict-recovery':
  for v,code in [('1.0','def quote(amount): return amount\n'),('2.0','def quote(amount): return {"cents": amount}\n')]:
   dist=f'forgeprice-{v}.dist-info'
   with zipfile.ZipFile(workspace/f'forgeprice-{v}-py3-none-any.whl','w') as z:
    for name,content in {'forgeprice.py':code,dist+'/METADATA':f'Metadata-Version: 2.1\nName: forgeprice\nVersion: {v}\n',dist+'/WHEEL':'Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n',dist+'/RECORD':''}.items(): z.writestr(zipfile.ZipInfo(name),content)
  (workspace/'requirements.txt').write_text('forgeprice==1.0\n')
def oracle(task):
 return 'from pathlib import Path\nfor name,old,new in '+repr(FIXES[task.id])+':\n p=Path(name); s=p.read_text(); assert s.count(old)==1; p.write_text(s.replace(old,new,1))'
def cases(task,data,seed,variant):
 r=random.Random(seed ^ 0x3b24f0 ^ (variant*0x99a1));rows=data['items'];ids=[i for i,_ in r.sample(rows,len(rows))]
 if task.id=='memory-leak-recovery': ids=[r.choice(rows)[0] for _ in range(112)]
 if task.id=='cascading-incident-recovery': ids+=ids[:3]
 requests=[{'id':i,'nonce':r.randrange(100000,999999)} for i in ids+[-1]]; amounts=dict(rows)
 return requests,[{'status':404} if x['id'] not in amounts else {'status':200,'id':x['id'],'amount':amounts[x['id']],'nonce':x['nonce']} for x in requests]
def rss(pid):
 return int(next(s for s in Path(f'/proc/{pid}/status').read_text().splitlines() if s.startswith('VmRSS:')).split()[1])*1024

def native_probe(task,runtime,expected,seed,variant):
 from .runtime import run_process
 requests,_=cases(task,expected,seed,variant)
 with tempfile.TemporaryDirectory() as d:
  w=Path(d);proc=None
  try:
   for name in ['data.db',*[p.name for p in task.path.glob('*.py')]]:runtime.snapshot(name,w/name)
   env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'}
   if task.id=='dependency-conflict-recovery':
    for name in ('requirements.txt','forgeprice-1.0-py3-none-any.whl','forgeprice-2.0-py3-none-any.whl'):runtime.snapshot(name,w/name)
    deps=w/'deps';r=run_process([sys.executable,'-m','pip','install','--disable-pip-version-check','--no-index','--no-deps','--no-cache-dir','--find-links',str(w),'--target',str(deps),'-r','requirements.txt'],cwd=w,timeout=15)
    if r.code:return None
    env['PYTHONPATH']=str(deps)
   # Candidate is a separate long-running process; trusted caller controls input and observes RSS.
   proc=subprocess.Popen([sys.executable,'-u','-B','app.py'],cwd=w,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,start_new_session=True)
   import select
   def read():
    if not select.select([proc.stdout],[],[],8)[0]:raise TimeoutError('candidate response timeout')
    line=proc.stdout.readline(8193)
    if not line or len(line)>8192:raise ValueError('invalid response')
    return json.loads(line)
   if read()!={'status':'ready'}:return None
   before=rss(proc.pid) if task.id=='memory-leak-recovery' else 0; answers=[]
   for x in requests:
    proc.stdin.write(json.dumps(x)+'\n');proc.stdin.flush();answers.append(read())
   growth=max(0,rss(proc.pid)-before) if task.id=='memory-leak-recovery' else 0
   proc.stdin.close();proc.wait(timeout=3)
   if proc.returncode:return None
   with sqlite3.connect((w/'data.db').as_uri()+'?mode=ro',uri=True) as db:
    state=db.execute('SELECT id,amount FROM items ORDER BY id').fetchall(); receipts=db.execute('SELECT id,amount FROM receipts ORDER BY id').fetchall()
   return {'answers':answers,'state':[list(x) for x in state],'receipts':[list(x) for x in receipts],'growth_bytes':growth}
  except (OSError,ValueError,sqlite3.Error,subprocess.TimeoutExpired,StopIteration):return None
  finally:
   if proc is not None:
    import signal
    try:os.killpg(proc.pid,signal.SIGKILL)
    except ProcessLookupError:pass
    proc.wait()
    for stream in (proc.stdin,proc.stdout):
     if stream and not stream.closed:stream.close()
def verify(task,db,expected,seed,add,probes):
 rows=sorted(expected['items']);state=[list(x) for x in rows]
 add('original-items','integrity',db.execute('SELECT id,amount FROM items ORDER BY id').fetchall()==rows,True)
 add('original-receipts','integrity',db.execute('SELECT id,amount FROM receipts').fetchall()==[],True)
 def checks(p,variant):
  _,answers=cases(task,expected,seed,variant)
  if not isinstance(p,dict):return False,False,False
  return p.get('answers')==answers,p.get('state')==state and p.get('receipts')==(state if task.id=='cascading-incident-recovery' else []),task.id!='memory-leak-recovery' or (type(p.get('growth_bytes')) is int and 0<=p['growth_bytes']<=8*1024*1024)
 a,b=probes if isinstance(probes,list) and len(probes)==2 else (None,None);fa,ia,ma=checks(a,0);fb,ib,mb=checks(b,1)
 add('hidden-request-behavior','functionality',fa);add('probe-state-and-idempotency','integrity',ia and ib,True);add('bounded-resource-growth','regression',ma and mb);add('fresh-process-regression','durability',fa and fb and ia and ib and ma and mb)
