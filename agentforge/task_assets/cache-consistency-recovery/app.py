import json, sqlite3, sys
cache={}; output=[]
with sqlite3.connect('data.db') as db:
    for request in json.loads(sys.argv[1]):
        key=request['id']
        if request['op']=='get':
            if key not in cache:
                cache[key]=db.execute('SELECT balance FROM accounts WHERE id=?',(key,)).fetchone()[0]
            output.append(cache[key])
        else:
            value=request['value']
            with db:
                db.execute("UPDATE accounts SET balance=? WHERE id=?", (value, key))
            output.append(True)
print(json.dumps(output))
