import os,json,sqlite3,sys,subprocess
from contextlib import closing
retained=[]
def item(id,nonce):
    with closing(sqlite3.connect('data.db')) as db:
        row=db.execute('SELECT amount FROM items WHERE id=?',(id,)).fetchone()
    if row is None: return {'status':404}
    retained.append(bytearray(b"x" * 262144))
    return {'status':200,'id':id,'amount':row[0],'nonce':nonce}

if __name__=='__main__':
    print(json.dumps({'status':'ready'}),flush=True)
    for line in sys.stdin:
        try:
            req=json.loads(line); result=item(req['id'],req['nonce'])
        except Exception: result={'status':500}
        print(json.dumps(result),flush=True)
