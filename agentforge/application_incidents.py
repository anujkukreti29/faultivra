"""Application-level incidents. Candidate processes receive requests, never expected answers."""
import json, random, sqlite3, tempfile, shutil
from pathlib import Path

APP_TASKS={'authorization-regression','cache-consistency-recovery','transaction-atomicity-recovery','race-condition-recovery'}

def fixtures(task,seed):
    r=random.Random(seed)
    return {'accounts':[(i,r.choice(['alice','bob']),r.randint(1000,9000)) for i in range(1,9)]}

def prepare(db,expected):
    db.execute('CREATE TABLE accounts(id INTEGER PRIMARY KEY, owner TEXT NOT NULL, balance INTEGER NOT NULL CHECK(balance>=0))')
    db.executemany('INSERT INTO accounts VALUES(?,?,?)',expected['accounts'])

def oracle(task):
    old,new={
        'race-condition-recovery':("'UPDATE accounts SET balance=? WHERE id=?',(row[0]+req['amount'],req['id'])","'UPDATE accounts SET balance=balance+? WHERE id=?',(req['amount'],req['id'])"),
        'authorization-regression':('if row is None:', 'if row is None or row[0] != request["owner"]:'),
        'cache-consistency-recovery':('db.execute("UPDATE accounts SET balance=? WHERE id=?", (value, key))','db.execute("UPDATE accounts SET balance=? WHERE id=?", (value, key))\n                cache.pop(key, None)'),
        'transaction-atomicity-recovery':('db.commit()  # accidental intermediate commit','pass  # commit only after both updates succeed'),
    }[task.id]
    return f"from pathlib import Path\np=Path('app.py'); s=p.read_text(); assert s.count({old!r})==1; p.write_text(s.replace({old!r},{new!r},1))"

def cases(task,expected,seed,variant=0):
    rows=expected['accounts']; r=random.Random(seed ^ 0xA72836 ^ (variant * 0xB24915))
    if task.id=='authorization-regression':
        requests=[]; answers=[]
        for key,owner,balance in r.sample(rows,len(rows)):
            requests.extend([{'id':key,'owner':owner},{'id':key,'owner':'bob' if owner=='alice' else 'alice'}]); answers.extend([{'status':200,'balance':balance},{'status':404}])
        requests.append({'id':999,'owner':'alice'});answers.append({'status':404})
        return requests,answers,rows
    if task.id=='cache-consistency-recovery':
        requests=[]; answers=[]; state={i:[o,b] for i,o,b in rows}
        for key,owner,balance in r.sample(rows,len(rows)):
            value=r.randrange(10000,100000)
            requests.extend([{'op':'get','id':key},{'op':'set','id':key,'value':value},{'op':'get','id':key},{'op':'get','id':key}]);answers.extend([balance,True,value,value]);state[key][1]=value
        return requests,answers,[(i,*v) for i,v in sorted(state.items())]
    if task.id=='race-condition-recovery':
        key=r.choice(rows)[0];requests=[{'id':key,'amount':r.randint(1,1000)} for _ in range(5)]
        other=r.choice([x[0] for x in rows if x[0]!=key]);requests.extend([{'id':other,'amount':r.randint(1,500)},{'id':999,'amount':40},{'id':key,'amount':-1}]);r.shuffle(requests)
        answers=[req['id']!=999 and req['amount']>0 for req in requests]
        final=[(i,o,b+sum(req['amount'] for req,ok in zip(requests,answers) if ok and req['id']==i)) for i,o,b in rows]
        return requests,answers,final
    # An invalid destination must roll back debit; then a valid transfer commits both sides.
    a,b=r.sample(rows,2); amount=r.randrange(1,min(a[2],500)); good=r.randrange(1,min(a[2],500))
    requests=[{'source':a[0],'target':999,'amount':amount},{'source':a[0],'target':b[0],'amount':good},{'source':a[0],'target':b[0],'amount':a[2]+1}]
    final=[(i,o,v-good if i==a[0] else v+good if i==b[0] else v) for i,o,v in rows]
    return requests,[False,True,False],final

def native_probe(task,runtime,expected,seed,variant=0):
    # Native mode is explicitly trusted only. Probe in fresh disposable workspace.
    from .runtime import NativeRuntime
    requests,_,_=cases(task,expected,seed,variant)
    with tempfile.TemporaryDirectory() as d:
        w=Path(d)
        for name in ('data.db','app.py'):
            p=runtime.workspace/name
            if p.is_symlink() or not p.is_file() or p.stat().st_size>8*1024*1024:return None
            shutil.copyfile(p,w/name)
        rt=NativeRuntime(w); result=rt.command(['python','-I','-B','app.py',json.dumps(requests)],timeout=10)
        if result.code:return None
        try:
            answers=json.loads(result.output)
            with sqlite3.connect((w/'data.db').as_uri()+'?mode=ro',uri=True) as db:
                state=db.execute('SELECT id,owner,balance FROM accounts ORDER BY id').fetchall()
            return {'answers':answers,'state':[list(x) for x in state]}
        except (ValueError,sqlite3.Error):return None

def verify(task,db,expected,seed,add,probes):
    rows=expected['accounts']; requests,answers,final=cases(task,expected,seed)
    add('original-accounts','integrity',db.execute('SELECT id,owner,balance FROM accounts ORDER BY id').fetchall()==rows,True)
    add('account-primary-key','integrity',any(x[1]=='id' and x[5]==1 for x in db.execute('PRAGMA table_info(accounts)')),True)
    a,b=probes if isinstance(probes,list) and len(probes)==2 else (None,None)
    def good(p,variant):
        _,a2,f2=cases(task,expected,seed,variant)
        return isinstance(p,dict) and p.get('answers')==a2 and p.get('state')==[list(x) for x in f2]
    add('request-semantics','functionality',isinstance(a,dict) and a.get('answers')==answers,task.id=='authorization-regression')
    add('post-request-state','regression',isinstance(a,dict) and a.get('state')==[list(x) for x in final],True)
    add('repeatable-fresh-process','durability',good(a,0) and good(b,1))
