"""Real local recovery acceptance; successful provider ping is not a recovery."""
import argparse,json,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from agentforge.engine import run_episode

def main():
    p=argparse.ArgumentParser();p.add_argument('--provider',choices=['ollama','llama.cpp'],required=True);p.add_argument('--model',required=True);p.add_argument('--output',required=True);a=p.parse_args()
    rows=[]
    with tempfile.TemporaryDirectory() as d:
        for task in ('configuration-drift-recovery','api-contract-recovery','cache-consistency-recovery'):
            try:rows.append(run_episode(task,'local',42,'docker',d,a.model,steps=40,provider=a.provider,profile='balanced'))
            except Exception as e:rows.append({'task':task,'status':'BLOCKED','error':str(e),'strict_success':None})
    passed=len(rows)==3 and all(r.get('status')=='COMPLETED' for r in rows) and any(r.get('strict_success') is True for r in rows)
    Path(a.output).write_text(json.dumps({'passed':passed,'attempts':rows,'criterion':'all 3 real attempts complete, at least 1 strict recovery'},indent=2));print(json.dumps({'passed':passed,'attempts':len(rows),'successes':sum(r.get('strict_success') is True for r in rows)}));return 0 if passed else 1
if __name__=='__main__':raise SystemExit(main())
