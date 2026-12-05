"""Re-execute trusted baseline episodes; compare outcome, checks and action exit codes."""
from .engine import Store,run_episode
from .tasks import registry

def execute_replay(store,episode_id):
    old=store.get(episode_id)
    if not old or old['status']!='COMPLETED':raise ValueError('completed episode required')
    if old['agent'] not in ('oracle','noop','scripted'):raise ValueError('only trusted baselines support execution replay')
    task=registry().get(old['task'])
    if task is None or old.get('task_digest')!=task.digest:raise ValueError('task version/fingerprint differs; use observation replay instead')
    new=run_episode(old['task'],old['agent'],old['seed'],old['backend'],store.root,old.get('model'),old.get('step_budget',25))
    differences={}
    for k in ('status','strict_success','image_digest','checks'):
        if old.get(k)!=new.get(k):differences[k]={'original':old.get(k),'replay':new.get(k)}
    def actions(id):return [(e.get('argv'),e.get('exit_code')) for e in store.events(id) if e['kind']=='action']
    if actions(episode_id)!=actions(new['id']):differences['actions']={'original':actions(episode_id),'replay':actions(new['id'])}
    return {'original':episode_id,'replay':new['id'],'equivalent_observed_outcome':not differences,'differences':differences,'note':'Timing and diagnostic efficiency can vary; this is outcome replay, not bit-for-bit determinism.'}
