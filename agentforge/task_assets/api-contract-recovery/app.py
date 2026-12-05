import json, os, sqlite3
from http.server import BaseHTTPRequestHandler, HTTPServer

class Handler(BaseHTTPRequestHandler):
    def send_json(self, status, data):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        if self.path == '/health':
            return self.send_json(200, {'status':'ok'})
        if self.headers.get('Authorization') != 'Bearer demo-token':
            return self.send_json(401, {'error':'unauthorized'})
        if not self.path.startswith('/invoices/'):
            return self.send_json(404, {'error':'not found'})
        with sqlite3.connect(os.environ.get('DB_PATH','data.db')) as db:
            row = db.execute('SELECT id,total_cents,currency FROM invoices WHERE id=?',(self.path.split('/')[-1],)).fetchone()
        if row is None:
            return self.send_json(404, {'error':'not found'})
        return self.send_json(200, {'id':row[0], 'total':str(row[1]/100), 'currency':row[2]})

if __name__ == '__main__':
    HTTPServer(('127.0.0.1', int(os.environ.get('PORT','8080'))), Handler).serve_forever()
