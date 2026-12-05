"""Canonical structured-action Docker environment. Arbitrary actions never run natively."""
from __future__ import annotations
import json,tempfile,uuid,string,time
from pathlib import Path
from .tasks import registry,prepare
from .runtime import DockerRuntime
from .local_agent import tool_argv
from .engine import Store,Recorder
from .docker_verify import verify_docker
from .reward import Check,evaluate
try:import gymnasium as gym
except ImportError:gym=None

class CanonicalSession:
    def __init__(self,task_id,root,steps=25):
        if not 1<=steps<=60:raise ValueError('invalid step budget')
        self.task=registry()[task_id];self.store=Store(root);self.limit=steps;self.rt=None;self.temp=None;self.admission=None;self.done=True
    def reset(self,seed):
        self.close()
        from .capabilities import require_autonomous,require_image
        require_autonomous()
        from .admission import Admission
        self.admission=Admission(self.store.root,backend="docker",agent="external");self.admission.__enter__()
        self.seed=seed;self.id=uuid.uuid4().hex;self.store.start(self.id,self.task.id,'external',seed);self.rec=Recorder(self.store,self.id)
        self.start=time.monotonic();self.done=False;self.n=0
        try:
            self.temp=tempfile.TemporaryDirectory(prefix='af-gym-');w=Path(self.temp.name)/'work';self.expected=prepare(self.task,seed,w)
            self.rt=DockerRuntime(w,self.id);self.rt.__enter__();require_image(self.rt.digest)
            self.store.status(self.id,'RUNNING');self.rec.event('started',task=self.task.id,backend='docker');self.obs=self.task.instruction;return self.obs
        except BaseException:
            self.close();raise
    def step(self,action):
        if self.done:raise RuntimeError('reset required')
        self.n+=1;submitted=False
        try:
            call=json.loads(action);argv=tool_argv(call)
            if argv is None:submitted=True
            else:
                r=self.rt.command(argv,timeout=20);self.obs=json.dumps({'exit_code':r.code,'output':r.output[:2000]});self.rec.event('action',argv=argv,output=r.output[:2000],exit_code=r.code,duration=r.duration)
        except (ValueError,TypeError,KeyError):self.obs='Invalid structured action';self.rec.event('invalid_tool')
        except Exception:
            self.close();raise
        truncated=self.n>=self.limit and not submitted
        if submitted or truncated:
            try:
                self.store.status(self.id,'VERIFYING');self.rec.event('submitted');self.rt.freeze();r=verify_docker(self.task,self.rt,self.expected,self.seed)
                r.update(evaluate([Check(**c) for c in r['checks']],efficiency=min(1.,self.task.efficiency_budget_sec/max(time.monotonic()-self.start,1e-9)),weights=self.task.reward_weights))
                self.rec.event('verified',strict_success=r['strict_success'],reward=r['reward']);self.obs='Episode submitted' if submitted else 'Step budget exhausted'
                self._finalize('COMPLETED',r);return self.obs,r['reward'],submitted,truncated,{'strict_success':r['strict_success']}
            except BaseException:self.close();raise
        return self.obs,0.,False,False,{}
    def _finalize(self,status,extra):
        self.done=True
        try:
            result={'id':self.id,'task':self.task.id,'task_version':self.task.version,'task_digest':self.task.digest,'agent':'external','seed':self.seed,'backend':'docker','status':status,'duration_sec':time.monotonic()-self.start,'strict_success':None,'reward':None,**extra}
            try:result['trajectory_sha256']=self.rec.finish()
            except Exception as e:result.update(status='INFRASTRUCTURE_ERROR',error=str(e),strict_success=None,reward=None)
            self.store.status(self.id,result['status'],result)
        finally:self._cleanup()
    def _cleanup(self):
        if self.rt is not None:self.rt.__exit__();self.rt=None
        if self.temp is not None:self.temp.cleanup();self.temp=None
        if self.admission is not None:self.admission.__exit__();self.admission=None
    def close(self):
        if not self.done:
            self.rec.event('cancelled');self._finalize('CANCELLED',{})
        else:self._cleanup()

if gym is not None:
    class CanonicalIncidentEnv(gym.Env):
        metadata={'render_modes':['ansi']}
        def __init__(self,task_id='configuration-drift-recovery',root='.agentforge',steps=25,render_mode=None):
            self.session=CanonicalSession(task_id,root,steps);self.render_mode=render_mode
            alphabet=string.ascii_letters+string.digits+string.punctuation+' \n\t'
            self.action_space=gym.spaces.Text(max_length=4096,min_length=1,charset=alphabet)
            self.observation_space=gym.spaces.Text(max_length=4096,min_length=1,charset=alphabet)
        def clean(self,s):
            return ''.join(c if c in self.observation_space.character_set else '?' for c in str(s))[:4096] or ' '
        def reset(self,*,seed=None,options=None):
            super().reset(seed=seed);s=int(self.np_random.integers(0,2**31));return self.clean(self.session.reset(s)),{}
        def step(self,action):
            obs,r,t,tr,info=self.session.step(action);return self.clean(obs),float(r),t,tr,info
        def render(self):return self.clean(getattr(self.session,'obs','Not started'))
        def close(self):self.session.close()
else:
    class CanonicalIncidentEnv:
        def __init__(self,*a,**k):raise RuntimeError('install the rl extra for Gymnasium')
