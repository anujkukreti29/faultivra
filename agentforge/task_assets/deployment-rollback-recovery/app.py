import os,json,sqlite3,sys,subprocess
RELEASE = "broken"
def item(id,nonce):
    with sqlite3.connect('data.db') as db:
        row=db.execute('SELECT amount FROM items WHERE id=?',(id,)).fetchone()
    if row is None: return {'status':404}
    return {'status':200,'id':id,'amount':row[0]*(100 if RELEASE=='broken' else 1),'nonce':nonce}

if __name__=='__main__':
    print(json.dumps({'status':'ready'}),flush=True)
    for line in sys.stdin:
        try:
            req=json.loads(line); result=item(req['id'],req['nonce'])
        except Exception: result={'status':500}
        print(json.dumps(result),flush=True)
