#!/usr/bin/env python3
"""Local validation with explicit native/integration/release modes. No downloads."""
import argparse, hashlib, importlib.util, json, os, platform, re, shutil, sys, tempfile, time
from contextlib import nullcontext
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from agentforge.runtime import docker_available,BASE,run_process
from agentforge.harbor_adapter import DB_TASKS,export_task
from agentforge.tasks import registry
from agentforge.local_agent import HTTPProvider
from agentforge.scheduler import resources


def required_release_checks():
    """A missing or accidentally optional mandatory check cannot unlock release."""
    return {'doctor','native-regression','base-image','Gymnasium checker','Browser end-to-end',
            'Harbor version','provider smoke','coordinated-process','docker-security',
            'docker-baselines','canonical-gym','autonomous-recovery','target-performance',
            'autonomous-browser','training-positive-data','advanced-rl','full-incident-library',
            'multi-seed-training-corpus','installed-wheel-smoke','clean-full-install',
            *(f'RL training seed {seed}' for seed in (7,23,91)),
            *(f'Harbor {task} {agent}' for task in DB_TASKS for agent in ('oracle','nop'))}


def missing_release_checks(checks):
    return sorted(required_release_checks() - {x.get('name') for x in checks if x.get('required',True)})


def verdict(checks,mode):
    required=[x for x in checks if x.get('required',True)]
    if not required or not all(x.get('status')=='pass' for x in required):return False
    if mode=='release':
        names=[x.get('name') for x in checks]
        if len(set(names))!=len(names) or missing_release_checks(checks):return False
    return True

def main(argv=None):
    p=argparse.ArgumentParser();p.add_argument('--mode',choices=['native','integration','release'],default=None);p.add_argument('--docker',action='store_true');p.add_argument('--harbor',action='store_true');p.add_argument('--provider',choices=['ollama','llama.cpp']);p.add_argument('--model');p.add_argument('--output',default='local-validation.json');p.add_argument('--evidence-dir',help='New or existing parent directory; every validation uses a fresh child session');p.add_argument('--wheelhouse',help='Offline target-platform dependency wheels');p.add_argument('--dependency-lock',help='Hash-pinned target-platform dependency lock');a=p.parse_args(argv)
    if bool(a.provider)!=bool(a.model):p.error('--provider and --model must be supplied together')
    if bool(a.wheelhouse)!=bool(a.dependency_lock):p.error('--wheelhouse and --dependency-lock must be supplied together')
    mode=a.mode or ('integration' if a.docker or a.harbor or a.provider else 'native');integration=mode!='native';release=mode=='release'
    parent=Path(a.evidence_dir or (str(Path(a.output).with_suffix(''))+'-evidence')).resolve();parent.mkdir(parents=True,exist_ok=True)
    session=Path(tempfile.mkdtemp(prefix='session-',dir=parent));output=Path(a.output).resolve();output.parent.mkdir(parents=True,exist_ok=True)
    report={'schema':'agentforge-validation-v6','evidence_dir':str(session),'mode_passed':False,'release_ready':False,'mode':mode,'environment':{'python':sys.version,'platform':platform.platform(),'wsl':'microsoft' in platform.release().lower(),'base_image':BASE,'docker_binary':shutil.which('docker'),'harbor_binary':shutil.which('harbor'),'resources':resources(ROOT),'task_digests':{t.id:t.digest for t in registry().values()}},'checks':[]}
    def checkpoint():
        for dest in (session/'report.json',output):
            tmp=dest.with_name(dest.name+'.tmp');tmp.write_text(json.dumps(report,indent=2));tmp.replace(dest)
    checkpoint()
    def record(name,status,required=True,**data):
        report['checks'].append({'name':name,'status':status,'required':required,**data});checkpoint();print(name+': '+status,flush=True)
    def check(name,cmd,timeout=600,expect=0,required=True,inspect=None):
        start=time.monotonic()
        try:
            r=run_process(cmd,cwd=ROOT,timeout=timeout,limit=2*1024*1024,hard_limit=True)
            ok=r.code==expect and not r.truncated
            if ok and inspect:ok=bool(inspect(r.output))
            record(name,'pass' if ok else 'fail',required,command=cmd,exit_code=r.code,duration_sec=round(time.monotonic()-start,3),log=r.output);return ok
        except Exception as e:record(name,'fail',required,command=cmd,reason=f'{type(e).__name__}: {e}');return False
    def blocked(name,reason,required=True):record(name,'blocked',required,reason=reason)
    os.environ['PYTEST_DISABLE_PLUGIN_AUTOLOAD']='1';py=sys.executable
    # Keep all evidence even after a failed or interrupted run. No persisted report authorizes execution.
    with nullcontext(session) as tmp:
        tmp=Path(tmp);base=[py,'-m','agentforge','--root',str(tmp/'runs')]
        check('doctor',base+['doctor'],30)
        # Native validation excludes explicitly optional Docker and Gymnasium tests; unexpected skips fail.
        check('native-regression',[py,'-m','pytest','-q','-k','not test_docker_baseline_pair and not test_gym_contract and not test_canonical_gym_real and not test_docker_security_real'],1200,inspect=lambda s:bool(re.search(r'\d+ passed',s)) and not re.search(r'\d+ skipped',s))
        for seed in (7,23,91):
            out=tmp/f'rl-{seed}.json'
            check(f'RL training seed {seed}',base+['train-rl','--seed',str(seed),'--output',str(out)],60,inspect=lambda _:json.loads(out.read_text())['evaluation']['learned']['success_rate']>=.8)
        if integration or a.docker:
            if docker_available():check('base-image',['docker','image','inspect',BASE],30)
            else:blocked('base-image','Docker daemon unavailable')
        else:blocked('base-image','not required in native mode',False)
        if integration:
            if importlib.util.find_spec('gymnasium'):check('Gymnasium checker',[py,'-m','pytest','-q','-k','test_gym_contract'],60,inspect=lambda s:bool(re.search(r'\d+ passed',s)) and not re.search(r'\d+ skipped',s))
            else:blocked('Gymnasium checker','install .[rl]')
            if not importlib.util.find_spec('playwright'):blocked('Browser end-to-end','install .[browser] and Chromium')
            else:check('Browser end-to-end',[py,'scripts/browser_smoke.py','--output',str(tmp/'browser.json')],120)
        if integration or a.harbor:
            if not docker_available() or not shutil.which('harbor'):blocked('Harbor execution','Docker daemon or Harbor executable unavailable')
            else:
                check('Harbor version',['harbor','--version'],20)
                for task in sorted(DB_TASKS):
                    dest=tmp/'harbor'/task
                    try:export_task(task,dest,42,BASE)
                    except Exception as e:blocked('Harbor export '+task,str(e));continue
                    for agent,expected in [('oracle',1),('nop',0)]:
                        jobs=tmp/'jobs'/task/agent;jobs.mkdir(parents=True)
                        def parity(_):
                            from agentforge.harbor_adapter import parse_trial,import_trial
                            try:
                                parsed=parse_trial(jobs)
                                if parsed['reward']!=expected:return False
                                from agentforge.engine import Store,run_episode
                                native=run_episode(task,'oracle' if agent=='oracle' else 'noop',42,'native',tmp/'parity')
                                if native['status']!='COMPLETED' or int(native['strict_success'])!=expected:return False
                                version=run_process(['harbor','--version'],timeout=10).output.strip()
                                imported=import_trial(Store(tmp/'parity'),jobs,dest,agent,version)
                                return not imported['duplicate']
                            except (ValueError,RuntimeError,OSError):return False
                        check(f'Harbor {task} {agent}',['harbor','run','-p',str(dest),'-a',agent,'--jobs-dir',str(jobs)],600,inspect=parity)
        else:blocked('Harbor execution','not required in native mode',False)
        if a.provider:
            try:
                reply=HTTPProvider(a.provider).complete([{'role':'user','content':'Return only a JSON object with key tool and value submit_solution.'}],a.model,4096,128,120)
                ok=json.loads(reply.content).get('tool')=='submit_solution';record('provider smoke','pass' if ok else 'fail',provider=a.provider,model=a.model,prompt_tokens=reply.prompt_tokens,generated_tokens=reply.generated_tokens,duration_sec=reply.seconds)
            except Exception as e:blocked('provider smoke',f'{type(e).__name__}: {e}')
        elif integration:blocked('provider smoke','specify --provider and --model for an already installed local model')
        else:blocked('provider smoke','not required in native mode',False)
        if integration:
            names=('docker-security','docker-baselines','canonical-gym','autonomous-recovery','target-performance') + (('autonomous-browser',) if release else ())
            if docker_available():
                dest=tmp/'coordinated';cmd=[py,'scripts/coordinated_acceptance.py','--output',str(dest)]
                if a.provider:cmd+=['--provider',a.provider,'--model',a.model]
                if release:cmd+=['--measure-host','--browser']
                # A failed required subcheck is not disguised as a successful subprocess.
                try:
                    r=run_process(cmd,cwd=ROOT,timeout=7200,limit=2*1024*1024,hard_limit=True)
                    (tmp/'coordinated.log').write_text(r.output)
                    results=json.loads((dest/'summary.json').read_text()) if (dest/'summary.json').exists() else {}
                    expected_ok=all(results.get(n,{}).get('status')=='pass' for n in names if n!='target-performance' or release)
                    if r.truncated or r.code not in (0,1) or (r.code==0)!=expected_ok:
                        record('coordinated-process','fail',command=cmd,exit_code=r.code,reason='incomplete or inconsistent worker result')
                    else:record('coordinated-process','pass',command=cmd,exit_code=r.code)
                    for n in names:
                        item=results.get(n,{'status':'blocked','reason':'worker did not produce evidence'})
                        record(n,item['status'],n!='target-performance' or release,**{k:v for k,v in item.items() if k!='status'})
                except (OSError,ValueError,RuntimeError) as e:
                    for n in names:blocked(n,str(e),n!='target-performance' or release)
            else:
                for n in names:blocked(n,'Docker daemon unavailable',n!='target-performance' or release)
        else:
            for name in ('docker-security','docker-baselines','canonical-gym','autonomous-recovery','target-performance'):blocked(name,'not required in native mode',False)
        # Executable positive/negative training-data acceptance, never just a hardcoded status.
        check('training-positive-data',[py,'-m','pytest','-q','-k','test_positive_training_workflow'],120,inspect=lambda s:bool(re.search(r'\d+ passed',s)) and not re.search(r'\d+ skipped',s))
        check('advanced-rl',base+['train-rl','--advanced','--episodes','12000','--output',str(tmp/'advanced.json')],60,inspect=lambda _:json.loads((tmp/'advanced.json').read_text())['evaluation']['learned']['unseen-triple-fault']['success_rate']>json.loads((tmp/'advanced.json').read_text())['evaluation']['random']['unseen-triple-fault']['success_rate'])
        n=len(registry());record('full-incident-library','pass' if n>=15 else 'fail',release,registered=n,required_count=15)
        if release:
            check('multi-seed-training-corpus',[py,'scripts/collect_training.py','--output',str(tmp/'training-corpus')],600)
            check('installed-wheel-smoke',[py,'scripts/wheel_smoke.py','--output',str(tmp/'wheel')],180)
            if a.wheelhouse and a.dependency_lock:
                check('clean-full-install',[py,'scripts/wheel_smoke.py','--output',str(tmp/'full-wheel'),'--wheelhouse',str(Path(a.wheelhouse).resolve()),'--dependency-lock',str(Path(a.dependency_lock).resolve())],300)
            else:blocked('clean-full-install','provide an offline target-platform wheelhouse and hash-pinned dependency lock; the core-only wheel smoke is not full installation evidence')
    if release:report['missing_required_checks']=missing_release_checks(report['checks'])
    report['mode_passed']=verdict(report['checks'],mode);report['release_ready']=release and report['mode_passed']
    checkpoint();print('Saved:',a.output,'mode_passed:',report['mode_passed'],'release_ready:',report['release_ready'])
    return 0 if report['mode_passed'] else 1
if __name__=='__main__':raise SystemExit(main())
