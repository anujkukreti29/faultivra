"""Explicitly designated synthetic training task: actual diagnostic and recovery commands.
No oracle source is read or reconstructed from withheld trajectory records.
"""
import json
TRAINING_TASK='cache-consistency-recovery'
DIAGNOSTIC=['python','-c','from pathlib import Path; print(Path("app.py").read_text())']
REPAIR=['python','-c', '''from pathlib import Path
p=Path('app.py'); lines=p.read_text().splitlines(); out=[]; count=0
for line in lines:
    out.append(line)
    if 'UPDATE accounts SET balance=' in line:
        out.append(' '*(len(line)-len(line.lstrip()))+'cache.pop(key, None)'); count+=1
assert count==1
p.write_text('\\n'.join(out)+'\\n')''']

# Only these public synthetic tasks are approved for demonstrations.
TRAINING_REPAIRS={TRAINING_TASK:REPAIR,
 'memory-leak-recovery':['python','-c',"from pathlib import Path\np=Path('app.py'); s=p.read_text(); target='retained.append(bytearray(b\"x\" * 262144))'; assert s.count(target)==1; p.write_text(s.replace(target,'retained.clear()'))"],
 'deployment-rollback-recovery':['python','-c',"from pathlib import Path\np=Path('app.py'); lines=p.read_text().splitlines(); matches=[i for i,x in enumerate(lines) if x.startswith('RELEASE = ')]; assert len(matches)==1; lines[matches[0]]=\"RELEASE = 'stable'\"; p.write_text('\\n'.join(lines)+'\\n')"]}

def recover_cache(action,record,instruction,task_id=TRAINING_TASK):
    obs=instruction
    for argv in (DIAGNOSTIC,TRAINING_REPAIRS[task_id]):
        result=action(argv)
        next_obs={'output':result.output,'exit_code':result.code}
        record('transition',observation=obs,action={'tool':'execute_command','argv':argv},next_observation=next_obs)
        if result.code:raise RuntimeError('scripted recovery command failed')
        obs=next_obs
