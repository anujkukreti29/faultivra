import os,json,sqlite3,sys,subprocess
ENABLED = False
FACTOR = 2
def item(id,nonce):
    if not ENABLED: return {"status":503}
    with sqlite3.connect("data.db") as db:
        db.execute("PRAGMA foreign_keys=ON")
        row=db.execute("SELECT amount FROM items WHERE id=?",(id,)).fetchone()
        if row is None: return {"status":404}
        value=row[0]*FACTOR
        db.execute("INSERT INTO receipts VALUES (?,?)",(id,value))
    return {"status":200,"id":id,"amount":value,"nonce":nonce}

if __name__=='__main__':
    print(json.dumps({'status':'ready'}),flush=True)
    for line in sys.stdin:
        try:
            req=json.loads(line); result=item(req['id'],req['nonce'])
        except Exception: result={'status':500}
        print(json.dumps(result),flush=True)
