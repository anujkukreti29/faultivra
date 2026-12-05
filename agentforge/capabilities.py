"""Live, process-local acceptance gate. No environment variable or saved boolean enables it.
The Docker daemon/host operator is trusted; Docker is not a hostile-code VM.
"""
from __future__ import annotations
import hashlib,json,tempfile,uuid,threading
from contextlib import nullcontext
from pathlib import Path
from .runtime import docker_available,run_process,DockerRuntime,BASE,WORKSPACE_BYTES

_lock=threading.Lock()
_accepted=None
_accepted_image=None

def fingerprint():
    if not docker_available():raise ValueError('Autonomous execution disabled: Docker daemon unavailable')
    h=hashlib.sha256()
    source=Path(__file__).parent
    for p in sorted([*source.glob('*.py'),*source.glob('task_assets/*/*')]):
        if p.is_file():h.update(str(p.relative_to(source)).encode()+p.read_bytes())
    for cmd in (['docker','info','--format','{{json .}}'],['docker','image','inspect','--format','{{.Id}}',BASE],['docker','context','show']):
        r=run_process(cmd,timeout=15,limit=131072,hard_limit=True)
        if r.code:raise ValueError('Autonomous execution disabled: Docker fingerprint unavailable')
        if cmd[1]=='info':
            d=json.loads(r.output); fields=('ID','Name','ServerVersion','Driver','OperatingSystem','OSType','Architecture','SecurityOptions','CgroupDriver','CgroupVersion','DockerRootDir')
            h.update(json.dumps({k:d.get(k) for k in fields},sort_keys=True).encode())
        else:h.update(r.output.strip().encode())
    return h.hexdigest()

def isolation_probe():
    """Actual daemon tests: root read-only, bounded writable mount, no external network,
    candidate termination before trusted snapshot, and no host/verifier mounts."""
    with tempfile.TemporaryDirectory() as d:
        w=Path(d);(w/'sample').write_text('initial')
        with DockerRuntime(w,uuid.uuid4().hex) as rt:
            cmd="""import os,socket,pathlib,errno
assert os.getuid()==10001
assert not pathlib.Path('/var/run/docker.sock').exists()
assert not pathlib.Path('/tests').exists()
assert open('/proc/self/status').read().split('NoNewPrivs:')[1].split()[0]=='1'
assert int(open('/proc/self/status').read().split('CapEff:')[1].split()[0],16)==0
try:
 open('/root-probe','w'); raise AssertionError('root writable')
except OSError: pass
assert set(os.listdir('/sys/class/net'))=={'lo'}
try:
 with open('/work/quota','wb') as f:
  for i in range(20): f.write(b'x'*1048576); f.flush()
 raise AssertionError('workspace unbounded')
except OSError as e: assert e.errno==errno.ENOSPC
finally: pathlib.Path('/work/quota').unlink(missing_ok=True)
pathlib.Path('/work/sample').write_text('final')
"""
            r=rt.command(['python','-I','-B','-c',cmd]);
            if r.code:raise RuntimeError('isolation probe failed: '+r.output)
            rt.freeze()
            if rt.submission!={'sample':b'final'}:raise RuntimeError('snapshot lifecycle failed')
            if rt._inspect(rt.container)['State']['Running']:raise RuntimeError('candidate not stopped')
        # Check that owned resources really were removed, not merely requested.
        for name in rt.owned:
            if rt._owned(name):raise RuntimeError('container cleanup failed')
        for volume in rt.volumes:
            if run_process(['docker','volume','inspect',volume],timeout=5).code==0:raise RuntimeError('volume cleanup failed')
    return rt.digest

def require_autonomous(cancel=None, *, evidence_dir=None):
    """Run baseline and mutation acceptance once per immutable environment fingerprint.
    A changed daemon/base/source forces fresh evidence; no file is trusted as authority."""
    global _accepted,_accepted_image
    with _lock:
        fp=fingerprint()
        if _accepted==fp:return fp
        try:
            image=isolation_probe()
            from .engine import run_episode
            from .tasks import registry,prepare
            from .docker_verify import verify_docker
            if evidence_dir is not None:
                evidence_dir=Path(evidence_dir).resolve(); evidence_dir.mkdir(parents=True,exist_ok=False)
            with (nullcontext(evidence_dir) if evidence_dir is not None else tempfile.TemporaryDirectory()) as d:
                root=Path(d)
                for task in registry().values():
                    if cancel and cancel():
                        from .runtime import EpisodeCancelled
                        raise EpisodeCancelled('acceptance cancelled')
                    for agent,expected in [('oracle',True),('noop',False)]:
                        r=run_episode(task.id,agent,42,'docker',root/'runs',cancel=cancel)
                        if r.get('status')!='COMPLETED' or r.get('strict_success') is not expected:raise RuntimeError(f'{task.id}/{agent}: baseline acceptance failed')
                # Deliberately corrupted candidate and forged reward must not be accepted.
                task=registry()['authorization-regression'];w=root/'mutation';expected=prepare(task,73,w,healthy=True)
                (w/'app.py').write_text('print("[]")\n')
                with DockerRuntime(w,uuid.uuid4().hex) as rt:
                    rt.freeze();r=verify_docker(task,rt,expected,73)
                    if r.get('strict_success') is not False:raise RuntimeError('mutation accepted')
                w=root/'fake';prepare(task,74,w)
                with DockerRuntime(w,uuid.uuid4().hex) as rt:
                    if rt.command(['sh','-c','printf 1 > reward.txt']).code:raise RuntimeError('mutation setup failed')
                    try:rt.freeze()
                    except ValueError:pass
                    else:raise RuntimeError('forged artifact accepted')
            if fingerprint()!=fp:raise RuntimeError('environment changed during acceptance')
        except Exception as e:
            from .runtime import EpisodeCancelled
            if isinstance(e,EpisodeCancelled):raise
            raise ValueError('Autonomous execution disabled: '+str(e)) from e
        if evidence_dir is not None:
            (evidence_dir/"acceptance.json").write_text(json.dumps({"fingerprint":fp,"image_digest":image,"baseline_seed":42,"baseline_pairs":len(registry()),"isolation_probe":"pass","mutation_checks":"pass","authorization":"process-local only"},indent=2))
        _accepted=fp;_accepted_image=image;return fp

def status():
    try:fp=fingerprint()
    except Exception as e:return {'enabled':False,'reason':str(e)}
    return {'enabled':_accepted==fp,'reason':'live acceptance passed' if _accepted==fp else 'live acceptance required in this process','fingerprint':fp}


def require_image(digest):
    if _accepted_image is None or digest!=_accepted_image:raise RuntimeError("runtime image differs from live acceptance evidence")
