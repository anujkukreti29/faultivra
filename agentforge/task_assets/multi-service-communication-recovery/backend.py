import os,json,sqlite3,sys,subprocess
def item(id,nonce):
    with sqlite3.connect('data.db') as db:
        row=db.execute('SELECT amount FROM items WHERE id=?',(id,)).fetchone()
    if row is None: return {'status':404}
    return {'status':200,'id':id,'amount':row[0],'nonce':nonce}

req=json.load(sys.stdin)
print(json.dumps(item(**req["payload"]) if req["version"]=="v2" else {"status":400}))
