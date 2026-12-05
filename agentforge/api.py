from contextlib import asynccontextmanager
import asyncio,json,threading
from fastapi import FastAPI,HTTPException,Query,Request
from fastapi.responses import StreamingResponse,HTMLResponse
from pydantic import BaseModel,Field,ConfigDict
from typing import Literal
from . import __version__
from .engine import Store
from .tasks import registry
from .scheduler import Scheduler,resources,TERMINAL
from .analytics import summarize,calibration
from pathlib import Path

class ExperimentRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    task:str
    agent:Literal['oracle','noop','scripted','scripted-recovery','local']='oracle'
    backend:Literal['native','docker']='native'
    seed:int=42
    runs:int=Field(1,ge=1,le=20)
    priority:int=Field(0,ge=-10,le=10)
    model:str|None=Field(None,max_length=200)
    provider:Literal['ollama','llama.cpp']='ollama'
    profile:Literal['eco','balanced','advanced']='eco'

def create_app(root='.agentforge'):
    store=Store(root); scheduler=Scheduler(root)
    @asynccontextmanager
    async def lifespan(app):
        scheduler.stop_event.clear(); worker=threading.Thread(target=scheduler.serve,daemon=True); worker.start()
        try:yield
        finally:scheduler.stop_event.set(); await asyncio.to_thread(worker.join,2)
    app=FastAPI(title='AgentForge',version=__version__,lifespan=lifespan)
    @app.middleware('http')
    async def protect(request:Request,call_next):
        from fastapi.responses import JSONResponse
        host=request.headers.get('host','').split(':')[0]
        if host not in ('127.0.0.1','localhost','testserver'):return JSONResponse({'detail':'loopback host required'},status_code=403)
        if request.method not in ('GET','HEAD','OPTIONS'):
            origin=request.headers.get('origin')
            if request.headers.get('x-agentforge-request')!='local' or (origin and origin not in ('http://'+request.headers.get('host',''),'https://'+request.headers.get('host',''))):return JSONResponse({'detail':'local request header and same origin required'},status_code=403)
        return await call_next(request)
    @app.get('/',response_class=HTMLResponse)
    def dashboard():return (Path(__file__).parent/'dashboard.html').read_text()
    @app.get('/api/v1/health')
    def health():
        from .capabilities import status
        from .runtime import docker_available
        c=status();return {'status':'ok','mode':'capability-gated','autonomous_enabled':c['enabled'],'docker_available':docker_available(),'capability':c}
    @app.get('/api/v1/rl/reference')
    def rl_reference():
        p=Path(__file__).parent/'rl_reference.json'
        if not p.is_file():raise HTTPException(404,'no recorded RL experiment')
        data=json.loads(p.read_text());data.pop('policy',None);return data
    @app.get('/api/v1/models')
    def models(provider:Literal['ollama','llama.cpp']='ollama'):
        from .local_agent import discover_models
        return discover_models(provider)
    @app.get('/api/v1/tasks')
    def tasks():return [{'id':t.id,'version':t.version,'category':t.category,'instruction':t.instruction,'difficulty':'uncalibrated','training_eligible':t.id in __import__('agentforge.demonstrations',fromlist=['TRAINING_REPAIRS']).TRAINING_REPAIRS} for t in registry().values()]
    @app.get('/api/v1/tasks/{id}')
    def task(id:str):
        t=registry().get(id)
        if not t:raise HTTPException(404,'task not found')
        return {'id':t.id,'version':t.version,'category':t.category,'instruction':t.instruction,'digest':t.digest}
    @app.post('/api/v1/experiments',status_code=202)
    def create(body:ExperimentRequest):
        try:return scheduler.enqueue(**body.model_dump())
        except ValueError as e:raise HTTPException(400,str(e))
    @app.get('/api/v1/experiments')
    def experiments(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0)):return scheduler.list(limit,offset)
    @app.get('/api/v1/experiments/{id}')
    def experiment(id:str):
        r=scheduler.get(id)
        if not r:raise HTTPException(404,'experiment not found')
        return r
    @app.post('/api/v1/experiments/{id}/cancel')
    def cancel(id:str):
        r=scheduler.cancel(id)
        if not r:raise HTTPException(404,'experiment not found')
        return r
    @app.get('/api/v1/experiments/{id}/events')
    async def events(id:str,request:Request):
        if not scheduler.get(id):raise HTTPException(404,'experiment not found')
        async def generate():
            last=None
            while not await request.is_disconnected():
                job=scheduler.get(id); payload=json.dumps(job)
                if payload!=last:yield 'data: '+payload+'\n\n';last=payload
                else:yield ': heartbeat\n\n'
                if job['status'] in TERMINAL:break
                await asyncio.sleep(.5)
        return StreamingResponse(generate(),media_type='text/event-stream',headers={'Cache-Control':'no-cache','X-Accel-Buffering':'no'})
    @app.get('/api/v1/episodes')
    def episodes(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0)):return store.list(limit,offset)
    @app.get('/api/v1/episodes/{id}')
    def episode(id:str):
        r=store.get(id)
        if r is None:raise HTTPException(404,'episode not found or not finalized')
        return r
    @app.get('/api/v1/episodes/{id}/trajectory')
    def trajectory(id:str,limit:int=Query(100,ge=1,le=500),offset:int=Query(0,ge=0)):
        try:
            from itertools import islice
            return list(islice(store.iter_events(id),offset,offset+limit))
        except ValueError:raise HTTPException(404,'episode not found')
    @app.get('/api/v1/episodes/{id}/events')
    async def episode_events(id:str,request:Request,offset:int=Query(0,ge=0)):
        if len(id)!=32 or any(c not in '0123456789abcdef' for c in id):raise HTTPException(404,'episode not found')
        with store.connect() as db:
            if not db.execute('SELECT 1 FROM episodes WHERE id=?',(id,)).fetchone():raise HTTPException(404,'episode not found')
        async def generate():
            from itertools import islice
            last=request.headers.get('last-event-id','')
            cursor=max(offset,int(last)) if last.isascii() and last.isdecimal() and len(last)<=9 else offset
            while not await request.is_disconnected():
                events=list(islice(store.iter_events(id),cursor,cursor+100))
                for event in events:
                    cursor+=1;yield 'id: '+str(cursor)+'\ndata: '+json.dumps(event)+'\n\n'
                if len(events)<100:
                    terminal=store.get(id)
                    if terminal is not None:
                        # Finalization can race the first read. Drain any events
                        # committed between that read and the terminal DB update.
                        remaining=list(islice(store.iter_events(id),cursor,cursor+100))
                        for event in remaining:
                            cursor+=1;yield 'id: '+str(cursor)+'\ndata: '+json.dumps(event)+'\n\n'
                        if len(remaining)==100:continue
                        yield 'event: end\ndata: '+json.dumps({'status':terminal['status']})+'\n\n'
                        break
                    yield ': heartbeat\n\n';await asyncio.sleep(.3)
        return StreamingResponse(generate(),media_type='text/event-stream',headers={'Cache-Control':'no-cache','X-Accel-Buffering':'no'})
    @app.get('/api/v1/analytics/comparison')
    def compare(group:Literal['agent','task','model']='agent'):return summarize(store,group)
    @app.get('/api/v1/calibration')
    def calibrate():return calibration(store)
    @app.get('/api/v1/system/resources')
    def system():return resources(store.root)
    @app.post('/api/v1/datasets/export',status_code=201)
    def export(format:Literal['evaluation','offline-rl','sft','preference','failure-analysis']='evaluation'):
        from .datasets import export_dataset
        import uuid
        dest=store.root/'exports';dest.mkdir(exist_ok=True); path=dest/(uuid.uuid4().hex+'.jsonl')
        if format=='evaluation':return export_dataset(store,path)
        from .training_data import export_training
        return export_training(store,path,format)
    return app
