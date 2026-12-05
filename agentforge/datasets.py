import hashlib,json
from pathlib import Path

def export_dataset(store,path:Path):
    # Evaluation export, not an SFT or preference corpus; exclude trusted solution content.
    manifest={'schema':'agentforge-evaluation-v1','records':0,'purpose':'evaluation-only'}
    with path.open('x',encoding='utf-8') as f:
        for row in store.iter_rows():
            r=row['result']
            if not r or r['status']!='COMPLETED' or r['agent']=='oracle': continue
            events=[{k:v for k,v in e.items() if k in ('step','kind','exit_code','duration')} for e in store.events(r['id'])]
            record={k:r[k] for k in ('id','task','task_version','agent','seed','strict_success','reward','backend','trajectory_sha256')}; record['events']=events
            f.write(json.dumps(record)+'\n'); manifest['records']+=1
    with path.open('rb') as data: manifest['sha256']=hashlib.file_digest(data,'sha256').hexdigest()
    manifest['path']=str(path)
    path.with_suffix(path.suffix+'.manifest.json').write_text(json.dumps(manifest,indent=2)); return manifest
