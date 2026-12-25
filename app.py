"""Local lead delivery lab. Start with python app.py."""
import json
import re
import sqlite3
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def connect(path):
    db = sqlite3.connect(path, timeout=1)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS events (
          seq INTEGER PRIMARY KEY, id TEXT UNIQUE, email TEXT, name TEXT,
          state TEXT DEFAULT 'queued', attempts INTEGER DEFAULT 0,
          repeats INTEGER DEFAULT 0, due REAL DEFAULT 0, note TEXT DEFAULT 'Saved locally'
        );
        CREATE TABLE IF NOT EXISTS contacts (
          email TEXT PRIMARY KEY, name TEXT, version INTEGER
        );
    """)
    return db


def receive(db, data):
    if not isinstance(data, dict) or any(
        not isinstance(data.get(k), str) for k in ('id', 'name', 'email')
    ):
        return 400, 'Supply id, name and email as strings'
    key, name, email = (data[k].strip() for k in ('id', 'name', 'email'))
    email = email.lower()
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}', key):
        return 400, 'Invalid event ID'
    if not 1 <= len(name) <= 100 or not name.isprintable():
        return 400, 'Invalid name'
    if len(email) > 254 or not re.fullmatch(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+', email, re.ASCII):
        return 400, 'Enter a valid email address'
    with db:
        old = db.execute('SELECT * FROM events WHERE id=?', (key,)).fetchone()
        if old:
            if (old['name'], old['email']) != (name, email):
                return 409, 'This ID already belongs to different data'
            db.execute('UPDATE events SET repeats=repeats+1 WHERE id=?', (key,))
            return 200, 'Repeat ignored'
        db.execute('INSERT INTO events(id,name,email) VALUES(?,?,?)', (key, name, email))
    return 202, 'Saved for delivery'


def deliver(db, mode, now):
    event = db.execute("""SELECT * FROM events WHERE state='queued'
                          AND due<=? ORDER BY due,seq LIMIT 1""", (now,)).fetchone()
    if not event:
        return
    attempt = event['attempts'] + 1
    if mode != 'offline':
        # Simulate a remote commit separate from the acknowledgement.
        with db:
            db.execute("""INSERT INTO contacts VALUES(:email,:name,:seq)
                          ON CONFLICT(email) DO UPDATE SET
                          name=excluded.name, version=excluded.version
                          WHERE excluded.version > contacts.version""", dict(event))
    state, note = 'done', 'Acknowledged'
    if mode == 'offline' or (mode == 'timeout' and attempt == 1):
        note = 'CRM unavailable' if mode == 'offline' else 'Saved by CRM, reply lost'
        state = 'review' if attempt >= 4 else 'queued'
    elif attempt > 1:
        note = 'Acknowledged after retry'
    with db:
        db.execute('UPDATE events SET attempts=?,state=?,note=?,due=? WHERE seq=?',
                   (attempt, state, note, now + 2**attempt, event['seq']))


def replay(db):
    with db:
        return db.execute("""UPDATE events SET state='queued', attempts=0,
                             due=0, note='Manually requeued' WHERE state='review'""").rowcount


def snapshot(db, mode):
    totals = dict(db.execute("""SELECT count(*) accepted, coalesce(sum(repeats),0) repeats,
        count(CASE WHEN state='queued' THEN 1 END) queued,
        count(CASE WHEN state='review' THEN 1 END) review,
        (SELECT count(*) FROM contacts) contacts FROM events""").fetchone())
    rows = db.execute("""SELECT e.*, c.name AS current_name FROM events e
                         LEFT JOIN contacts c ON c.email=e.email ORDER BY seq DESC LIMIT 50""")
    return dict(mode=mode, totals=totals, events=[dict(r) for r in rows])


class Lab(HTTPServer):
    mode = 'online'

    def service_actions(self):
        try:
            deliver(self.db, self.mode, time.time())
        except sqlite3.Error as error:
            print('Storage unavailable, will retry:', error)


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(2)

    def reply(self, code, data):
        page = isinstance(data, bytes)
        body = data if page else json.dumps(data).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'text/html; charset=utf-8' if page else 'application/json')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == '/':
            return self.reply(200, (ROOT / 'index.html').read_bytes())
        if self.path == '/status':
            try:
                return self.reply(200, snapshot(self.server.db, self.server.mode))
            except sqlite3.Error:
                return self.reply(503, 'Storage unavailable')
        self.reply(404, 'Unknown route')

    def do_POST(self):
        if self.headers.get_content_type() != 'application/json':
            return self.reply(415, 'Send JSON')
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 4096:
                return self.reply(413, 'Expected 1 to 4096 bytes')
            data = json.loads(self.rfile.read(size))
            if self.path == '/leads':
                return self.reply(*receive(self.server.db, data))
            if self.path == '/mode' and data in ('offline', 'timeout', 'online'):
                self.server.mode = data
                return self.reply(200, 'CRM simulation updated')
            if self.path == '/replay':
                return self.reply(200, f'{replay(self.server.db)} requeued')
            self.reply(400, 'Unknown action')
        except (ValueError, RecursionError, TimeoutError):
            self.reply(400, 'Invalid request')
        except sqlite3.Error:
            self.reply(503, 'Storage unavailable. Retry with the same ID.')


if __name__ == '__main__':
    try:
        with Lab(('127.0.0.1', 8765), Handler) as server:
            server.db = connect(ROOT / 'demo.sqlite')
            print('Open http://127.0.0.1:8765  |  Ctrl+C to stop')
            try:
                server.serve_forever(0.15)
            finally:
                server.db.close()
    except KeyboardInterrupt:
        pass
    except (OSError, sqlite3.Error) as error:
        raise SystemExit(f'Cannot start LeadGuard: {error}')
