import os
import sqlite3
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.faculty_requests import submit_request, review_request, pending_requests

class Cursor:
    def __init__(self, cursor): self.cursor = cursor
    def execute(self, sql, args=None): return self.cursor.execute(sql.replace('FOR UPDATE', ''), args or {})
    def __getattr__(self, name): return getattr(self.cursor, name)

class Connection:
    def __init__(self, path): self.db = sqlite3.connect(path)
    def cursor(self): return Cursor(self.db.cursor())
    def __getattr__(self, name): return getattr(self.db, name)

with tempfile.TemporaryDirectory() as tmp:
    db = str(Path(tmp) / 'roster.sqlite3')
    c = sqlite3.connect(db)
    c.executescript('CREATE TABLE FACULTY (FACULTY_ID TEXT PRIMARY KEY,FACULTY_NAME TEXT);'
                    'CREATE TABLE FACULTY_AUTH (FACULTY_ID TEXT PRIMARY KEY,PASSWORD_HASH TEXT);'
                    'CREATE TABLE FPADS_RECOVERY_KEYS (FACULTY_ID TEXT PRIMARY KEY);'
                    "INSERT INTO FACULTY VALUES ('F001','Test Faculty');")
    c.close()
    with patch.dict(os.environ, {'FPADS_REQUEST_DB': str(Path(tmp) / 'requests.sqlite3')}):
        submit_request('register', 'F001', 'Test Faculty', 'test-password')
        review_request(pending_requests()[0]['id'], True, lambda: Connection(db))
        submit_request('register', 'F999', 'Unknown Faculty', 'test-password')
        try:
            review_request(pending_requests()[0]['id'], True, lambda: Connection(db))
            raise AssertionError('Unknown faculty was approved')
        except ValueError:
            pass
        submit_request('register', 'F002', 'Wrong Name', 'test-password')
        c = sqlite3.connect(db)
        c.execute("INSERT INTO FACULTY VALUES ('F002','Official Name')")
        c.commit(); c.close()
        request = next(r for r in pending_requests() if r['faculty_id'] == 'F002')
        try:
            review_request(request['id'], True, lambda: Connection(db))
            raise AssertionError('Mismatched faculty name was approved')
        except ValueError:
            pass
print('Official directory registration checks passed.')
