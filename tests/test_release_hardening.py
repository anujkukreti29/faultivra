import importlib.util,json,sqlite3
from pathlib import Path
import pytest
from agentforge.engine import Store,run_episode
from agentforge.training_data import export_training


def load_script(name):
    spec=importlib.util.spec_from_file_location(name,Path(__file__).resolve().parents[1]/'scripts'/f'{name}.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module


def test_store_closes_connection_and_rolls_back(tmp_path):
    s=Store(tmp_path)
    with pytest.raises(RuntimeError):
        with s.connect() as db:
            db.execute("INSERT INTO episodes VALUES ('x','t','a',1,'RUNNING',0,NULL)")
            raise RuntimeError('abort')
    with pytest.raises(sqlite3.ProgrammingError):db.execute('SELECT 1')
    assert s.list()==[]


def test_coordinated_failure_retains_evidence(tmp_path,monkeypatch):
    m=load_script('coordinated_acceptance')
    def refuse(**kw):raise ValueError('daemon unavailable')
    monkeypatch.setattr(m,'require_autonomous',refuse)
    path=tmp_path/'evidence';r=m.coordinate(path,'ollama','example',True)
    assert set(r)=={'docker-security','docker-baselines','canonical-gym','autonomous-recovery','target-performance'}
    assert all(v['status']=='blocked' for v in r.values())
    assert json.loads((path/'summary.json').read_text())==r


def test_failure_analysis_actual_trajectory(tmp_path):
    t='cache-consistency-recovery';root=tmp_path/'runs'
    assert run_episode(t,'scripted-recovery',42,'native',root)['strict_success'] is True
    assert run_episode(t,'scripted',42,'native',root)['strict_success'] is False
    out=tmp_path/'failure.jsonl';m=export_training(Store(root),out,'failure-analysis')
    assert m['records']==1
    r=json.loads(out.read_text());assert r['strict_success'] is False and r['terminated'] is True and r['agent']=='scripted'
