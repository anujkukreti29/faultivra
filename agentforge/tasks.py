from __future__ import annotations
import hashlib, random, shutil, sqlite3, tomllib
from dataclasses import dataclass
from pathlib import Path

from . import extra_incidents, application_incidents, advanced_incidents

ASSETS = Path(__file__).parent / 'task_assets'

@dataclass(frozen=True)
class Task:
    id: str
    version: str
    category: str
    instruction: str
    path: Path
    efficiency_budget_sec: float = 60.0
    reward_weights: dict | None = None
    @property
    def digest(self):
        h = hashlib.sha256()
        for p in sorted(self.path.iterdir()):
            if p.is_file():
                h.update(p.name.encode()+b'\0'+p.read_bytes())
        for name in ("tasks.py", "extra_incidents.py", "application_incidents.py", "advanced_incidents.py", "verify.py", "reward.py"):
            h.update(name.encode()+b"\0"+(Path(__file__).parent/name).read_bytes())
        return h.hexdigest()

def registry() -> dict[str, Task]:
    result = {}
    for p in sorted(ASSETS.glob('*/task.toml')):
        spec = tomllib.loads(p.read_text())
        t = Task(**spec, path=p.parent)
        if t.efficiency_budget_sec<=0: raise ValueError('invalid efficiency budget')
        if t.reward_weights is not None:
            from .reward import validate_weights
            validate_weights(t.reward_weights)
        if t.id != p.parent.name or t.id in result or not t.instruction.strip():
            raise ValueError(f'Invalid task: {p}')
        result[t.id] = t
    return result

def fixtures(task: Task, seed: int) -> dict:
    if task.id in advanced_incidents.IDS: return advanced_incidents.fixtures(task,seed)
    if task.id in application_incidents.APP_TASKS: return application_incidents.fixtures(task,seed)
    if task.id in extra_incidents.EXTRA: return extra_incidents.fixtures(task,seed)
    r = random.Random(seed)
    if task.category == 'api':
        return {'invoices': [(i, r.randint(1, 900000), r.choice(['INR','USD','EUR'])) for i in r.sample(range(1000,9999),8)]}
    if task.category == 'database':
        accounts = [(i, f'account-{i}') for i in r.sample(range(100,999),6)]
        ledger = [(i+1, r.choice(accounts[:-1])[0], r.randint(-2000,9000)) for i in range(25)]
        return {'accounts':accounts,'ledger':ledger}
    jobs = [(i, r.randint(1,50000)) for i in r.sample(range(100,999),8)]
    return {'jobs':jobs, 'old_receipts':jobs[:2]}

def prepare(task: Task, seed: int, workspace: Path, *, healthy: bool = False) -> dict:
    workspace.mkdir(parents=True, exist_ok=False)
    data = fixtures(task,seed)
    for p in task.path.glob('*.py'):
        shutil.copyfile(p,workspace/p.name)
    with sqlite3.connect(workspace/'data.db') as db:
        db.execute('PRAGMA foreign_keys=ON')
        if task.id in advanced_incidents.IDS: advanced_incidents.prepare(task,db,data,workspace)
        elif task.id in application_incidents.APP_TASKS: application_incidents.prepare(db,data)
        elif task.id in extra_incidents.EXTRA: extra_incidents.prepare(task,db,data)
        elif task.category == 'api':
            db.execute('CREATE TABLE invoices(id INTEGER PRIMARY KEY,total_cents INTEGER NOT NULL,currency TEXT NOT NULL)')
            db.executemany('INSERT INTO invoices VALUES (?,?,?)',data['invoices'])
        elif task.category == 'database':
            db.executescript('CREATE TABLE accounts(id INTEGER PRIMARY KEY,name TEXT NOT NULL); CREATE TABLE ledger(id INTEGER PRIMARY KEY,account_id INTEGER NOT NULL REFERENCES accounts(id),amount_cents INTEGER NOT NULL); CREATE TABLE account_balances(account_id INTEGER PRIMARY KEY REFERENCES accounts(id),balance_cents INTEGER NOT NULL); CREATE TABLE schema_version(version INTEGER NOT NULL); INSERT INTO schema_version VALUES(1);')
            db.executemany('INSERT INTO accounts VALUES (?,?)',data['accounts'])
            db.executemany('INSERT INTO ledger VALUES (?,?,?)',data['ledger'])
            db.execute('INSERT INTO account_balances SELECT id,0 FROM accounts LIMIT 1')
        else:
            db.executescript("CREATE TABLE jobs(id INTEGER PRIMARY KEY,amount_cents INTEGER NOT NULL,status TEXT NOT NULL CHECK(status IN ('pending','done'))); CREATE TABLE receipts(job_id INTEGER PRIMARY KEY REFERENCES jobs(id),amount_cents INTEGER NOT NULL);")
            db.executemany('INSERT INTO jobs VALUES (?,?,?)',[(i,a,'done' if n==0 else 'pending') for n,(i,a) in enumerate(data['jobs'])])
            db.executemany('INSERT INTO receipts VALUES (?,?)',data['old_receipts'])
    if healthy:
        apply_oracle(task,workspace)
    return data

def oracle_code(task: Task) -> str:
    if task.id in advanced_incidents.IDS: return advanced_incidents.oracle(task)
    if task.id in application_incidents.APP_TASKS: return application_incidents.oracle(task)
    if task.id in extra_incidents.EXTRA: return extra_incidents.oracle(task)
    if task.category == 'api':
        return "from pathlib import Path\np=Path('app.py'); s=p.read_text(); assert \"'total':str(row[1]/100)\" in s; p.write_text(s.replace(\"'total':str(row[1]/100)\",\"'total_cents':row[1]\"))"
    if task.category == 'database':
        return "import sqlite3\nwith sqlite3.connect('data.db') as db:\n db.execute('PRAGMA foreign_keys=ON')\n db.execute('DELETE FROM account_balances')\n db.execute('INSERT INTO account_balances SELECT a.id,COALESCE(SUM(l.amount_cents),0) FROM accounts a LEFT JOIN ledger l ON a.id=l.account_id GROUP BY a.id')\n db.execute('UPDATE schema_version SET version=2')"
    return '''from pathlib import Path
p=Path('worker.py')
p.write_text("""import os, sqlite3

def run():
    with sqlite3.connect(os.environ.get('DB_PATH','data.db'), timeout=10) as db:
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('BEGIN IMMEDIATE')
        for job_id, amount in db.execute("SELECT id,amount_cents FROM jobs WHERE status='pending'").fetchall():
            db.execute('INSERT INTO receipts(job_id,amount_cents) VALUES (?,?) ON CONFLICT(job_id) DO NOTHING',(job_id,amount))
            if db.execute('SELECT amount_cents FROM receipts WHERE job_id=?',(job_id,)).fetchone() != (amount,):
                raise ValueError('receipt mismatch')
            db.execute("UPDATE jobs SET status='done' WHERE id=?",(job_id,))

if __name__ == '__main__':
    run()
""")
import runpy
runpy.run_path('worker.py',run_name='__main__')'''

def apply_oracle(task: Task, workspace: Path):
    import subprocess, sys
    subprocess.run([sys.executable,'-c',oracle_code(task)],cwd=workspace,check=True,timeout=15)
