"""One trusted process for Docker security, multi-seed baselines, Gym and real model attempts.
Evidence on disk is diagnostic, never an authorization token.
"""
import argparse,json,shutil,subprocess,sys,threading,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from agentforge.capabilities import require_autonomous
from agentforge.engine import run_episode
from agentforge.tasks import registry


def coordinate(root,provider=None,model=None,measure_host=False,browser=False):
    root=Path(root);root.mkdir(parents=True,exist_ok=False)
    checks={}
    def record(name,status,**details):
        checks[name]={'status':status,**details}
        p=root/'summary.json';tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(checks,indent=2));tmp.replace(p)
        print(f'{name}: {status}',flush=True)
    try:
        fp=require_autonomous(evidence_dir=root/'security')
        record('docker-security','pass',fingerprint=fp)
    except Exception as e:
        record('docker-security','blocked',reason=str(e))
        for name in ('docker-baselines','canonical-gym','autonomous-recovery','target-performance') + (('autonomous-browser',) if browser else ()):
            record(name,'blocked',reason='required live security acceptance unavailable')
        return checks
    rows=[]
    try:
        # The gate already ran seed 42. Only execute the additional seed here.
        for task in registry():
            for agent,expected in [('oracle',True),('noop',False)]:
                r=run_episode(task,agent,17,'docker',root/'additional-baselines');rows.append(r)
                (root/'additional-baselines.json').write_text(json.dumps(rows,indent=2))
                if r['status']!='COMPLETED' or r['strict_success'] is not expected:
                    raise RuntimeError(f'{task}/{agent}: unexpected result')
        record('docker-baselines','pass',seeds=[42,17],pairs=2*len(registry()))
    except Exception as e:record('docker-baselines','fail',reason=str(e))
    try:
        from gymnasium.utils.env_checker import check_env
        from agentforge.canonical_gym import CanonicalIncidentEnv
        env=CanonicalIncidentEnv(root=root/'gym-runs',steps=4)
        try:
            check_env(env,skip_render_check=True)
            obs,_=env.reset(seed=42);assert env.observation_space.contains(obs)
            obs,reward,terminated,truncated,info=env.step('{"tool":"submit_solution"}')
            assert terminated and not truncated and env.observation_space.contains(obs)
            record('canonical-gym','pass',reward=reward,info=info)
        finally:env.close()
    except ImportError as e:record('canonical-gym','blocked',reason=str(e))
    except Exception as e:record('canonical-gym','fail',reason=str(e))
    if not provider or not model:
        record('autonomous-recovery','blocked',reason='explicit installed provider and model required')
        record('target-performance','blocked',reason='no model workload')
        if browser:record('autonomous-browser','blocked',reason='no installed model specified')
        return checks
    samples=[];errors=[];stop=threading.Event();sampler=None
    def sample():
        while not stop.is_set():
            try:
                out=subprocess.check_output(['powershell.exe','-NoProfile','-NonInteractive','-Command','$o=Get-CimInstance Win32_OperatingSystem; [int64](($o.TotalVisibleMemorySize-$o.FreePhysicalMemory)*1024)'],timeout=10,text=True)
                samples.append({'time':time.time(),'used_bytes':int(out.strip())})
            except Exception as e:errors.append(str(e));break
            stop.wait(1)
    if measure_host and shutil.which('powershell.exe'):
        sampler=threading.Thread(target=sample,daemon=True);sampler.start()
    attempts=[]
    try:
        for task in ('configuration-drift-recovery','api-contract-recovery','cache-consistency-recovery'):
            try:r=run_episode(task,'local',42,'docker',root/'autonomous-runs',model,steps=40,provider=provider,profile='balanced')
            except Exception as e:r={'task':task,'status':'BLOCKED','error':str(e),'strict_success':None}
            attempts.append(r);(root/'autonomous.json').write_text(json.dumps(attempts,indent=2))
    finally:
        stop.set()
        if sampler:sampler.join(12)
    complete=len(attempts)==3 and all(r.get('status')=='COMPLETED' for r in attempts)
    successes=sum(r.get('strict_success') is True for r in attempts)
    record('autonomous-recovery','pass' if complete and successes else 'fail',attempts=len(attempts),successes=successes)
    peak=max((s['used_bytes'] for s in samples),default=None)
    (root/'host-memory.json').write_text(json.dumps({'samples':samples,'errors':errors,'peak_bytes':peak},indent=2))
    if not sampler:record('target-performance','blocked',reason='Windows host sampler unavailable or not requested')
    else:record('target-performance','pass' if complete and len(samples)>=2 and not errors and peak<14*1024**3 else 'fail',peak_bytes=peak,samples=len(samples),sampling_errors=errors)
    if browser:
        try:
            from browser_smoke import run_browser
            evidence=run_browser(root/'autonomous-browser.json',provider,model)
            record('autonomous-browser',evidence['status'],report='autonomous-browser.json',checks=evidence['checks'],error=evidence.get('error'))
        except Exception as e:record('autonomous-browser','fail',reason=str(e))
    return checks

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);p.add_argument('--provider',choices=['ollama','llama.cpp']);p.add_argument('--model');p.add_argument('--measure-host',action='store_true');p.add_argument('--browser',action='store_true');a=p.parse_args()
    if bool(a.provider)!=bool(a.model):p.error('provider/model must be supplied together')
    r=coordinate(a.output,a.provider,a.model,a.measure_host,a.browser)
    raise SystemExit(0 if all(x['status']=='pass' for k,x in r.items() if k!='target-performance' or a.measure_host) else 1)
