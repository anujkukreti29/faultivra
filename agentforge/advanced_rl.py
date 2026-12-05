"""Multi-fault partially observable CPU Q-learning experiment. No LLM training."""
import random,time,statistics,math,hashlib,json
ACTIONS=('probe_config','probe_migration','probe_queue','repair_config','repair_migration','repair_queue','verify','submit')
class MultiFault:
    def reset(self,seed,mask):
        self.rng=random.Random(seed);self.mask=mask;self.known=[-1]*3;self.verified=0;self.steps=0;self.done=False;return self.obs()
    def obs(self):return (*self.known,self.verified,min(3,(14-self.steps)//4))
    def step(self,a):
        if self.done or a not in range(8):raise ValueError('invalid action')
        self.steps+=1;reward=-.035;term=False
        if a<3:
            actual=int(bool(self.mask&(1<<a)));self.known[a]=actual if self.rng.random()>.10 else 1-actual
        elif a<6:
            bit=a-3;flag=1<<bit;reward-=.02*(bit+1);self.verified=0
            if self.mask&((1<<bit)-1):reward-=.15;self.known[bit]=-1 # dependency prevents repair
            elif self.mask&flag:self.mask^=flag;self.known[bit]=0;reward+=.14
            else:reward-=.08;self.known[bit]=0
        elif a==6:
            self.verified=int(self.mask==0)
            if self.verified:self.known=[0,0,0];reward+=.04
            else:reward-=.09;self.known=[-1 if self.mask&(1<<i) else 0 for i in range(3)]
        else:term=True;reward=1. if self.mask==0 and self.verified else -1.
        trunc=self.steps>=14 and not term;self.done=term or trunc
        return self.obs(),reward,term,trunc,{'success':term and self.mask==0 and bool(self.verified)}

def train(episodes=12000,seed=7,eval_runs=300):
    if not 1<=episodes<=100000 or not 1<=eval_runs<=10000:raise ValueError('invalid training size')
    start=time.monotonic();rng=random.Random(seed);q={};env=MultiFault();curve=[];batch=[]
    def greedy(s):return max(range(8),key=lambda a:q.get(s,(0.,)*8)[a])
    for i in range(episodes):
        s=env.reset(rng.randrange(2**31),rng.randrange(1,7));eps=max(.08,.9*(1-i/episodes));success=False
        while True:
            a=rng.randrange(8) if rng.random()<eps else greedy(s);ns,r,t,tr,info=env.step(a);v=q.setdefault(s,[0.]*8);v[a]+=.18*(r+(0 if t or tr else .96*max(q.get(ns,(0.,)*8)))-v[a]);s=ns
            if t or tr:success=info['success'];break
        batch.append(int(success))
        if (i+1)%500==0 or i==episodes-1:curve.append({'episode':i+1,'success_rate':sum(batch)/len(batch)});batch=[]
    duration=time.monotonic()-start;before=len(q)
    def scripted(s):
        if s[3]:return 7
        for i,x in enumerate(s[:3]):
            if x!=0:return i+3
        return 6
    results={}
    for name,policy in [('learned',greedy),('scripted',scripted),('random',lambda s:rng.randrange(8))]:
        groups={}
        for split in ('seen-combinations','unseen-triple-fault'):
            successes=0;returns=[];lengths=[]
            for i in range(eval_runs):
                e=MultiFault();s=e.reset((1<<40)+i,1+i%6 if split=='seen-combinations' else 7);total=0
                while True:
                    s,r,t,tr,info=e.step(policy(s));total+=r
                    if t or tr:break
                successes+=int(info['success']);returns.append(total);lengths.append(e.steps)
            groups[split]={'successes':successes,'episodes':eval_runs,'success_rate':successes/eval_runs,'mean_return':statistics.mean(returns),'mean_steps':statistics.mean(lengths)}
        results[name]=groups
    assert len(q)==before
    return {'experiment':'multi-fault partial observation simulator','training_seed':seed,'training_episodes':episodes,'training_seconds':duration,'heldout_scenarios_per_split':eval_runs,'evaluation_seed_start':1<<40,'train_masks':[1,2,3,4,5,6],'unseen_mask':7,'policy_states':len(q),'evaluation':results,'learning_curve':curve,'policy_frozen_during_evaluation':True,'policy':{'schema':'agentforge-q-policy-v1','actions':list(ACTIONS),'q_values':[{'state':list(k),'values':v} for k,v in sorted(q.items())]}}


def evaluate_saved(policy,eval_runs=300,seed_start=1<<41):
    if policy.get('schema')!='agentforge-q-policy-v1' or policy.get('actions')!=list(ACTIONS) or not 1<=eval_runs<=10000:raise ValueError('invalid policy schema or evaluation size')
    rows=policy.get('q_values');q={}
    if not isinstance(rows,list) or not 1<=len(rows)<=432:raise ValueError('invalid Q table size')
    for row in rows:
        state=tuple(row['state']);values=tuple(row['values'])
        if len(state)!=5 or any(type(x)!=int or x not in (-1,0,1) for x in state[:3]) or state[3] not in (0,1) or state[4] not in (-1,0,1,2,3) or len(values)!=8 or not all(type(v) in (int,float) and math.isfinite(v) for v in values) or state in q:raise ValueError('invalid Q table row')
        q[state]=values
    def greedy(s):return max(range(8),key=lambda a:q.get(s,(0.,)*8)[a])
    results={}
    for name in ('seen-combinations','unseen-triple-fault'):
        wins=0;returns=[];steps=[]
        for i in range(eval_runs):
            env=MultiFault();s=env.reset(seed_start+i,1+i%6 if name=='seen-combinations' else 7);total=0.
            while True:
                s,r,t,tr,info=env.step(greedy(s));total+=r
                if t or tr:break
            wins+=int(info['success']);returns.append(total);steps.append(env.steps)
        results[name]={'successes':wins,'episodes':eval_runs,'success_rate':wins/eval_runs,'mean_return':statistics.mean(returns),'mean_steps':statistics.mean(steps)}
    return {'policy_sha256':hashlib.sha256(json.dumps(policy,sort_keys=True).encode()).hexdigest(),'evaluation_seed_start':seed_start,'evaluation':results}
