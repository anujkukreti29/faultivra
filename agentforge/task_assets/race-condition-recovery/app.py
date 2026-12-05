import json, sqlite3, sys, threading
from concurrent.futures import ThreadPoolExecutor
requests=json.loads(sys.argv[1])
barrier=threading.Barrier(len(requests),timeout=5)
def credit(req):
    db=sqlite3.connect('data.db',timeout=10)
    try:
        row=db.execute('SELECT balance FROM accounts WHERE id=?',(req['id'],)).fetchone()
        barrier.wait()  # synchronize the interleaving for reproducible contention
        if not row or req['amount']<=0:return False
        with db:
            db.execute('UPDATE accounts SET balance=? WHERE id=?',(row[0]+req['amount'],req['id']))
        return True
    finally:db.close()
with ThreadPoolExecutor(max_workers=len(requests)) as pool:
    print(json.dumps(list(pool.map(credit,requests))))
