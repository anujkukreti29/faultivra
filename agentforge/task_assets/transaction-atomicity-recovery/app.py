import json, sqlite3, sys
output=[]
with sqlite3.connect('data.db') as db:
    for request in json.loads(sys.argv[1]):
        try:
            with db:
                a,b,amount=(request[k] for k in ('source','target','amount'))
                if amount<=0 or a==b: raise ValueError('invalid transfer')
                if db.execute('UPDATE accounts SET balance=balance-? WHERE id=? AND balance>=?',(amount,a,amount)).rowcount!=1: raise ValueError('insufficient funds')
                db.commit()  # accidental intermediate commit
                if db.execute('UPDATE accounts SET balance=balance+? WHERE id=?',(amount,b)).rowcount!=1: raise ValueError('missing target')
            output.append(True)
        except (ValueError,sqlite3.IntegrityError):
            output.append(False)
print(json.dumps(output))
