import json, time, sys, threading, sqlite3
from pathlib import Path
import pytest
from agentforge.tasks import registry,prepare
from agentforge.runtime import NativeRuntime,run_process,EpisodeCancelled
from agentforge.verify import verify
from agentforge.engine import run_episode,Store
from agentforge.training_data import export_training,split
from agentforge.application_incidents import APP_TASKS

@pytest.mark.parametrize('task',sorted(APP_TASKS))
def test_application_mutation(task,tmp_path):
    t=registry()[task];w=tmp_path/'w';expected=prepare(t,72,w,healthy=True)
    # A static response and an altered original balance are never an acceptable repair.
    (w/'app.py').write_text('print("[]")\n')
    assert not verify(t,NativeRuntime(w),expected,72)['strict_success']
    with sqlite3.connect(w/'data.db') as db:db.execute('UPDATE accounts SET balance=0 WHERE id=1')
    assert verify(t,NativeRuntime(w),expected,72)['reward']==0

def test_real_trajectory_export(tmp_path):
    root=tmp_path/'runs'; store=Store(root)
    for agent in ('oracle','noop','scripted','scripted'):
        assert run_episode('configuration-drift-recovery',agent,12,'native',root)['status']=='COMPLETED'
    path=tmp_path/'rl.jsonl';m=export_training(store,path);assert m['records']==1 and m['exclusions']['duplicate']==1
    row=json.loads(path.read_text());assert row['action']['tool']=='execute_command' and row['next_observation']['output'] and row['strict_success'] is False and row['split']==split(row['task'])
    assert export_training(store,tmp_path/'sft.jsonl','sft')['records']==0
    assert export_training(store,tmp_path/'pref.jsonl','preference')['records']==0

def test_tampered_trajectory_rejected(tmp_path):
    root=tmp_path/'runs';r=run_episode('configuration-drift-recovery','scripted',12,'native',root);store=Store(root)
    path=store.artifacts/(r['id']+'.jsonl.gz');path.write_bytes(path.read_bytes()+b'altered')
    m=export_training(store,tmp_path/'out.jsonl');assert m['records']==0 and m['exclusions']['checksum-mismatch']==1

def test_cancel_process():
    cancel=threading.Event(); timer=threading.Timer(.2,cancel.set);timer.start();start=time.monotonic()
    try:
        with pytest.raises(EpisodeCancelled):run_process([sys.executable,'-c','import time;time.sleep(20)'],cancel=cancel.is_set,timeout=30)
        assert time.monotonic()-start<3
    finally:timer.cancel()

def test_episode_cancel_before_start(tmp_path):
    r=run_episode('configuration-drift-recovery','oracle',1,'native',tmp_path,cancel=lambda:True)
    assert r['status']=='CANCELLED' and r['strict_success'] is None

def test_live_api_workflow(tmp_path):
    pytest.importorskip('fastapi')
    from fastapi.testclient import TestClient
    from agentforge.api import create_app
    headers={'X-AgentForge-Request':'local'}
    with TestClient(create_app(tmp_path)) as client:
        job=client.post('/api/v1/experiments',headers=headers,json={'task':'configuration-drift-recovery','agent':'scripted','backend':'native'});assert job.status_code==202
        id=job.json()['id'];deadline=time.monotonic()+20
        while time.monotonic()<deadline:
            row=client.get('/api/v1/experiments/'+id).json()
            if row['status'] in ('COMPLETED','INFRASTRUCTURE_ERROR','CANCELLED'):break
            time.sleep(.1)
        assert row['status']=='COMPLETED';episode=row['result'][0]['id']
        result=client.get('/api/v1/episodes/'+episode).json();assert result['strict_success'] is False
        events=client.get('/api/v1/episodes/'+episode+'/trajectory',params={'limit':1,'offset':1}).json();assert len(events)==1 and events[0]['kind']=='action'
        exported=client.post('/api/v1/datasets/export?format=offline-rl',headers=headers);assert exported.status_code==201 and exported.json()['records']==1

def test_validation_mode_fails_closed():
    import importlib.util
    path=Path(__file__).resolve().parents[1]/'scripts'/'validate_local.py'
    spec=importlib.util.spec_from_file_location('validation',path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    assert m.verdict([{'status':'pass','required':True},{'status':'blocked','required':False}],'native')
    for status in ('blocked','fail','skipped'):
        assert not m.verdict([{'status':'pass','required':True},{'status':status,'required':True}],'release')
