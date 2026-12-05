import json,threading,time,sys,importlib.util
from pathlib import Path
import pytest
from agentforge.engine import run_episode,Store
from agentforge.runtime import docker_available,run_process,EpisodeCancelled
from agentforge.training_data import export_training
from agentforge.local_agent import TOOL_EXAMPLES,tool_argv
from agentforge.application_incidents import cases
from agentforge.tasks import registry,fixtures
from agentforge.harbor_adapter import parse_trial,import_trial,export_task

@pytest.mark.parametrize('tool',TOOL_EXAMPLES)
def test_tool_examples_contract(tool):
    argv=tool_argv(tool)
    assert (argv is None)==(tool['tool']=='submit_solution')

def test_positive_training_workflow(tmp_path):
    root=tmp_path/'runs'; store=Store(root)
    pos=run_episode('cache-consistency-recovery','scripted-recovery',72,'native',root)
    neg=run_episode('cache-consistency-recovery','scripted',72,'native',root)
    assert pos['strict_success'] is True and neg['strict_success'] is False
    for kind,count in [('offline-rl',3),('sft',2),('preference',1)]:
        p=tmp_path/f'{kind}.jsonl'; m=export_training(store,p,kind);assert m['records']==count
        rows=[json.loads(x) for x in p.read_text().splitlines()];assert len(rows)==count and all(r['split']=='train' for r in rows)
        if kind=='offline-rl':assert sum(r['terminated'] for r in rows)==2
        if kind=='preference':assert rows[0]['chosen_reward']>rows[0]['rejected_reward'] and len(rows[0]['chosen'])==2

def test_probe_variants():
    for id in ('authorization-regression','cache-consistency-recovery','transaction-atomicity-recovery','race-condition-recovery'):
        task=registry()[id];expected=fixtures(task,42);assert cases(task,expected,42,0)!=cases(task,expected,42,1)

def test_advanced_rl_frozen_policy():
    from agentforge.advanced_rl import train
    r=train(12000,23,150);e=r['evaluation'];assert r['policy_frozen_during_evaluation'] and r['unseen_mask'] not in r['train_masks']
    assert e['learned']['unseen-triple-fault']['success_rate']>e['random']['unseen-triple-fault']['success_rate']

def test_harbor_exact_trial_and_duplicate(tmp_path):
    job=tmp_path/'job';job.mkdir(); trial=job/'trial';trial.mkdir(); result=trial/'result.json';result.write_text(json.dumps({'trial_name':'t','verifier_result':{'rewards':{'reward':1.0}},'exception_info':None}))
    assert parse_trial(job)['reward']==1
    ex=tmp_path/'export';export_task('configuration-drift-recovery',ex);store=Store(tmp_path/'runs')
    assert not import_trial(store,job,ex,'oracle','synthetic-test')['duplicate'];assert import_trial(store,job,ex,'oracle','synthetic-test')['duplicate']
    other=job/'extra';other.mkdir();(other/'result.json').write_text(result.read_text())
    with pytest.raises(ValueError,match='exactly one'):parse_trial(job)
    (other/'result.json').unlink();result.write_text(json.dumps({'trial_name':'t','exception_info':{'error':'failed'}}))
    with pytest.raises(ValueError,match='error'):parse_trial(job)

def test_provider_client_deadline(monkeypatch):
    from agentforge.local_agent import HTTPProvider
    # Real subprocess deadline, no external server. Simulate a stuck HTTP worker.
    original=run_process
    def stuck(argv,**kwargs):return original([sys.executable,'-c','import time;time.sleep(60)'],**kwargs)
    monkeypatch.setattr('agentforge.runtime.run_process',stuck)
    flag=threading.Event();timer=threading.Timer(.2,flag.set);timer.start();start=time.monotonic()
    try:
        with pytest.raises(EpisodeCancelled):HTTPProvider().complete_bounded([], 'test',4096,128,20,flag.is_set)
        assert time.monotonic()-start<3
    finally:timer.cancel()

def test_capability_gate_cannot_be_env_overridden(monkeypatch):
    from agentforge.capabilities import require_autonomous
    monkeypatch.setenv('AGENTFORGE_ALLOW_UNSAFE','1');monkeypatch.setattr('agentforge.capabilities.docker_available',lambda:False)
    with pytest.raises(ValueError,match='disabled'):require_autonomous()

@pytest.mark.skipif(not docker_available(),reason='Docker daemon unavailable')
def test_docker_security_real():
    from agentforge.capabilities import isolation_probe
    assert isolation_probe().startswith('sha256:')

@pytest.mark.skipif(not docker_available() or not importlib.util.find_spec('gymnasium'),reason='Docker/Gymnasium unavailable')
def test_canonical_gym_real(tmp_path):
    from gymnasium.utils.env_checker import check_env
    from agentforge.canonical_gym import CanonicalIncidentEnv
    env=CanonicalIncidentEnv(root=tmp_path,steps=4)
    try:check_env(env,skip_render_check=True);obs,_=env.reset(seed=42);assert env.observation_space.contains(obs);_,_,t,tr,_=env.step('{"tool":"submit_solution"}');assert t and not tr
    finally:env.close()
