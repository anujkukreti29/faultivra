import os, sqlite3

def run():
    with sqlite3.connect(os.environ.get('DB_PATH','data.db')) as db:
        for job_id, amount in db.execute("SELECT id,amount_cents FROM jobs WHERE status='pending'").fetchall():
            db.execute('INSERT INTO receipts(job_id,amount_cents) VALUES (?,?)',(job_id,amount))
            db.execute("UPDATE jobs SET status='done' WHERE id=?",(job_id,))

if __name__ == '__main__':
    run()
