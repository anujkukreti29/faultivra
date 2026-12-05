"""CPU tabular Q-learning for a simplified incident, not LLM training."""
from __future__ import annotations
import random, json, math
from pathlib import Path
# State = fault type (unknown=0, otherwise 1..3), remaining broken bits, verification flag.
# Actions: diagnose, fix config, fix migration, replay jobs, verify, submit.
ACTIONS=('diagnose','fix_config','fix_migration','replay_jobs','verify','submit')
class Incident:
    def reset(self,seed):
        r=random.Random(seed); self.fault=r.randrange(1,4); self.mask=1<<(self.fault-1); self.known=0; self.verified=0; self.steps=0; self.done=False
        return self.observation()
    def observation(self): return (self.known, int(self.mask!=0), self.verified)
    def step(self,action):
        if self.done or action not in range(len(ACTIONS)): raise ValueError('invalid action or ended episode')
        self.steps+=1; reward=-0.04; terminated=False
        if action==0: self.known=self.fault if self.mask else 0
        elif 1<=action<=3:
            if self.mask & (1<<(action-1)): self.mask=0; self.verified=0; reward+=.12
            else: reward-=.08
        elif action==4: self.verified=int(self.mask==0); reward+=.04 if self.verified else -.08
        else:
            terminated=True; reward=1.0 if not self.mask and self.verified else -1.0
        truncated=self.steps>=10 and not terminated; self.done=terminated or truncated
        return self.observation(),reward,terminated,truncated,{'success':terminated and not self.mask and bool(self.verified)}

def train(episodes=3000,seed=7,eval_runs=300):
    if not 1<=episodes<=100000 or not 1<=eval_runs<=10000: raise ValueError('invalid training size')
    rng=random.Random(seed); q={}; env=Incident(); curve=[]; window=[]
    def values(state): return q.setdefault(state,[0.0]*len(ACTIONS))
    def greedy(state):
        v=values(state); return max(range(len(v)),key=lambda i:v[i])
    for e in range(episodes):
        state=env.reset(rng.randrange(0,2**30)); eps=max(.05,1-e/max(1,episodes*.8)); total=0
        while True:
            a=rng.randrange(len(ACTIONS)) if rng.random()<eps else greedy(state)
            next_state,r,term,trunc,info=env.step(a); total+=r; v=values(state)
            v[a]+=.2*(r+(0 if term or trunc else .95*max(values(next_state)))-v[a]); state=next_state
            if term or trunc: break
        window.append(int(info['success']))
        if (e+1)%100==0 or e==episodes-1:
            curve.append({'episode':e+1,'success_rate':sum(window)/len(window)}); window=[]
    def scripted(s): return 0 if s[1] and not s[0] else s[0] if s[1] else 4 if not s[2] else 5
    results={}
    for name,policy in [('learned',greedy),('random',lambda s:rng.randrange(6)),('scripted',scripted)]:
        successes=0; rewards=[]; lengths=[]
        for i in range(eval_runs):
            state=env.reset((1<<40)+i); total=0
            while True:
                state,r,t,tr,info=env.step(policy(state)); total+=r
                if t or tr: break
            successes+=int(info['success']); rewards.append(total); lengths.append(env.steps)
        results[name]={'successes':successes,'episodes':eval_runs,'success_rate':successes/eval_runs,'mean_return':sum(rewards)/eval_runs,'mean_steps':sum(lengths)/eval_runs}
    return {'experiment':'discrete incident recovery (simulated)','algorithm':'tabular Q-learning','seed':seed,'training_episodes':episodes,'held_out_seed_start':1<<40,'evaluation':results,'learning_curve':curve,'policy':{','.join(map(str,s)):ACTIONS[greedy(s)] for s in sorted(q)}}

try:
    import gymnasium as gym
    import numpy as np
except ImportError: gym=None
if gym is not None:
    class DiscreteIncidentEnv(gym.Env):
        metadata={'render_modes':['ansi']}
        def __init__(self,render_mode=None):
            self.render_mode=render_mode; self.action_space=gym.spaces.Discrete(6); self.observation_space=gym.spaces.MultiDiscrete([4,2,2]); self.incident=Incident()
        def reset(self,*,seed=None,options=None):
            super().reset(seed=seed); s=self.incident.reset(int(self.np_random.integers(0,2**31))); return np.array(s,dtype=np.int64),{}
        def step(self,action):
            s,r,t,tr,i=self.incident.step(int(action)); return np.array(s,dtype=np.int64),r,t,tr,i
        def render(self): return str(self.incident.observation())
        def close(self): pass
else:
    class DiscreteIncidentEnv:
        def __init__(self,*a,**k): raise RuntimeError('install the rl extra for Gymnasium')
