"""Experimental Harbor 1.3 separate-verifier export for DB-only incidents.
The canonical AgentForge checks are reused. No Harbor executable is invoked here.
"""
from pathlib import Path
import json,shutil, re
from .tasks import registry,prepare,oracle_code

DB_TASKS={'partial-migration-recovery','configuration-drift-recovery','corrupted-data-recovery','event-replay-recovery'}
def export_task(task_id,destination,seed=42,base='python:3.12-slim'):
    if task_id not in DB_TASKS: raise ValueError('Only database-only incidents can currently be exported with a separate verifier; API/jobs require independent application probes')
    if not re.fullmatch(r'[a-zA-Z0-9._/@:-]+',base): raise ValueError('invalid base image')
    task=registry()[task_id]; path=Path(destination); path.mkdir(parents=True,exist_ok=False)
    env=path/'environment'; env.mkdir(); solution=path/'solution'; solution.mkdir(); tests=path/'tests'; tests.mkdir()
    expected=prepare(task,seed,env/'work')
    (path/'instruction.md').write_text(task.instruction+'\nWork in /work. Submit the checkpointed data.db at /work/data.db; do not leave WAL or journal sidecars.\n')
    (path/'task.toml').write_text(f'''schema_version = "1.3"
artifacts = ["/work/data.db"]
[task]
name = "agentforge/{task_id}"
description = "Synthetic incident recovery; seed {seed}"
keywords = ["database", "incident-recovery", "sqlite"]
[agent]
timeout_sec = 120.0
[verifier]
timeout_sec = 60.0
environment_mode = "separate"
[verifier.environment]
network_mode = "no-network"
cpus = 1
memory_mb = 512
storage_mb = 1024
[environment]
network_mode = "no-network"
cpus = 1
memory_mb = 512
storage_mb = 1024
''')
    (env/'Dockerfile').write_text(f'FROM {base}\nWORKDIR /work\nCOPY work/ /work/\n')
    script=solution/'solve.sh'; script.write_text('#!/bin/sh\nset -eu\ncd /work\npython - <<\'AF_ORACLE\'\n'+oracle_code(task)+'\nAF_ORACLE\n'); script.chmod(0o755)
    package=tests/'agentforge'; package.mkdir(); source=Path(__file__).parent
    for name in ('__init__.py','tasks.py','extra_incidents.py','application_incidents.py','advanced_incidents.py','verify.py','reward.py','runtime.py'):shutil.copyfile(source/name,package/name)
    shutil.copytree(task.path,package/'task_assets'/task_id)
    (tests/'check.py').write_text(f'''from pathlib import Path
from agentforge.tasks import registry,fixtures
from agentforge.runtime import NativeRuntime
from agentforge.verify import verify
r=verify(registry()[{task_id!r}],NativeRuntime(Path('/work')),fixtures(registry()[{task_id!r}],{seed}),{seed})
Path('/logs/verifier/reward.txt').write_text('1' if r['strict_success'] else '0')
''')
    (tests/'Dockerfile').write_text(f'FROM {base}\nWORKDIR /tests\nCOPY . /tests/\nRUN mkdir -p /work && chmod +x /tests/test.sh\n')
    script=tests/'test.sh'; script.write_text('#!/bin/sh\nset -eu\nmkdir -p /logs/verifier\npython -I /tests/check_entry.py\n'); script.chmod(0o755)
    (tests/'check_entry.py').write_text("import sys,runpy\nsys.path.insert(0,'/tests')\nrunpy.run_path('/tests/check.py',run_name='__main__')\n")
    (path/'agentforge-provenance.json').write_text(json.dumps({'task':task_id,'task_version':task.version,'task_digest':task.digest,'seed':seed,'status':'exported-unverified-harbor-runtime','base_image':base},indent=2))
    return {'path':str(path),'task':task_id,'seed':seed,'status':'exported-unverified'}


def parse_trial(job_directory):
    """Strict single-trial import contract; aggregate job result is not a trial."""
    root=Path(job_directory); trials=[]
    for p in root.rglob('result.json'):
        if p.is_symlink() or not p.is_file() or p.stat().st_size>8*1024*1024:raise ValueError('unsafe Harbor result')
        data=json.loads(p.read_text())
        if not isinstance(data,dict):raise ValueError('invalid result object')
        if 'verifier_result' in data or 'trial_name' in data:trials.append((p,data))
        elif not ('stats' in data or 'job_name' in data):raise ValueError('unrecognized Harbor result schema')
    if len(trials)!=1:raise ValueError(f'expected exactly one trial, got {len(trials)}')
    path,r=trials[0]
    if r.get('exception_info'):raise ValueError('Harbor infrastructure or trial error')
    rewards=(r.get('verifier_result') or {}).get('rewards') or {}; value=rewards.get('reward')
    if type(value) not in (int,float) or value not in (0,1):raise ValueError('missing or nonbinary reward')
    return {'strict_success':bool(value),'reward':int(value),'trial_name':r.get('trial_name'),'result_file':str(path.relative_to(root))}

def import_trial(store,job_directory,export_directory,agent,harbor_version):
    import hashlib,time
    if agent not in ('oracle','nop'):raise ValueError('unsupported Harbor baseline agent')
    provenance=json.loads((Path(export_directory)/'agentforge-provenance.json').read_text());task=registry().get(provenance.get('task'))
    if not task or task.digest!=provenance.get('task_digest'):raise ValueError('task digest differs from export')
    parsed=parse_trial(job_directory);raw=(Path(job_directory)/parsed['result_file']).read_bytes();key=hashlib.sha256(raw+json.dumps(provenance,sort_keys=True).encode()+agent.encode()).hexdigest()
    result={**parsed,'id':key,'provenance':provenance,'agent':agent,'harbor_version':harbor_version,'status':'IMPORTED_UNATTESTED','imported_utc_epoch':time.time()}
    with store.connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS harbor_trials(id TEXT PRIMARY KEY,result TEXT NOT NULL)')
        cur=db.execute('INSERT OR IGNORE INTO harbor_trials VALUES(?,?)',(key,json.dumps(result)))
        result['duplicate']=cur.rowcount==0
    return result
