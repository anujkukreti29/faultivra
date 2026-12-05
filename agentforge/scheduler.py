"""Persistent sequential local experiment queue; no external broker."""
from __future__ import annotations
import json, shutil, time, uuid, threading, os, stat
from contextlib import contextmanager
from pathlib import Path
from .engine import Store,run_episode
from .tasks import registry

TERMINAL={'COMPLETED','CANCELLED','INFRASTRUCTURE_ERROR','INTERRUPTED'}
def resources(root):
    d=shutil.disk_usage(root); out={'disk_free_bytes':d.free,'disk_total_bytes':d.total,'cpu_count':os.cpu_count(),'available_ram_bytes':None,'total_ram_bytes':None,'cpu_percent':None}
    try:
        import psutil
        m=psutil.virtual_memory(); out.update(available_ram_bytes=m.available,total_ram_bytes=m.total,cpu_percent=psutil.cpu_percent())
    except ImportError: pass
    from .admission import available_memory
    out['effective_available_ram_bytes']=available_memory()
    return out

class Scheduler:
    def __init__(self,root='.agentforge',min_ram=512*1024**2,min_disk=512*1024**2):
        self.store=Store(root); self.min_ram=min_ram; self.min_disk=min_disk; self.stop_event=threading.Event()
        with self.store.connect() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS experiments(id TEXT PRIMARY KEY,payload TEXT NOT NULL,status TEXT NOT NULL,priority INTEGER NOT NULL,created REAL NOT NULL,updated REAL NOT NULL,cancel_requested INTEGER NOT NULL DEFAULT 0,episode_id TEXT,result TEXT,error TEXT)''')
            db.execute('CREATE INDEX IF NOT EXISTS experiments_queue ON experiments(status,priority DESC,created)')
    def _decode(self,row):
        if row is None:return None
        id,payload,status,priority,created,updated,cancel,episode,result,error=row
        return {'id':id,'config':json.loads(payload),'status':status,'priority':priority,'created':created,'updated':updated,'cancel_requested':bool(cancel),'episode_id':episode,'result':json.loads(result) if result else None,'error':error}
    def get(self,id):
        with self.store.connect() as db: return self._decode(db.execute('SELECT * FROM experiments WHERE id=?',(id,)).fetchone())
    def list(self,limit=50,offset=0):
        with self.store.connect() as db: return [self._decode(r) for r in db.execute('SELECT * FROM experiments ORDER BY created DESC,id DESC LIMIT ? OFFSET ?',(max(1,min(limit,100)),max(0,offset)))]
    def enqueue(self,task,agent='oracle',backend='native',seed=42,runs=1,priority=0,model=None,provider='ollama',profile='eco'):
        if task not in registry() or agent not in ('oracle','noop','scripted','scripted-recovery','local') or backend not in ('native','docker'): raise ValueError('invalid task/agent/backend; autonomous agents are gated')
        if agent in ('local',) and (backend!='docker' or not model):raise ValueError('autonomous agents require Docker and an installed model')
        from .demonstrations import TRAINING_REPAIRS
        if agent=='scripted-recovery' and task not in TRAINING_REPAIRS:raise ValueError('scripted recovery is restricted to designated synthetic training tasks')
        if provider not in ('ollama','llama.cpp') or profile not in ('eco','balanced','advanced') or (model is not None and (not isinstance(model,str) or len(model)>200)):raise ValueError('invalid model/provider/profile')
        if type(seed)!=int or not -(2**63)<=seed<2**63-runs or not 1<=runs<=20 or not -10<=priority<=10: raise ValueError('invalid experiment budget')
        config={'task':task,'agent':agent,'backend':backend,'seed':seed,'runs':runs,'model':model,'provider':provider,'profile':profile}; id=uuid.uuid4().hex; now=time.time()
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute("SELECT COUNT(*) FROM experiments WHERE status IN ('QUEUED','RUNNING')").fetchone()[0]>=100: raise ValueError('queue full')
            db.execute('INSERT INTO experiments(id,payload,status,priority,created,updated) VALUES(?,?,?,?,?,?)',(id,json.dumps(config),'QUEUED',priority,now,now))
        return self.get(id)
    def cancel(self,id):
        with self.store.connect() as db:
            db.execute("UPDATE experiments SET cancel_requested=1,status=CASE WHEN status='QUEUED' THEN 'CANCELLED' ELSE status END,updated=? WHERE id=? AND status IN ('QUEUED','RUNNING')",(time.time(),id))
        return self.get(id)
    @contextmanager
    def _worker_lock(self):
        """Process-owned lock, held across claim, execution and finalization.

        Never unlink the lock: another process could already hold the same inode.
        The kernel releases it after process death, unlike a persisted RUNNING flag.
        """
        import fcntl
        path=self.store.root/'scheduler.lock'
        fd=os.open(path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
        try:
            info=os.fstat(fd)
            if info.st_uid!=os.getuid() or not stat.S_ISREG(info.st_mode) or info.st_mode&0o077:
                raise RuntimeError('unsafe scheduler worker lock')
            try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                yield False
                return
            yield True
        finally:os.close(fd)

    def _recover_interrupted(self):
        """Caller holds the worker lock; never recover a live worker's job."""
        with self.store.connect() as db:
            rows=db.execute("SELECT id,payload,episode_id,result FROM experiments WHERE status='RUNNING'").fetchall()
        for id,payload,episode_id,result in rows:
            config=json.loads(payload)
            results=json.loads(result) if result else []
            reason='previous scheduler worker exited before finalization'
            # Ownership-checked Docker cleanup is scoped to this abandoned episode.
            # A completed episode may still have left resources after an interrupted cleanup.
            if episode_id and config.get('backend')=='docker':
                try:
                    from .runtime import cleanup_episode
                    c=cleanup_episode(episode_id,confirm=True)
                    if set(c['removed'])!=set(c['matching_containers']) or set(c['removed_volumes'])!=set(c['matching_volumes']):
                        raise RuntimeError('one or more managed resources were not removed')
                    reason+='; managed Docker cleanup verified'
                except Exception as e:reason+='; Docker cleanup pending: '+str(e)
            with self.store.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                if episode_id:
                    row=db.execute('SELECT task,agent,seed,status,result FROM episodes WHERE id=?',(episode_id,)).fetchone()
                    if row:
                        task,agent,seed,status,raw=row
                        if status in ('PREPARING','RUNNING','VERIFYING'):
                            terminal={'id':episode_id,'task':task,'agent':agent,'seed':seed,'backend':config.get('backend'),
                                      'status':'INTERRUPTED','strict_success':None,'reward':None,'error':reason}
                            db.execute("UPDATE episodes SET status='INTERRUPTED',result=? WHERE id=? AND status IN ('PREPARING','RUNNING','VERIFYING')",(json.dumps(terminal),episode_id))
                        elif raw:terminal=json.loads(raw)
                        else:terminal=None
                        if terminal and not any(r.get('id')==episode_id for r in results):
                            results.append({k:terminal.get(k) for k in ('id','status','strict_success','reward')})
                db.execute("UPDATE experiments SET status='INTERRUPTED',result=?,error=?,updated=? WHERE id=? AND status='RUNNING'",(json.dumps(results),reason,time.time(),id))
        return len(rows)

    def recover_interrupted(self):
        with self._worker_lock() as acquired:
            if not acquired:raise RuntimeError('cannot recover while another scheduler worker is active')
            return self._recover_interrupted()
    def _claim(self):
        r=resources(self.store.root)
        if r['disk_free_bytes']<self.min_disk or (r['available_ram_bytes'] is not None and r['available_ram_bytes']<self.min_ram): return None
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute("SELECT 1 FROM experiments WHERE status='RUNNING' LIMIT 1").fetchone():return None
            row=db.execute("SELECT id FROM experiments WHERE status='QUEUED' ORDER BY priority DESC,created,id LIMIT 1").fetchone()
            if not row:return None
            db.execute("UPDATE experiments SET status='RUNNING',updated=? WHERE id=?",(time.time(),row[0]))
        return self.get(row[0])
    def run_once(self):
        with self._worker_lock() as acquired:
            if not acquired:return None
            self._recover_interrupted()
            return self._run_once_locked()

    def _run_once_locked(self):
        job=self._claim()
        if not job:return None
        id=job['id']; config=job['config']; results=[]; state='COMPLETED'; error=None
        def attach(episode):
            with self.store.connect() as db: db.execute('UPDATE experiments SET episode_id=?,updated=? WHERE id=? AND status=\'RUNNING\'',(episode,time.time(),id))
        try:
            for i in range(config['runs']):
                if self.get(id)['cancel_requested'] or self.stop_event.is_set(): state='CANCELLED'; break
                row=run_episode(config['task'],config['agent'],config['seed']+i,config['backend'],self.store.root,config.get('model'),provider=config.get('provider','ollama'),profile=config.get('profile','eco'),on_start=attach,cancel=lambda: self.stop_event.is_set() or self.get(id)['cancel_requested']); results.append({'id':row['id'],'status':row['status'],'strict_success':row['strict_success'],'reward':row['reward']})
                with self.store.connect() as db: db.execute('UPDATE experiments SET result=?,updated=? WHERE id=?',(json.dumps(results),time.time(),id))
                if row['status']!='COMPLETED':state='CANCELLED' if row['status']=='CANCELLED' else 'INFRASTRUCTURE_ERROR'; error=row.get('error'); break
            if self.get(id)['cancel_requested'] and state=='COMPLETED':state='CANCELLED'
        except Exception as e:
            from .runtime import EpisodeCancelled
            state='CANCELLED' if isinstance(e,EpisodeCancelled) or self.get(id)['cancel_requested'] else 'INFRASTRUCTURE_ERROR'; error=f'{type(e).__name__}: {e}'
        with self.store.connect() as db: db.execute("UPDATE experiments SET status=?,result=?,error=?,updated=? WHERE id=? AND status='RUNNING'",(state,json.dumps(results),error,time.time(),id))
        return self.get(id)
    def serve(self):
        while not self.stop_event.is_set():
            if self.run_once() is None:self.stop_event.wait(.5)
