from __future__ import annotations
import hashlib, io, os, re, shutil, subprocess, sys, tarfile, tempfile, time, signal, threading
from pathlib import Path
from dataclasses import dataclass

LABEL='org.agentforge.managed=true'
BASE=os.environ.get('AGENTFORGE_BASE_IMAGE','python:3.12-slim')
MAX_ARTIFACT=8*1024*1024
WORKSPACE_BYTES=16*1024*1024
VOLUME_OPTIONS="size=16m,uid=10001,gid=10001,mode=0700,nosuid,nodev,noexec"
DOCKERFILE='''FROM {base}
RUN groupadd -g 10001 agent && useradd -m -u 10001 -g 10001 agent && mkdir /work && chown agent:agent /work
WORKDIR /work
USER 10001:10001
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
CMD ["sleep", "infinity"]
'''
@dataclass
class Result:
    code: int
    output: str
    duration: float
    raw: bytes=b''
    truncated: bool=False

class EpisodeCancelled(RuntimeError): pass

def run_process(args, *, cwd=None, timeout=30, input_bytes=None, limit=16000, hard_limit=False, cancel=None):
    """Drain pipes continuously; retain at most limit bytes; kill process group on timeout.
    No unbounded temporary output files. POSIX is the supported sandbox host.
    """
    if timeout<=0 or not 1<=limit<=32*1024*1024: raise ValueError('invalid process budget')
    start=time.monotonic(); buf=bytearray(); overflow=threading.Event()
    p=subprocess.Popen(args,cwd=cwd,stdin=subprocess.PIPE if input_bytes is not None else subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,start_new_session=os.name=='posix')
    def kill():
        try:
            if os.name=='posix': os.killpg(p.pid,signal.SIGKILL)
            else: p.kill()
        except ProcessLookupError: pass
    def reader():
        try:
            while chunk:=p.stdout.read1(65536):
                remaining=limit-len(buf)
                if len(chunk)>remaining: overflow.set()
                buf.extend(chunk[:remaining])
                if hard_limit and overflow.is_set(): kill(); break
        except (ValueError,OSError): pass
    def writer():
        try:
            p.stdin.write(input_bytes); p.stdin.close()
        except (BrokenPipeError,ValueError,OSError): pass
    t=threading.Thread(target=reader,daemon=True); t.start()
    if input_bytes is not None: threading.Thread(target=writer,daemon=True).start()
    try:
        deadline=start+timeout
        while True:
            if cancel is not None and cancel():
                kill(); p.wait(timeout=5); raise EpisodeCancelled('episode cancelled')
            remaining=deadline-time.monotonic()
            if remaining<=0:
                kill(); p.wait(timeout=5); code=124; break
            try:
                code=p.wait(timeout=min(.1,remaining) if cancel is not None else remaining);break
            except subprocess.TimeoutExpired:continue
    finally:
        # Kill lingering children holding the pipe, even after parent exits.
        if os.name=='posix': kill()
        t.join(2)
        if not t.is_alive(): p.stdout.close()
    raw=bytes(buf); truncated=overflow.is_set()
    if hard_limit and truncated: code=125
    return Result(code,raw.decode('utf-8','replace')+ ('\n[output truncated]' if truncated else ''),time.monotonic()-start,raw,truncated)

def docker_available():
    return bool(shutil.which('docker')) and run_process(['docker','info','--format','{{.ServerVersion}}'],timeout=5).code==0

def read_submission(raw, allowed):
    """Strict flat-file tar contract. Never extract an archive to the host."""
    if len(raw)>MAX_ARTIFACT+1024*1024: raise ValueError('archive too large')
    result={}; total=0
    with tarfile.open(fileobj=io.BytesIO(raw),mode='r:') as t:
        for m in t:
            name=m.name.removeprefix('./')
            if m.isdir() and name in ('','.','work'): continue
            if name.startswith('work/'): name=name[5:]
            if name not in allowed or name in result or not m.isreg() or m.size>MAX_ARTIFACT: raise ValueError('unexpected or unsafe submission member: '+name)
            total+=m.size
            if total>MAX_ARTIFACT: raise ValueError('submission too large')
            f=t.extractfile(m)
            if f is None: raise ValueError('missing artifact')
            result[name]=f.read(m.size+1)
            if len(result[name])!=m.size: raise ValueError('truncated artifact')
    if set(result)!=set(allowed): raise ValueError('missing required artifacts')
    return result

class NativeRuntime:
    """Trusted built-in baseline only. Not a sandbox."""
    name='native-trusted'
    def __init__(self, workspace): self.workspace=workspace; self.cancel=None; self.digest='native-python-'+sys.version.split()[0]
    def __enter__(self): return self
    def __exit__(self,*_): pass
    def command(self, argv, timeout=20):
        argv=[sys.executable if a=='python' and i==0 else a for i,a in enumerate(argv)]
        return run_process(argv,cwd=self.workspace,timeout=timeout,cancel=self.cancel)
    def freeze(self): pass
    def snapshot(self, name, target):
        p=self.workspace/name
        if p.is_symlink() or not p.is_file() or p.stat().st_size>MAX_ARTIFACT: raise ValueError('invalid artifact')
        if name=='data.db' and any((self.workspace/(name+s)).exists() for s in ('-wal','-shm','-journal')): raise ValueError('uncheckpointed database')
        shutil.copyfile(p,target)

class DockerRuntime:
    """Experimental trusted-baseline runtime. Autonomous execution remains gated."""
    name='docker'
    def __init__(self, workspace, episode_id):
        if not re.fullmatch('[0-9a-f]{32}',episode_id): raise ValueError('invalid episode ID')
        self.workspace=workspace; self.id=episode_id; self.container='af-'+episode_id; self.verifier=self.container+'-verify'; self.active=self.container
        self.cancel=None; self.digest=None; self.frozen=False; self.submission={}; self.allowed={p.name for p in workspace.iterdir() if p.is_file()}; self.owned={}; self.volumes={}; self.holders={}
    def _docker(self,*args,timeout=30,input_bytes=None,limit=16000,hard_limit=False):
        r=run_process(['docker',*args],timeout=timeout,input_bytes=input_bytes,limit=limit,hard_limit=hard_limit)
        if r.code: raise RuntimeError(f'docker {args[0]} failed: {r.output[:2000]}')
        return r
    def _owned(self,name):
        r=run_process(['docker','inspect','--type','container','--format','{{index .Config.Labels "org.agentforge.episode"}}|{{index .Config.Labels "org.agentforge.managed"}}|{{.Id}}',name],timeout=5)
        return r.code==0 and r.output.strip()==f'{self.id}|true|{self.owned.get(name)}'
    def _remove(self,name):
        if self._owned(name): run_process(['docker','rm','-f',self.owned[name]],timeout=15)
        if name in self.holders:
            holder=self.holders[name]
            if self._owned(holder):run_process(['docker','rm','-f',self.owned[holder]],timeout=15)
            self._remove_volume(name+'-work')
    def _inspect(self,name):
        import json
        return json.loads(self._docker('inspect','--type','container',self.owned[name],limit=65536,hard_limit=True).output)[0]
    def _launch(self,name,image,volume,network,readonly_mount=False):
        mount=f'type=volume,src={volume},dst=/work,volume-nocopy'+(',readonly' if readonly_mount else '')
        r=self._docker('run','-d','--name',name,'--label',LABEL,'--label','org.agentforge.episode='+self.id,'--network',network,'--memory','512m','--memory-swap','512m','--cpus','1.5','--pids-limit','64','--cap-drop','ALL','--security-opt','no-new-privileges','--user','10001:10001','--read-only','--mount',mount,'--tmpfs','/tmp:rw,nosuid,nodev,noexec,size=32m','--shm-size','16m','--log-driver','none','--entrypoint','sleep',image,'infinity')
        self.owned[name]=r.output.strip()
        info=self._inspect(name); h=info['HostConfig']; mounts=info['Mounts']
        if not (info['Image']==image and h['ReadonlyRootfs'] and h['Memory']==512*1024**2 and h['MemorySwap']==h['Memory'] and h['NanoCpus']==1500000000 and h['PidsLimit']==64 and not h['Privileged'] and h['NetworkMode']==network and 'ALL' in h['CapDrop'] and any(x.startswith('no-new-privileges') for x in h['SecurityOpt']) and info['Config']['User']=='10001:10001' and len(mounts)==1 and mounts[0].get('Name')==volume and mounts[0]['Destination']=='/work' and mounts[0]['RW']==(not readonly_mount)):
            raise RuntimeError('effective Docker security settings mismatch')
        probe=self._docker('exec',self.owned[name],'python','-I','-B','-c',"import os; s=os.statvfs('/work'); print(s.f_blocks*s.f_frsize)")
        if not 0<int(probe.output.strip())<=WORKSPACE_BYTES:raise RuntimeError('workspace storage quota not enforced')
    def _start(self,name,image,readonly=False,network="none"):
        # A trusted read-only holder keeps the daemon-managed tmpfs volume mounted
        # after candidate exit. The stopped candidate cannot race final collection.
        volume=name+'-work'; holder=name+'-hold'
        self._docker('volume','create','--driver','local','--label',LABEL,'--label','org.agentforge.episode='+self.id,'--opt','type=tmpfs','--opt','device=tmpfs','--opt','o='+VOLUME_OPTIONS,volume)
        self.volumes[volume]=True
        import json
        v=json.loads(self._docker('volume','inspect',volume,limit=65536).output)[0]
        if v.get('Driver')!='local' or v.get('Options',{}).get('type')!='tmpfs' or v.get('Labels',{}).get('org.agentforge.episode')!=self.id:raise RuntimeError('unsupported volume isolation')
        self._launch(holder,image,volume,'none',True); self.holders[name]=holder
        self._launch(name,image,volume,network,False)
    def _remove_volume(self,volume):
        r=run_process(['docker','volume','inspect','--format','{{index .Labels "org.agentforge.episode"}}|{{index .Labels "org.agentforge.managed"}}',volume],timeout=5)
        if r.code==0 and r.output.strip()==self.id+'|true':run_process(['docker','volume','rm',volume],timeout=10)
    def _copy_in(self,name,files):
        data=io.BytesIO()
        with tarfile.open(fileobj=data,mode='w') as t:
            for filename,content in files.items():
                info=tarfile.TarInfo(filename); info.size=len(content); info.mode=0o600; t.addfile(info,io.BytesIO(content))
        self._docker('exec','-i',name,'tar','-xf','-','-C','/work',input_bytes=data.getvalue())
    def __enter__(self):
        if not docker_available(): raise RuntimeError('Docker daemon unavailable; native is trusted-only')
        try:
            # Resolve base to a local immutable ID, never build against a mutable tag.
            r=run_process(['docker','image','inspect','--format','{{.Id}}',BASE],timeout=10)
            if r.code: raise RuntimeError('Base image missing: explicitly pull '+BASE+' before running')
            base_id=r.output.strip()
            if not re.fullmatch('sha256:[0-9a-f]{64}',base_id): raise RuntimeError('invalid base image identity')
            # Dockerfile FROM uses the local image digest via a deterministic local tag.
            pinned='agentforge-source:'+base_id[7:]
            self._docker('tag',base_id,pinned)
            dockerfile=DOCKERFILE.format(base=pinned)
            base='agentforge-base:'+hashlib.sha256(dockerfile.encode()).hexdigest()[:24]
            check=run_process(['docker','image','inspect','--format','{{.Id}}',base],timeout=10)
            if check.code:
                with tempfile.TemporaryDirectory() as d:
                    Path(d,'Dockerfile').write_text(dockerfile)
                    self._docker('build','--pull=false','--network','none','--label',LABEL,'-t',base,d,timeout=600)
            self.digest=self._docker('image','inspect','--format','{{.Id}}',base).output.strip()
            self._start(self.container,self.digest)
            self._copy_in(self.container,{p.name:p.read_bytes() for p in self.workspace.iterdir() if p.name in self.allowed})
            return self
        except BaseException:
            self.__exit__(); raise
    def command(self,argv,timeout=20):
        if not self._owned(self.active): raise RuntimeError('container ownership mismatch')
        try:r=run_process(['docker','exec','-w','/work',self.owned[self.active],*argv],timeout=timeout,cancel=self.cancel)
        except EpisodeCancelled:
            self._remove(self.active);raise
        if r.code==124:
            self._remove(self.active)
            raise RuntimeError('Docker command timed out; entire container terminated')
        return r
    def collect(self,name,allowed):
        if not self._owned(name): raise RuntimeError('container ownership mismatch')
        self._docker('stop','-t','1',self.owned[name])
        holder=self.holders[name]
        if not self._owned(holder):raise RuntimeError('snapshot holder ownership mismatch')
        raw=self._docker('exec',self.owned[holder],'tar','-cf','-','-C','/work','.',timeout=15,limit=MAX_ARTIFACT+1024*1024,hard_limit=True).raw
        return read_submission(raw,allowed)
    def freeze(self):
        if not self._owned(self.container): raise RuntimeError('container ownership mismatch')
        self.submission=self.collect(self.container,self.allowed)
        self.frozen=True
    def snapshot(self,name,target):
        if not self.frozen or name not in self.submission: raise ValueError('invalid artifact')
        target.write_bytes(self.submission[name])
    def __exit__(self,*_):
        for name in reversed(list(self.owned)): self._remove(name)
        for volume in reversed(list(self.volumes)): self._remove_volume(volume)

def cleanup_episode(episode_id,confirm=False):
    """Preview/remove only matching managed container IDs. Images are intentionally retained."""
    if not re.fullmatch('[0-9a-f]{32}',episode_id):raise ValueError('invalid episode ID')
    if not docker_available():raise RuntimeError('Docker daemon unavailable')
    r=run_process(['docker','ps','-a','--no-trunc','--filter','label='+LABEL,'--filter','label=org.agentforge.episode='+episode_id,'--format','{{.ID}}'],timeout=10)
    if r.code:raise RuntimeError('Docker listing failed')
    ids=[x for x in r.output.splitlines() if re.fullmatch('[a-f0-9]{64}',x)];removed=[]
    if confirm:
        for id in ids:
            check=run_process(['docker','inspect','--type','container','--format','{{index .Config.Labels "org.agentforge.episode"}}|{{index .Config.Labels "org.agentforge.managed"}}|{{.Id}}',id],timeout=5)
            if check.code==0 and check.output.strip()==f'{episode_id}|true|{id}' and run_process(['docker','rm','-f',id],timeout=15).code==0:removed.append(id)
    v=run_process(['docker','volume','ls','--filter','label='+LABEL,'--filter','label=org.agentforge.episode='+episode_id,'--format','{{.Name}}'],timeout=10)
    if v.code:raise RuntimeError('Docker volume listing failed')
    volumes=[x for x in v.output.splitlines() if x.startswith('af-'+episode_id) and re.fullmatch('[a-z0-9-]+',x)];removed_volumes=[]
    if confirm:
        for name in volumes:
            check=run_process(['docker','volume','inspect','--format','{{index .Labels "org.agentforge.episode"}}|{{index .Labels "org.agentforge.managed"}}',name],timeout=5)
            if check.code==0 and check.output.strip()==episode_id+'|true' and run_process(['docker','volume','rm',name],timeout=10).code==0:removed_volumes.append(name)
    return {'episode':episode_id,'matching_containers':ids,'removed':removed,'matching_volumes':volumes,'removed_volumes':removed_volumes,'preview':not confirm}
