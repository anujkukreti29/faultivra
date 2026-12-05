import io,json,sys,tarfile,time,sqlite3,tomllib
from pathlib import Path
import pytest
from agentforge.runtime import run_process,read_submission,Result,MAX_ARTIFACT
from agentforge.local_agent import drive,MockProvider,tool_argv
from agentforge.engine import Store,run_episode
from agentforge.tasks import registry,prepare
from agentforge.verify import verify
from agentforge.runtime import NativeRuntime
from agentforge.scheduler import Scheduler
from agentforge.analytics import summarize,calibration,wilson
from agentforge.harbor_adapter import export_task,DB_TASKS
from agentforge.rl import train,Incident

def archive(entries):
    f=io.BytesIO()
    with tarfile.open(fileobj=f,mode='w') as t:
        for name,contents in entries:
            info=tarfile.TarInfo(name)
            if contents is None:info.type=tarfile.SYMTYPE;info.linkname='/etc/passwd';t.addfile(info)
            else:info.size=len(contents);t.addfile(info,io.BytesIO(contents))
    return f.getvalue()

def test_process_output_and_deadline():
    r=run_process([sys.executable,'-c','import sys;sys.stdout.buffer.write(b"a"*1000000)'],limit=1024);assert r.code==0 and r.truncated and len(r.raw)==1024
    r=run_process([sys.executable,'-c','import sys;sys.stdout.buffer.write(b"a"*1000000)'],limit=1024,hard_limit=True);assert r.code==125 and r.truncated
    r=run_process([sys.executable,'-c','import time;time.sleep(60)'],timeout=.25);assert r.code==124 and r.duration<5

def test_background_process_cleanup():
    if sys.platform=='win32':pytest.skip('POSIX process groups only')
    r=run_process([sys.executable,'-c','import subprocess,sys;subprocess.Popen([sys.executable,"-c","import time;time.sleep(60)"])'],timeout=3);assert r.duration<5

@pytest.mark.parametrize('entries',[[('../data.db',b'x')],[('data.db',None)],[('data.db',b'a'),('data.db',b'b')],[('data.db',b'a'),('data.db-wal',b'b')],[('wrong',b'a')]])
def test_archive_reject(entries):
    with pytest.raises(ValueError):read_submission(archive(entries),{'data.db'})

def test_archive_accept_and_malformed():
    assert read_submission(archive([('work/data.db',b'ok')]),{'data.db'})=={'data.db':b'ok'}
    with pytest.raises((ValueError,tarfile.TarError)):read_submission(b'not a tar',{'data.db'})
    with pytest.raises(ValueError):read_submission(b'x'*(MAX_ARTIFACT+1024*1024+1),{'data.db'})

def test_wal_rejected(tmp_path):
    (tmp_path/'data.db').write_bytes(b'a');(tmp_path/'data.db-wal').write_bytes(b'b')
    with pytest.raises(ValueError):NativeRuntime(tmp_path).snapshot('data.db',tmp_path/'target')

@pytest.mark.parametrize('task,sql',[('corrupted-data-recovery','DELETE FROM backup WHERE id=1'),('event-replay-recovery','DELETE FROM events WHERE seq=1'),('configuration-drift-recovery',"UPDATE effective SET value='false' WHERE key='tls_required'")])
def test_new_task_integrity_mutation(task,sql,tmp_path):
    t=registry()[task];w=tmp_path/'w';expected=prepare(t,31,w,healthy=True)
    with sqlite3.connect(w/'data.db') as db:db.execute(sql)
    r=verify(t,NativeRuntime(w),expected,31);assert not r['strict_success'] and r['reward']==0

@pytest.mark.parametrize('task,sql',[('corrupted-data-recovery','UPDATE records SET amount=amount+1 WHERE id=1'),('event-replay-recovery','UPDATE projection SET balance=0'),('configuration-drift-recovery',"DELETE FROM effective WHERE key='region'")])
def test_new_task_incomplete_mutation(task,sql,tmp_path):
    t=registry()[task];w=tmp_path/'w';expected=prepare(t,31,w,healthy=True)
    with sqlite3.connect(w/'data.db') as db:db.execute(sql)
    assert not verify(t,NativeRuntime(w),expected,31)['strict_success']

def test_mock_agent_and_limits():
    calls=[];events=[]
    def action(argv,timeout):calls.append(argv);return Result(0,'ok',0.)
    p=MockProvider([{'tool':'read_file','path':'../secret'},{'tool':'list_directory','path':'.'},{'tool':'submit_solution'}]);r=drive('incident',action,'test',provider=p,record=lambda **e:events.append(e))
    assert r['termination']=='submitted' and r['generated_tokens']==30 and len(calls)==1 and calls[0][-2:]==['list_directory','.'] and calls[0][:4]==['python','-I','-B','-c'] and events[0]['kind']=='invalid_tool'
    r=drive('incident',action,'test',provider=MockProvider([{'tool':'execute_command','argv':['ls']}]*5));assert r['termination']=='repeated_action'
    assert drive('incident',action,'test',provider=MockProvider([]),cancel=lambda:True)['termination']=='cancelled'
    with pytest.raises(ValueError):tool_argv({'tool':'apply_patch','path':'/etc/passwd','old':'a','new':'b'})

def test_autonomous_gate(tmp_path,monkeypatch):
    monkeypatch.setattr('agentforge.capabilities.docker_available',lambda:False)
    with pytest.raises(ValueError,match='disabled'):run_episode('configuration-drift-recovery','local',backend='docker',root=tmp_path)

def test_rl_train():
    r=train(3000,7,300);assert r['evaluation']['learned']['success_rate']>.95;assert r['evaluation']['random']['success_rate']<.5;assert r['evaluation']['scripted']['success_rate']==1
    assert r==train(3000,7,300)
    env=Incident();env.reset(42)
    for i in range(10):s,r,t,tr,info=env.step(0)
    assert tr and not t

def test_gym_contract():
    gym=pytest.importorskip('gymnasium');from gymnasium.utils.env_checker import check_env
    from agentforge.rl import DiscreteIncidentEnv
    check_env(DiscreteIncidentEnv(),skip_render_check=True)

@pytest.mark.parametrize('task',sorted(DB_TASKS))
def test_harbor_export(task,tmp_path):
    path=tmp_path/'export';export_task(task,path,42);spec=tomllib.loads((path/'task.toml').read_text());assert spec['verifier']['environment_mode']=='separate' and spec['artifacts']==['/work/data.db'];assert (path/'tests'/'Dockerfile').is_file();assert not (path/'environment'/'solution').exists();assert (path/'solution'/'solve.sh').is_file()
    # The export uses the canonical seed and exact trusted check logic. Real Harbor execution is not exercised.
    w=path/'environment'/'work'; t=registry()[task]; from agentforge.tasks import fixtures,apply_oracle
    expected=fixtures(t,42);assert not verify(t,NativeRuntime(w),expected,42)['strict_success'];apply_oracle(t,w);assert verify(t,NativeRuntime(w),expected,42)['strict_success']

def test_scheduler_and_analytics(tmp_path):
    s=Scheduler(tmp_path,min_ram=0,min_disk=0);a=s.enqueue('configuration-drift-recovery',priority=0);b=s.enqueue('event-replay-recovery',priority=5);c=s.enqueue('corrupted-data-recovery');assert s.cancel(c['id'])['status']=='CANCELLED'
    result=s.run_once();assert result['id']==b['id'] and result['status']=='COMPLETED' and result['result'][0]['strict_success'];assert s.get(a['id'])['status']=='QUEUED'
    assert s.run_once()['id']==a['id'];assert s.run_once() is None
    out=summarize(Store(tmp_path));assert out['groups'][0]['n']==2 and out['groups'][0]['success_rate']==1;assert all(x['difficulty']=='uncalibrated' for x in calibration(Store(tmp_path)))
    assert wilson(0,0) is None and wilson(5,10)[0]<.5<wilson(5,10)[1]

def test_api_queue_and_dashboard(tmp_path):
    pytest.importorskip('fastapi');from fastapi.testclient import TestClient
    from agentforge.api import create_app
    app=create_app(tmp_path);client=TestClient(app);payload={'task':'configuration-drift-recovery'};assert client.post('/api/v1/experiments',json=payload).status_code==403
    h={'X-AgentForge-Request':'local'};assert client.post('/api/v1/experiments',json=payload,headers={**h,'Origin':'https://bad.example'}).status_code==403
    res=client.post('/api/v1/experiments',json=payload,headers=h);assert res.status_code==202;id=res.json()['id'];assert client.get('/api/v1/experiments/'+id).json()['status']=='QUEUED';assert client.post('/api/v1/experiments/'+id+'/cancel',headers=h).json()['status']=='CANCELLED'
    assert client.get('/').status_code==200 and 'AgentForge' in client.get('/').text
    assert client.get('/api/v1/health',headers={'Host':'bad.example'}).status_code==403

def test_execution_replay(tmp_path):
    from agentforge.replay import execute_replay
    r=run_episode('configuration-drift-recovery','oracle',42,'native',tmp_path)
    assert r['strict_success'] and execute_replay(Store(tmp_path),r['id'])['equivalent_observed_outcome']

def test_external_probe_results_used(tmp_path):
    t=registry()['api-contract-recovery'];w=tmp_path/'w';expected=prepare(t,13,w,healthy=True)
    class NoCommand(NativeRuntime):
        def command(self,*a,**k):raise AssertionError('checker must not run candidate code')
    rows=expected['invoices'];actual=[[200,{'id':i,'total_cents':a,'currency':c}] for i,a,c in rows]+[[404,{'error':'not found'}],[401,{'error':'unauthorized'}],[200,{'status':'ok'}]]
    assert verify(t,NoCommand(w),expected,13,probe_results=[actual,actual])['strict_success']
    actual[-2]=[200,{}];assert not verify(t,NoCommand(w),expected,13,probe_results=[actual,actual])['strict_success']

def test_measured_efficiency_reward():
    from agentforge.reward import Check,evaluate
    checks=[Check('f','functionality',True),Check('i','integrity',True,True),Check('r','regression',True),Check('d','durability',True)]
    result=evaluate(checks,efficiency=.5);assert result['strict_success'] and result['reward']==.975
