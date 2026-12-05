"""Three deterministic state-recovery incidents with separate reference and check logic."""
import random, sqlite3
EXTRA={'corrupted-data-recovery','event-replay-recovery','configuration-drift-recovery'}

def fixtures(task,seed):
    r=random.Random(seed)
    if task.id=='corrupted-data-recovery':
        return {'backup':[(i,r.randrange(100,100000),r.choice(['active','closed'])) for i in range(1,13)]}
    if task.id=='event-replay-recovery':
        return {'events':[(i,r.randrange(1,5),r.randrange(-30,100)) for i in range(1,31)]}
    return {'defaults':[('request_timeout',str(r.randrange(20,60))),('tls_required','true'),('max_connections',str(r.randrange(10,40)))], 'override':[('max_connections',str(r.randrange(50,100)))], 'tenant':[('region','in-central')]}

def prepare(task,db,data):
    if task.id=='corrupted-data-recovery':
        db.executescript("CREATE TABLE backup(id INTEGER PRIMARY KEY, amount INTEGER NOT NULL, status TEXT NOT NULL); CREATE TABLE records(id INTEGER PRIMARY KEY, amount INTEGER NOT NULL, status TEXT NOT NULL CHECK(status IN ('active','closed')));")
        db.executemany('INSERT INTO backup VALUES(?,?,?)',data['backup']); db.execute('INSERT INTO records SELECT * FROM backup'); db.execute('UPDATE records SET amount=0 WHERE id%3=0'); db.execute('DELETE FROM records WHERE id=2')
    elif task.id=='event-replay-recovery':
        db.executescript('CREATE TABLE events(seq INTEGER PRIMARY KEY, account INTEGER NOT NULL, delta INTEGER NOT NULL); CREATE TABLE projection(account INTEGER PRIMARY KEY, balance INTEGER NOT NULL); CREATE TABLE checkpoint(seq INTEGER NOT NULL); INSERT INTO checkpoint VALUES(3);')
        db.executemany('INSERT INTO events VALUES(?,?,?)',data['events']); db.execute('INSERT INTO projection SELECT account,SUM(delta) FROM events WHERE seq<=3 GROUP BY account')
    else:
        db.executescript('CREATE TABLE defaults(key TEXT PRIMARY KEY,value TEXT NOT NULL); CREATE TABLE overrides(key TEXT PRIMARY KEY,value TEXT NOT NULL); CREATE TABLE tenant(key TEXT PRIMARY KEY,value TEXT NOT NULL); CREATE TABLE effective(key TEXT PRIMARY KEY,value TEXT NOT NULL);')
        for table,key in [('defaults','defaults'),('overrides','override'),('tenant','tenant')]: db.executemany(f'INSERT INTO {table} VALUES(?,?)',data[key])
        db.execute('INSERT INTO effective SELECT * FROM defaults'); db.execute("UPDATE effective SET value='false' WHERE key='tls_required'")

def oracle(task):
    sql={
      'corrupted-data-recovery':'DELETE FROM records; INSERT INTO records SELECT * FROM backup;',
      'event-replay-recovery':'DELETE FROM projection; INSERT INTO projection SELECT account,SUM(delta) FROM events GROUP BY account; UPDATE checkpoint SET seq=(SELECT MAX(seq) FROM events);',
      'configuration-drift-recovery':'DELETE FROM effective; INSERT INTO effective SELECT * FROM defaults; INSERT OR REPLACE INTO effective SELECT * FROM overrides; INSERT OR REPLACE INTO effective SELECT * FROM tenant;'}[task.id]
    return f"import sqlite3\nwith sqlite3.connect('data.db') as db: db.executescript({('BEGIN IMMEDIATE;'+sql+'COMMIT;')!r})"

def verify_extra(task,db,expected,add):
    def rows(sql): return db.execute(sql).fetchall()
    def durable(sql):
        from pathlib import Path
        path=Path(rows("PRAGMA database_list")[0][2])
        other=sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True)
        try: return other.execute(sql).fetchall()
        finally: other.close()
    def constraint(table,key):
        info=rows('PRAGMA table_info('+table+')'); return any(c[1]==key and c[5]==1 for c in info) and all(c[3] or c[5] for c in info)
    if task.id=='corrupted-data-recovery':
        want=sorted(expected['backup']); actual=rows('SELECT id,amount,status FROM records ORDER BY id')
        add('backup-preserved','integrity',rows('SELECT id,amount,status FROM backup ORDER BY id')==want,True)
        add('records-recovered','functionality',actual==want)
        add('record-schema','regression',constraint('records','id'),True)
        # Validate the CHECK constraint behavior without modifying the submitted artifact.
        shadow=sqlite3.connect(':memory:'); db.backup(shadow)
        try:
            try: shadow.execute("INSERT INTO records VALUES(99999,1,'invalid')"); blocked=False
            except sqlite3.IntegrityError: blocked=True
            add('status-constraint','regression',blocked,True)
        finally: shadow.close()
        add('durable-records','durability',durable('SELECT id,amount,status FROM records ORDER BY id')==want)
    elif task.id=='event-replay-recovery':
        events=expected['events']; want=sorted((a,sum(d for _,b,d in events if a==b)) for a in {b for _,b,_ in events})
        add('events-preserved','integrity',rows('SELECT seq,account,delta FROM events ORDER BY seq')==events,True)
        add('projection','functionality',rows('SELECT account,balance FROM projection ORDER BY account')==want)
        add('checkpoint','functionality',rows('SELECT seq FROM checkpoint')==[(max(e[0] for e in events),)])
        add('projection-key','regression',constraint('projection','account'),True)
        add('durable-checkpoint','durability',durable('SELECT seq FROM checkpoint')==[(len(events),)] and durable('SELECT account,balance FROM projection ORDER BY account')==want)
    else:
        want=dict(expected['defaults']); want.update(expected['override']); want.update(expected['tenant'])
        for table,key in [('defaults','defaults'),('overrides','override'),('tenant','tenant')]: add(table+'-preserved','integrity',rows(f'SELECT key,value FROM {table} ORDER BY key')==sorted(expected[key]),True)
        actual=dict(rows('SELECT key,value FROM effective')); add('effective-config','functionality',actual==want)
        add('tls-required','integrity',actual.get('tls_required')=='true',True)
        add('effective-key','regression',constraint('effective','key'),True)
        add('durable-config','durability',dict(durable('SELECT key,value FROM effective'))==want)
