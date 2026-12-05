import argparse,json,shutil,sys,platform
from pathlib import Path
from .tasks import registry
from .engine import run_episode,validate_task,Store
from .runtime import docker_available

def main(argv=None):
    p=argparse.ArgumentParser(prog='agentforge');p.add_argument('--root',default='.agentforge');sub=p.add_subparsers(dest='cmd',required=True)
    sub.add_parser('doctor');sub.add_parser('security-check');tasks=sub.add_parser('tasks');ts=tasks.add_subparsers(dest='operation',required=True);ts.add_parser('list');val=ts.add_parser('validate');val.add_argument('task',choices=registry());val.add_argument('--backend',choices=['docker','native'],default='docker');val.add_argument('--seed',type=int,default=42)
    run=sub.add_parser('run');run.add_argument('task',choices=registry());run.add_argument('--agent',choices=['oracle','noop','scripted','scripted-recovery','local'],default='oracle');run.add_argument('--backend',choices=['docker','native'],default='docker');run.add_argument('--seed',type=int,default=42);run.add_argument('--model');run.add_argument('--provider',choices=['ollama','llama.cpp'],default='ollama');run.add_argument('--profile',choices=['eco','balanced','advanced'],default='eco');run.add_argument('--steps',type=int,default=25)
    bench=sub.add_parser('benchmark');bench.add_argument('--backend',choices=['docker','native'],default='docker');bench.add_argument('--runs',type=int,default=3);bench.add_argument('--agent',choices=['oracle','noop','scripted'],default='oracle')
    replay=sub.add_parser('replay');replay.add_argument('id');replay.add_argument('--execute',action='store_true');cleanup=sub.add_parser('cleanup');cleanup.add_argument('--episode',required=True);cleanup.add_argument('--confirm',action='store_true');sub.add_parser('history');exp=sub.add_parser('export');exp.add_argument('kind',choices=['dataset','harbor']);exp.add_argument('--output',required=True);exp.add_argument('--format',choices=['evaluation','offline-rl','sft','preference','failure-analysis'],default='evaluation');exp.add_argument('--task',choices=registry());exp.add_argument('--seed',type=int,default=42);exp.add_argument('--base',default='python:3.12-slim')
    serve=sub.add_parser('serve');serve.add_argument('--port',type=int,default=8000)
    rl=sub.add_parser('train-rl');rl.add_argument('--episodes',type=int,default=3000);rl.add_argument('--seed',type=int,default=7);rl.add_argument('--eval-runs',type=int,default=300);rl.add_argument('--output');rl.add_argument('--advanced',action='store_true')
    ev=sub.add_parser('evaluate-policy');ev.add_argument('path');ev.add_argument('--eval-runs',type=int,default=300);ev.add_argument('--seed-start',type=int,default=1<<41);sub.add_parser('calibrate');sub.add_parser('resources');an=sub.add_parser('analytics');an.add_argument('--group',choices=['agent','task','model'],default='agent')
    queue=sub.add_parser('queue');q=queue.add_subparsers(dest='operation',required=True);q.add_parser('list');q.add_parser('work');rec=q.add_parser('recover');rec.add_argument('--confirm-no-worker',action='store_true');can=q.add_parser('cancel');can.add_argument('id');en=q.add_parser('add');en.add_argument('task',choices=registry());en.add_argument('--agent',choices=['oracle','noop','scripted','scripted-recovery','local'],default='oracle');en.add_argument('--backend',choices=['native','docker'],default='native');en.add_argument('--seed',type=int,default=42);en.add_argument('--runs',type=int,default=1);en.add_argument('--priority',type=int,default=0);en.add_argument('--model');en.add_argument('--provider',choices=['ollama','llama.cpp'],default='ollama');en.add_argument('--profile',choices=['eco','balanced','advanced'],default='eco')
    a=p.parse_args(argv);rc=0
    try:
        if a.cmd=='doctor':
            import importlib.util
            from .scheduler import resources
            Path(a.root).mkdir(parents=True,exist_ok=True)
            out={'python':sys.version.split()[0],'platform':platform.platform(),'wsl': 'microsoft' in platform.release().lower(),'docker':docker_available(),'harbor':shutil.which('harbor'),'gymnasium':bool(importlib.util.find_spec('gymnasium')),'ollama':shutil.which('ollama'),'llama_server':shutil.which('llama-server'),'node':shutil.which('node'),'resources':resources(a.root),'native_is_sandbox':False,'autonomous_enabled':False}
            from .capabilities import status
            out['autonomous_capability']=status();out['autonomous_enabled']=out['autonomous_capability']['enabled']
        elif a.cmd=='security-check':
            from .capabilities import require_autonomous
            out={'fingerprint':require_autonomous(),'status':'passed','scope':'current process only'}
        elif a.cmd=='tasks':
            if a.operation=='list':out=[{'id':t.id,'version':t.version,'category':t.category,'instruction':t.instruction,'difficulty':'uncalibrated'} for t in registry().values()]
            else:out=validate_task(a.task,a.seed,a.backend,a.root);rc=0 if out['valid'] else 1
        elif a.cmd=='run':out=run_episode(a.task,a.agent,a.seed,a.backend,a.root,a.model,a.steps,provider=a.provider,profile=a.profile);rc=2 if out['status']!='COMPLETED' else 0 if out['strict_success'] else 1
        elif a.cmd=='benchmark':
            if not 1<=a.runs<=100:p.error('--runs must be 1..100')
            rows=[run_episode(t,a.agent,s,a.backend,a.root) for t in registry() for s in range(a.runs)];valid=[r for r in rows if r['status']=='COMPLETED'];out={'episodes':len(rows),'completed':len(valid),'infra_errors':len(rows)-len(valid),'success_rate':sum(r['strict_success'] for r in valid)/len(valid) if valid else None,'mean_reward':sum(r['reward'] for r in valid)/len(valid) if valid else None,'results':rows};rc=2 if len(rows)!=len(valid) else 0
        elif a.cmd=='replay':
            if a.execute:
                from .replay import execute_replay
                out=execute_replay(Store(a.root),a.id)
            else:out=Store(a.root).events(a.id)
        elif a.cmd=='cleanup':
            from .runtime import cleanup_episode
            out=cleanup_episode(a.episode,a.confirm)
        elif a.cmd=='history':out=Store(a.root).list()
        elif a.cmd=='export':
            if a.kind=='dataset':
                from .datasets import export_dataset
                if a.format=='evaluation':out=export_dataset(Store(a.root),Path(a.output))
                else:
                    from .training_data import export_training
                    out=export_training(Store(a.root),Path(a.output),a.format)
            else:
                from .harbor_adapter import export_task
                if not a.task:p.error('--task required for Harbor export')
                out=export_task(a.task,a.output,a.seed,a.base)
        elif a.cmd=='train-rl':
            if a.advanced:from .advanced_rl import train
            else:from .rl import train
            out=train(a.episodes,a.seed,a.eval_runs)
            if a.output:Path(a.output).write_text(json.dumps(out,indent=2))
        elif a.cmd=='evaluate-policy':
            from .advanced_rl import evaluate_saved
            doc=json.loads(Path(a.path).read_text());out=evaluate_saved(doc.get('policy',doc),a.eval_runs,a.seed_start)
        elif a.cmd in ('analytics','calibrate'):
            from .analytics import summarize,calibration
            out=summarize(Store(a.root),a.group) if a.cmd=='analytics' else calibration(Store(a.root))
        elif a.cmd=='resources':
            from .scheduler import resources
            Path(a.root).mkdir(parents=True,exist_ok=True);out=resources(a.root)
        elif a.cmd=='queue':
            from .scheduler import Scheduler
            sched=Scheduler(a.root)
            if a.operation=='add':out=sched.enqueue(a.task,a.agent,a.backend,a.seed,a.runs,a.priority,model=a.model,provider=a.provider,profile=a.profile)
            elif a.operation=='list':out=sched.list()
            elif a.operation=='work':out=sched.run_once()
            elif a.operation=='cancel':out=sched.cancel(a.id)
            else:
                if not a.confirm_no_worker:p.error('confirm no active worker before recovery')
                out={'interrupted':sched.recover_interrupted()}
        elif a.cmd=='serve':
            import uvicorn
            from .api import create_app
            uvicorn.run(create_app(a.root),host='127.0.0.1',port=a.port);return 0
    except (ValueError,RuntimeError,OSError) as e:
        print(json.dumps({'error':str(e)}),file=sys.stderr);return 2
    print(json.dumps(out,indent=2));return rc
