import json
import pytest
from agentforge.tasks import registry,prepare
from agentforge.runtime import NativeRuntime
from agentforge.verify import verify
from agentforge.advanced_incidents import IDS,cases
from agentforge.engine import run_episode,Store
from agentforge.training_data import export_training

@pytest.mark.parametrize('task',sorted(IDS))
def test_advanced_mutation_rejected(task,tmp_path):
    t=registry()[task];w=tmp_path/'w';e=prepare(t,79,w,healthy=True)
    # Reject a service that emits a fixed response instead of preserving dynamic behavior.
    (w/'app.py').write_text('import sys,json\nprint(json.dumps({"status":"ready"}),flush=True)\nfor line in sys.stdin: print(json.dumps({"status":200,"amount":0}),flush=True)\n')
    assert verify(t,NativeRuntime(w),e,79)['strict_success'] is False

def test_training_multiple_families(tmp_path):
    root=tmp_path/'runs'
    for task in ('memory-leak-recovery','deployment-rollback-recovery'):
        assert run_episode(task,'scripted-recovery',79,'native',root)['strict_success'] is True
        assert run_episode(task,'scripted',79,'native',root)['strict_success'] is False
    store=Store(root)
    for kind,count in [('offline-rl',6),('sft',4),('preference',2)]:
        m=export_training(store,tmp_path/(kind+'.jsonl'),kind);assert m['records']==count

def test_saved_rl_policy_reproducible():
    from agentforge.advanced_rl import train,evaluate_saved
    p=train(1200,7,20)['policy'];assert evaluate_saved(p,20)==evaluate_saved(json.loads(json.dumps(p)),20)

def test_rl_reference_api(tmp_path):
    from fastapi.testclient import TestClient
    from agentforge.api import create_app
    with TestClient(create_app(tmp_path)) as client:
        r=client.get('/api/v1/rl/reference');assert r.status_code==200 and 'independent_policy_evaluation' in r.json() and 'policy' not in r.json()
        assert len(client.get('/api/v1/tasks').json())==15
