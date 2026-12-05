import os,json,sqlite3,sys,subprocess
PROTOCOL = "v1"
def item(id,nonce):
    req={"version":PROTOCOL,"payload":{"id":id,"nonce":nonce}}
    out=subprocess.run([sys.executable,"-B","backend.py"],input=json.dumps(req),text=True,capture_output=True,timeout=5,check=True)
    return json.loads(out.stdout)

if __name__=='__main__':
    print(json.dumps({'status':'ready'}),flush=True)
    for line in sys.stdin:
        try:
            req=json.loads(line); result=item(req['id'],req['nonce'])
        except Exception: result={'status':500}
        print(json.dumps(result),flush=True)
