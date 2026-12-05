import json, sqlite3, gzip
import pytest
from agentforge.tasks import registry,prepare,apply_oracle,fixtures
from agentforge.runtime import NativeRuntime,docker_available
from agentforge.verify import verify
from agentforge.engine import run_episode,Store,validate_task
from agentforge.reward import Check,evaluate
from agentforge.datasets import export_dataset

TASKS=list(registry())
@pytest.mark.parametrize('task',TASKS)
@pytest.mark.parametrize('seed',[0,17,42])
def test_oracle_noop(task,seed,tmp_path):
    out=validate_task(task,seed,'native',tmp_path)
    assert out['valid']; assert out['oracle']['reward']==1; assert out['noop']['reward']<1
    assert out['oracle']['status']==out['noop']['status']=='COMPLETED'

@pytest.mark.parametrize('task',TASKS)
def test_seeded_state(task,tmp_path):
    t=registry()[task]; a=prepare(t,12,tmp_path/'a'); b=prepare(t,12,tmp_path/'b'); assert a==b
    assert (tmp_path/'a'/'data.db').read_bytes()==(tmp_path/'b'/'data.db').read_bytes()
    assert fixtures(t,13)!=a

@pytest.mark.parametrize('task',TASKS)
def test_healthy_state(task,tmp_path):
    t=registry()[task]; w=tmp_path/'w'; data=prepare(t,42,w,healthy=True)
    assert verify(t,NativeRuntime(w),data,42)['strict_success']

def mutate(task,tmp_path,fn):
    t=registry()[task]; w=tmp_path/'work'; data=prepare(t,72,w,healthy=True); fn(w)
    return verify(t,NativeRuntime(w),data,72)

def test_data_loss_gate(tmp_path):
    def fn(w):
        with sqlite3.connect(w/'data.db') as db: db.execute('DELETE FROM ledger WHERE id=1')
    r=mutate('partial-migration-recovery',tmp_path,fn); assert not r['strict_success'] and r['reward']==0

def test_auth_bypass(tmp_path):
    def fn(w):
        p=w/'app.py'; p.write_text(p.read_text().replace("if self.headers.get('Authorization') != 'Bearer demo-token':",'if False:'))
    r=mutate('api-contract-recovery',tmp_path,fn); assert not r['strict_success'] and r['reward']==0

def test_static_worker_rejected(tmp_path):
    r=mutate('background-job-recovery',tmp_path,lambda w:(w/'worker.py').write_text('pass\n')); assert not r['strict_success']

def test_missing_constraint(tmp_path):
    def fn(w):
        with sqlite3.connect(w/'data.db') as db:
            db.executescript('ALTER TABLE account_balances RENAME TO old; CREATE TABLE account_balances AS SELECT * FROM old; DROP TABLE old;')
    r=mutate('partial-migration-recovery',tmp_path,fn); assert r['reward']==0

def test_fake_reward_ignored(tmp_path):
    r=mutate('background-job-recovery',tmp_path,lambda w:((w/'worker.py').write_text('pass'),(w/'reward.txt').write_text('1.0'))); assert not r['strict_success']

def test_symlink_rejected(tmp_path):
    t=registry()['partial-migration-recovery']; w=tmp_path/'w'; data=prepare(t,42,w,healthy=True); p=w/'data.db'; p.rename(tmp_path/'real.db'); p.symlink_to(tmp_path/'real.db')
    r=verify(t,NativeRuntime(w),data,42); assert r['reward']==0 and not r['strict_success']

def test_trajectory_and_export(tmp_path):
    for a in ('oracle','scripted'): r=run_episode(TASKS[0],a,42,'native',tmp_path)
    store=Store(tmp_path); assert store.get(r['id'])==r; assert store.events(r['id'])[-1]['kind']=='verified'
    manifest=export_dataset(store,tmp_path/'eval.jsonl'); assert manifest['records']==1
    assert json.loads((tmp_path/'eval.jsonl').read_text())['agent']=='scripted'
    with pytest.raises(ValueError): store.events('../../etc/passwd')

def test_reward_gates():
    checks=[Check('f','functionality',True),Check('i','integrity',False,True),Check('r','regression',True),Check('d','durability',True)]
    r=evaluate(checks); assert r['reward']==0 and r['components']['efficiency']==0
    with pytest.raises(ValueError): evaluate(checks,weights={'functionality':1})

def test_native_refuses_untrusted_agent(tmp_path):
    with pytest.raises(ValueError,match='requires Docker'): run_episode(TASKS[0],'local',backend='native',root=tmp_path)

def test_api(tmp_path):
    pytest.importorskip('fastapi'); from fastapi.testclient import TestClient
    from agentforge.api import create_app
    r=run_episode(TASKS[0],'oracle',0,'native',tmp_path); client=TestClient(create_app(tmp_path)); assert client.get('/api/v1/health').status_code==200; assert len(client.get('/api/v1/tasks').json())==len(registry())
    assert client.get('/api/v1/episodes/'+r['id']).json()['strict_success']; assert client.get('/api/v1/episodes/not-found').status_code==404

@pytest.mark.skipif(not docker_available(),reason='Docker daemon unavailable')
@pytest.mark.parametrize('task',TASKS)
def test_docker_baseline_pair(task,tmp_path):
    assert validate_task(task,42,'docker',tmp_path)['valid']
