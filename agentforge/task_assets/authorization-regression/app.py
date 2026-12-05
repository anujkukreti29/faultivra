import json, sqlite3, sys
with sqlite3.connect('data.db') as db:
    output=[]
    for request in json.loads(sys.argv[1]):
        row=db.execute('SELECT owner,balance FROM accounts WHERE id=?',(request['id'],)).fetchone()
        if row is None:
            output.append({'status':404})
        else:
            output.append({'status':200,'balance':row[1]})
print(json.dumps(output))
