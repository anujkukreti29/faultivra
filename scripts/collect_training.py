"""Generate a reviewed multi-seed native corpus and keep real trajectory evidence."""
import argparse, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agentforge.engine import Store, run_episode
from agentforge.demonstrations import TRAINING_REPAIRS
from agentforge.training_data import export_training


def collect(root, seeds=(17,42,79)):
    root=Path(root); root.mkdir(parents=True, exist_ok=False)
    rows=[]
    for task in sorted(TRAINING_REPAIRS):
        for seed in seeds:
            for agent, expected in [('scripted-recovery',True),('scripted',False)]:
                r=run_episode(task,agent,seed,'native',root/'runs')
                rows.append(r)
                (root/'episodes.json').write_text(json.dumps(rows,indent=2))
                if r['status']!='COMPLETED' or r['strict_success'] is not expected:
                    raise RuntimeError(f'{task}/{seed}/{agent}: unexpected recovery outcome')
    store=Store(root/'runs'); manifests={}
    for kind, multiplier in [('offline-rl',3),('sft',2),('preference',1),('failure-analysis',1)]:
        m=export_training(store,root/(kind+'.jsonl'),kind)
        if m['records']!=len(TRAINING_REPAIRS)*len(seeds)*multiplier:
            raise RuntimeError(f'{kind}: unexpected export count {m["records"]}')
        manifests[kind]=m
    result={'passed':True,'families':sorted(TRAINING_REPAIRS),'seeds':list(seeds),'episodes':len(rows),'manifests':manifests}
    (root/'summary.json').write_text(json.dumps(result,indent=2));return result

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);a=p.parse_args();print(json.dumps(collect(a.output),indent=2))
