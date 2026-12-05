"""Build and install a wheel in a clean isolated venv, with no index access."""
import argparse,json,os,subprocess,sys,tempfile,venv,zipfile,re,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def validate_lock(path):
    # Offline only: exact versions and hashes, no URLs, includes, or pip directives.
    pattern=r'[A-Za-z0-9][A-Za-z0-9_.-]*==[A-Za-z0-9][A-Za-z0-9_.+!-]*(?:\s+--hash=sha256:[0-9a-f]{64})+'
    entries=[line.strip() for line in path.read_text().splitlines() if line.strip() and not line.lstrip().startswith('#')]
    if not entries or any(not re.fullmatch(pattern,line) for line in entries):
        raise ValueError('dependency lock must contain exact name==version pins and SHA-256 hashes, one package per line')


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);p.add_argument('--wheelhouse');p.add_argument('--dependency-lock');a=p.parse_args();out=Path(a.output).resolve();out.mkdir(parents=True,exist_ok=False)
    if bool(a.wheelhouse)!=bool(a.dependency_lock):p.error('wheelhouse and dependency lock must be supplied together')
    lock=Path(a.dependency_lock).resolve() if a.dependency_lock else None
    if lock:
        validate_lock(lock)
        wheelhouse=Path(a.wheelhouse).resolve()
        if not wheelhouse.is_dir():raise ValueError('wheelhouse is not a directory')
        (out/'dependency-lock.txt').write_bytes(lock.read_bytes())
    with tempfile.TemporaryDirectory(prefix='af-wheel-') as d:
        d=Path(d);wheels=out/'wheels';wheels.mkdir()
        subprocess.run([sys.executable,'-m','pip','wheel','--no-index','--no-build-isolation','--no-deps',str(ROOT),'-w',str(wheels)],check=True,cwd=d,timeout=90)
        wheel=next(wheels.glob('*.whl'));venv.EnvBuilder(with_pip=True).create(d/'venv');py=d/'venv/bin/python'
        subprocess.run([str(py),'-m','pip','install','--no-index','--no-deps',str(wheel)],check=True,cwd=d,timeout=60)
        if lock:
            subprocess.run([str(py),'-m','pip','install','--no-index','--only-binary=:all:','--find-links',str(wheelhouse),'--require-hashes','-r',str(lock)],check=True,cwd=d,timeout=120)
            subprocess.run([str(py),'-m','pip','check'],check=True,cwd=d,timeout=30)
            extra_check='''import importlib.metadata as m
from pip._vendor.packaging.requirements import Requirement
for extra in ('api','dev','rl','monitor','browser'):
    for raw in m.requires('agentforge-local') or []:
        req=Requirement(raw)
        if req.marker and not req.marker.evaluate({'extra':extra}):continue
        assert req.specifier.contains(m.version(req.name),prereleases=True),raw
import fastapi,uvicorn,gymnasium,pytest,httpx,psutil,playwright'''
            subprocess.run([str(py),'-I','-c',extra_check],check=True,cwd=d,timeout=30)
        env=dict(os.environ);env.pop('PYTHONPATH',None)
        code='''import json, pathlib, agentforge
from agentforge.tasks import registry
from agentforge.engine import run_episode
p=pathlib.Path(agentforge.__file__).parent
assert len(registry())==15
assert (p/'dashboard.html').is_file() and (p/'rl_reference.json').is_file()
r=run_episode('configuration-drift-recovery','oracle',17,'native','smoke-runs')
assert r['strict_success'] is True and r['status']=='COMPLETED',r
print(json.dumps({'version':agentforge.__version__,'task_count':len(registry()),'installed_from':str(p),'episode':r}))'''
        r=subprocess.run([str(py),'-I','-c',code],cwd=d,env=env,text=True,capture_output=True,timeout=60)
        (out/'smoke.log').write_text(r.stdout+r.stderr)
        if r.returncode:raise RuntimeError('installed-wheel smoke failed; see smoke.log')
        (out/'summary.json').write_text(json.dumps({'passed':True,'wheel':wheel.name,'bytes':wheel.stat().st_size,'result':json.loads(r.stdout),'full_optional_dependencies':bool(lock),'dependency_lock_sha256':hashlib.sha256(lock.read_bytes()).hexdigest() if lock else None},indent=2))
    print('Clean native wheel smoke passed')
if __name__=='__main__':main()
