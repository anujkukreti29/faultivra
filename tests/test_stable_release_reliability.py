import importlib.util,json,subprocess,sys,time,uuid
from pathlib import Path
import pytest
from agentforge.admission import Admission,GIB,MIB,memory_requirement
from agentforge.engine import Recorder,Store,run_episode
from agentforge.scheduler import Scheduler
ROOT=Path(__file__).resolve().parents[1]
TASK='configuration-drift-recovery'
def script(name):
    spec=importlib.util.spec_from_file_location(name,ROOT/'scripts'/f'{name}.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

def test_worker_crash_recovery_and_queue_progress(tmp_path):
    scheduler=Scheduler(tmp_path);a=scheduler.enqueue(TASK,priority=5);b=scheduler.enqueue(TASK);ep=uuid.uuid4().hex
    code='''import os,sys
from agentforge.scheduler import Scheduler
from agentforge.engine import Recorder
s=Scheduler(sys.argv[1]); ep=sys.argv[2]
with s._worker_lock() as acquired:
 assert acquired
 job=s._claim(); assert job['id']==sys.argv[3]
 s.store.start(ep,job['config']['task'],'oracle',42);s.store.status(ep,'RUNNING');Recorder(s.store,ep).event('started')
 with s.store.connect() as db:db.execute('UPDATE experiments SET episode_id=? WHERE id=?',(ep,job['id']))
 os._exit(0)
'''
    subprocess.run([sys.executable,'-c',code,str(tmp_path),ep,a['id']],cwd=ROOT,check=True,timeout=10)
    assert scheduler.get(a['id'])['status']=='RUNNING'
    result=scheduler.run_once();assert result['id']==b['id'] and result['status']=='COMPLETED'
    assert scheduler.get(a['id'])['status']=='INTERRUPTED' and scheduler.get(a['id'])['result'][0]['id']==ep
    assert scheduler.store.get(ep)['status']=='INTERRUPTED' and scheduler.store.get(ep)['strict_success'] is None
    assert scheduler.store.events(ep)[0]['kind']=='started'

def test_live_worker_cannot_be_recovered(tmp_path):
    a,b=Scheduler(tmp_path),Scheduler(tmp_path);job=a.enqueue(TASK)
    with a._worker_lock() as acquired:
        assert acquired and a._claim()['id']==job['id'];assert b.run_once() is None
        with pytest.raises(RuntimeError,match='worker is active'):b.recover_interrupted()
        assert a.get(job['id'])['status']=='RUNNING'
    assert b.recover_interrupted()==1 and b.get(job['id'])['status']=='INTERRUPTED'

def test_pre_cancel_does_not_wait_for_admission(tmp_path):
    with Admission(tmp_path/'held'):
        start=time.monotonic();r=run_episode(TASK,'oracle',42,'native',tmp_path/'cancelled',cancel=lambda:True)
        assert time.monotonic()-start<2 and r['status']=='CANCELLED' and r['strict_success'] is None

def test_workload_admission_uses_model_and_memory(monkeypatch,tmp_path):
    import agentforge.admission as admission
    assert memory_requirement('native')==512*MIB and memory_requirement('docker')==3*GIB
    assert memory_requirement('docker','local','balanced',6*GIB)>memory_requirement('docker','local','balanced',2*GIB)
    monkeypatch.setattr(admission,'available_memory',lambda:2*GIB)
    with pytest.raises(RuntimeError,match='estimated workload reserve'):
        with Admission(tmp_path,backend='docker'):pytest.fail('over-budget Docker workload admitted')
    with Admission(tmp_path):pass

def test_release_requires_complete_unique_required_evidence():
    m=script('validate_local');checks=[{'name':n,'status':'pass','required':True} for n in sorted(m.required_release_checks())]
    assert m.verdict(checks,'release');assert not m.verdict(checks[:-1],'release');assert not m.verdict(checks+[checks[0]],'release')
    optional=[dict(c,required=False) if c['name']=='autonomous-browser' else c for c in checks]
    assert not m.verdict(optional,'release') and 'autonomous-browser' in m.missing_release_checks(optional)

def test_dependency_lock_refuses_unpinned_or_online_requirements(tmp_path):
    m=script('wheel_smoke');lock=tmp_path/'requirements.txt';lock.write_text('pytest==8.4.1 --hash=sha256:'+'a'*64+'\n');m.validate_lock(lock)
    for value in ('pytest>=8','pytest==8.4.1','-r other.txt','pkg @ https://example.org/pkg.whl'):
        lock.write_text(value+'\n')
        with pytest.raises(ValueError):m.validate_lock(lock)

def test_episode_stream_resumes_and_emits_end(tmp_path):
    pytest.importorskip('fastapi');from fastapi.testclient import TestClient
    from agentforge.api import create_app
    store=Store(tmp_path);ep=uuid.uuid4().hex;store.start(ep,TASK,'oracle',42);rec=Recorder(store,ep)
    rec.event('started');rec.event('action');rec.event('verified');store.status(ep,'COMPLETED',{'id':ep,'status':'COMPLETED','trajectory_sha256':rec.finish()})
    r=TestClient(create_app(tmp_path)).get(f'/api/v1/episodes/{ep}/events',headers={'Last-Event-ID':'1'})
    assert r.status_code==200 and 'id: 1\n' not in r.text and 'id: 2\n' in r.text and 'id: 3\n' in r.text
    assert 'event: end\n' in r.text and '"status": "COMPLETED"' in r.text

def test_browser_is_explicitly_blocked_when_security_unavailable(tmp_path,monkeypatch):
    m=script('coordinated_acceptance')
    def refuse(**kw):raise RuntimeError('Docker unavailable')
    monkeypatch.setattr(m,'require_autonomous',refuse);e=m.coordinate(tmp_path/'coord','ollama','example',True,True)
    assert e['autonomous-browser']['status']=='blocked' and json.loads((tmp_path/'coord'/'summary.json').read_text())==e
