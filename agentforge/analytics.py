"""Empirical aggregates. Oracle/no-op are excluded from difficulty calibration."""
import math,statistics

def wilson(k,n):
    if not n:return None
    z=1.95996398454; p=k/n; denominator=1+z*z/n; center=(p+z*z/(2*n))/denominator; half=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/denominator
    return [max(0.,center-half),min(1.,center+half)]

def summarize(store,group='agent'):
    if group not in ('agent','task','model'): raise ValueError('invalid group')
    groups={}; errors=0
    for row in store.iter_rows():
        r=row['result']
        if not r or r['status']!='COMPLETED':errors+=1;continue
        key=r.get(group) or 'unspecified'; g=groups.setdefault(key,[]); g.append(r)
    output=[]
    for key,rows in sorted(groups.items()):
        n=len(rows); k=sum(r['strict_success'] for r in rows); rewards=[r['reward'] for r in rows]
        output.append({group:key,'n':n,'success_rate':k/n,'confidence_interval_95':wilson(k,n),'mean_reward':statistics.mean(rewards),'median_reward':statistics.median(rewards),'mean_duration_sec':statistics.mean(r['duration_sec'] for r in rows),'successes':k})
    return {'groups':output,'excluded_noncompleted':errors}

def calibration(store,min_samples=20):
    from .tasks import registry
    # Only genuinely tested model runs qualify, grouped by exact model/agent configuration.
    data={}
    for row in store.iter_rows():
        r=row['result']
        if not r or r['status']!='COMPLETED' or r['agent'] not in ('local','adaptive','external') or not r.get('model'):continue
        key=(r['task'],r['task_version'],r.get('task_digest'),r['agent'],r['model'],r.get('step_budget'),r.get('provider'),r.get('profile')); data.setdefault(key,[]).append(r)
    out=[]
    for id,t in registry().items():
        groups=[]
        for key,rows in data.items():
            if key[:3]!=(id,t.version,t.digest):continue
            n=len(rows); k=sum(r['strict_success'] for r in rows); p=k/n; interval=wilson(k,n)
            # Don't give a definitive label when CI spans thresholds or repeated runs reuse too few seeds.
            def label(v):return 'easy' if v>=.8 else 'medium' if v>=.5 else 'hard' if v>=.2 else 'expert'
            unique_seeds=len({r['seed'] for r in rows}); valid=n>=min_samples and unique_seeds>=min_samples and label(interval[0])==label(interval[1])
            groups.append({'agent':key[3],'model':key[4],'step_budget':key[5],'provider':key[6],'profile':key[7],'n':n,'unique_seeds':unique_seeds,'success_rate':p,'confidence_interval_95':interval,'difficulty':label(p) if valid else 'uncalibrated'})
        out.append({'task':id,'version':t.version,'difficulty':'uncalibrated' if not groups else 'configuration-dependent','reference_groups':groups})
    return out
