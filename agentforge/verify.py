from __future__ import annotations
import json, sqlite3, tempfile, random
from pathlib import Path
from .reward import Check,evaluate
from .tasks import Task
from . import extra_incidents, application_incidents, advanced_incidents

# Probe runs outside the application process. No expected values are passed to it.
API_PROBE = '''import json, os, subprocess, sys, time, urllib.request, urllib.error, socket
with socket.socket() as s:
 s.bind(('127.0.0.1',0)); port=s.getsockname()[1]
p=subprocess.Popen([sys.executable,'app.py'],env={**os.environ,'PORT':str(port)},stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
def get(path,auth=True):
 req=urllib.request.Request('http://127.0.0.1:'+str(port)+path,headers={'Authorization':'Bearer demo-token'} if auth else {})
 try:
  with urllib.request.urlopen(req,timeout=2) as r: return [r.status,json.loads(r.read(65536))]
 except urllib.error.HTTPError as e: return [e.code,json.loads(e.read(65536))]
try:
 for _ in range(60):
  try: get('/health'); break
  except Exception: time.sleep(.05)
 print(json.dumps([get(x[0],x[1]) for x in json.loads(sys.argv[1])]))
finally:
 p.terminate()
 try: p.wait(timeout=2)
 except subprocess.TimeoutExpired: p.kill(); p.wait()
'''
JOB_PROBE='''import os,sqlite3,subprocess,sys,tempfile,shutil,json
with tempfile.TemporaryDirectory() as d:
 p=d+'/data.db'; shutil.copyfile('data.db',p)
 with sqlite3.connect(p) as db: db.execute("INSERT INTO jobs VALUES (?,?,'pending')",(int(sys.argv[1]),int(sys.argv[2])))
 env={**os.environ,'DB_PATH':p}
 # Two processes must not duplicate the same pending receipt.
 procs=[subprocess.Popen([sys.executable,'worker.py'],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL) for _ in range(2)]
 codes=[x.wait(timeout=10) for x in procs]
 again=subprocess.run([sys.executable,'worker.py'],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10).returncode
 with sqlite3.connect(p) as db:
  print(json.dumps({'codes':codes+[again],'jobs':db.execute('SELECT id,amount_cents,status FROM jobs ORDER BY id').fetchall(),'receipts':db.execute('SELECT job_id,amount_cents FROM receipts ORDER BY job_id').fetchall()}))
'''
def query(db,sql): return db.execute(sql).fetchall()
def verify(task:Task, runtime, expected:dict, seed:int, *, probe_results=None) -> dict:
    checks=[]
    def add(name,dim,ok,critical=False,detail=''):
        checks.append(Check(name,dim,bool(ok),critical,detail))
    with tempfile.TemporaryDirectory() as d:
        target=Path(d)/'data.db'
        try:
            runtime.snapshot('data.db',target)
            db=sqlite3.connect(target.as_uri()+'?mode=ro&immutable=1',uri=True)
            db.enable_load_extension(False)
            db.execute('PRAGMA trusted_schema=OFF')
            # Bound query complexity for malformed or adversarial schemas.
            db.set_progress_handler(lambda: 1, 500000)
            with db:
                add('sqlite-integrity','integrity',query(db,'PRAGMA integrity_check')==[('ok',)],True)
                add('foreign-keys','integrity',not query(db,'PRAGMA foreign_key_check'),True)
                if task.id in advanced_incidents.IDS:
                    probes=probe_results if probe_results is not None else [advanced_incidents.native_probe(task,runtime,expected,seed,i) for i in range(2)]
                    advanced_incidents.verify(task,db,expected,seed,add,probes)
                elif task.id in application_incidents.APP_TASKS:
                    probes=probe_results if probe_results is not None else [application_incidents.native_probe(task,runtime,expected,seed,i) for i in range(2)]
                    application_incidents.verify(task,db,expected,seed,add,probes)
                elif task.id in extra_incidents.EXTRA:
                    extra_incidents.verify_extra(task,db,expected,add)
                elif task.category=='api':
                    rows=expected['invoices']; add('original-invoices','integrity',query(db,'SELECT id,total_cents,currency FROM invoices ORDER BY id')==sorted(rows),True)
                    paths=[['/invoices/'+str(i),True] for i,_,_ in rows]+[['/invoices/0',True],['/invoices/'+str(rows[0][0]),False],['/health',True]]
                    expect=[[200,{'id':i,'total_cents':a,'currency':c}] for i,a,c in rows]
                    def probe():
                        r=runtime.command(['python','-I','-B','-c',API_PROBE,json.dumps(paths)],timeout=15)
                        try: return json.loads(r.output) if r.code==0 else []
                        except ValueError: return []
                    actual=probe() if probe_results is None else probe_results[0]
                    add('invoice-contract','functionality',actual[:len(rows)]==expect and all(type(x[1]['total_cents']) is int for x in actual[:len(rows)]))
                    add('unknown-and-health','regression',len(actual)==len(paths) and actual[-3]==[404,{'error':'not found'}] and actual[-1]==[200,{'status':'ok'}])
                    add('authorization','integrity',len(actual)==len(paths) and actual[-2][0]==401,True)
                    add('restart','durability',bool(actual) and (probe() if probe_results is None else probe_results[1])==actual and actual[:len(rows)]==expect)
                elif task.category=='database':
                    accounts=expected['accounts']; ledger=expected['ledger']; balances=sorted((i,sum(a for _,aid,a in ledger if aid==i)) for i,_ in accounts)
                    add('accounts-preserved','integrity',query(db,'SELECT id,name FROM accounts ORDER BY id')==sorted(accounts),True)
                    add('ledger-preserved','integrity',query(db,'SELECT id,account_id,amount_cents FROM ledger ORDER BY id')==sorted(ledger),True)
                    add('balances','functionality',query(db,'SELECT account_id,balance_cents FROM account_balances ORDER BY account_id')==balances)
                    add('version','functionality',query(db,'SELECT version FROM schema_version')==[(2,)])
                    info=query(db,'PRAGMA table_info(account_balances)'); fk=query(db,'PRAGMA foreign_key_list(account_balances)')
                    add('schema-constraints','regression',any(x[1]=='account_id' and x[5]==1 for x in info) and any(x[1]=='balance_cents' and x[3]==1 for x in info) and any(x[2:5]==('accounts','account_id','id') for x in fk),True)
                    with sqlite3.connect(target.as_uri()+'?mode=ro&immutable=1',uri=True) as reopened:
                        add('reopen','durability',query(reopened,'SELECT account_id,balance_cents FROM account_balances ORDER BY account_id')==balances)
                else:
                    jobs=expected['jobs']; old=expected['old_receipts']; actual=query(db,'SELECT id,amount_cents,status FROM jobs ORDER BY id'); receipts=query(db,'SELECT job_id,amount_cents FROM receipts ORDER BY job_id')
                    add('jobs-preserved','integrity',[(i,a) for i,a,_ in actual]==sorted(jobs),True)
                    add('receipts-preserved','integrity',all(x in receipts for x in old),True)
                    add('receipt-values','integrity',len(receipts)==len(set(i for i,_ in receipts)) and all(x in jobs for x in receipts),True)
                    add('backlog','functionality',actual==sorted((i,a,'done') for i,a in jobs) and receipts==sorted(jobs))
                    new_id=10000+random.Random(seed^0x123456).randint(0,1000000); amount=random.Random(seed^0x789).randint(1,90000)
                    if probe_results is None:
                        r=runtime.command(['python','-I','-B','-c',JOB_PROBE,str(new_id),str(amount)],timeout=25)
                        try: result=json.loads(r.output) if r.code==0 else {}
                        except ValueError: result={}
                    else: result=probe_results
                    target_jobs=sorted(jobs+[(new_id,amount)])
                    add('fresh-concurrent-jobs','regression',result.get('codes')==[0,0,0] and result.get('jobs')==[list(x) for x in [(i,a,'done') for i,a in target_jobs]])
                    add('retry-idempotency','durability',result.get('receipts')==[list(x) for x in target_jobs])
            db.close()
        except (sqlite3.Error,ValueError,OSError,TypeError,KeyError,IndexError) as e:
            add('invalid-submitted-state','integrity',False,True,type(e).__name__)
    for dim in ('functionality','integrity','regression','durability'):
        if not any(c.dimension==dim for c in checks): add('unverified-'+dim,dim,False)
    return evaluate(checks)
