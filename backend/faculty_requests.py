"""Local queue for faculty registration and password-reset approvals."""
import os
import sqlite3
from pathlib import Path

from werkzeug.security import generate_password_hash


def _connect():
    path = os.environ.get("FPADS_REQUEST_DB") or str(
        Path(__file__).resolve().parent / "faculty_requests.sqlite3"
    )
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("""
        CREATE TABLE IF NOT EXISTS requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL,
            faculty_id TEXT NOT NULL,
            faculty_name TEXT,
            password_hash TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    db.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS pending_request_id
        ON requests (UPPER(faculty_id), kind) WHERE status = 'pending'
    """)
    db.commit()
    return db


def submit_request(kind, faculty_id, faculty_name, password):
    db = _connect()
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            count = db.execute("SELECT COUNT(*) FROM requests WHERE status = 'pending'").fetchone()[0]
            if count >= 500:
                raise ValueError("The request queue is full. Please contact the administrator.")
            db.execute("""
                INSERT INTO requests (kind, faculty_id, faculty_name, password_hash)
                VALUES (?, ?, ?, ?)
            """, (kind, faculty_id, faculty_name or None, generate_password_hash(password)))
    except sqlite3.IntegrityError:
        raise ValueError("A request for this ID is already pending. Contact the admin.") from None
    finally:
        db.close()


def pending_requests():
    db = _connect()
    try:
        return [dict(row) for row in db.execute("""
            SELECT id, kind, faculty_id, faculty_name, created_at
            FROM requests WHERE status = 'pending' ORDER BY id
        """)]
    finally:
        db.close()


def review_request(request_id, approve, get_connection):
    db = _connect()
    oracle = None
    cursor = None
    try:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT * FROM requests WHERE id = ? AND status = 'pending'",
            (request_id,)
        ).fetchone()
        if not row:
            raise ValueError("This request has already been reviewed.")
        if approve:
            oracle = get_connection()
            cursor = oracle.cursor()
            cursor.execute("""
                SELECT FACULTY_ID, FACULTY_NAME FROM FACULTY
                WHERE UPPER(TRIM(FACULTY_ID)) = UPPER(TRIM(:faculty_id))
                FOR UPDATE
            """, {"faculty_id": row["faculty_id"]})
            matches = cursor.fetchall()
            if len(matches) > 1:
                raise ValueError("Multiple matching faculty records. Check the database.")
            faculty_id = matches[0][0] if matches else row["faculty_id"]
            if not matches:
                raise ValueError('Faculty ID is not in the college directory. Ask the administrator to verify and add the official record first.')
            if row['kind'] == 'register':
                normalize = lambda value: ' '.join((value or '').split()).casefold()
                if normalize(matches[0][1]) != normalize(row['faculty_name']):
                    raise ValueError('Faculty name does not match the college directory. Verify the official record before approval.')
            cursor.execute("""
                SELECT FACULTY_ID FROM FACULTY_AUTH WHERE FACULTY_ID = :faculty_id
            """, {"faculty_id": faculty_id})
            account = cursor.fetchone()
            if row["kind"] == "register":
                if account:
                    raise ValueError("An account already exists. Reject this registration and use a reset request.")
                cursor.execute("""
                    INSERT INTO FACULTY_AUTH (FACULTY_ID, PASSWORD_HASH)
                    VALUES (:faculty_id, :password_hash)
                """, {"faculty_id": faculty_id, "password_hash": row["password_hash"]})
            elif row["kind"] == "reset":
                if not account:
                    raise ValueError("No login account exists for this reset request.")
                cursor.execute("""
                    UPDATE FACULTY_AUTH SET PASSWORD_HASH = :password_hash
                    WHERE FACULTY_ID = :faculty_id
                """, {"faculty_id": faculty_id, "password_hash": row["password_hash"]})
                if cursor.rowcount != 1:
                    raise ValueError("Unexpected number of matching accounts.")
                cursor.execute("DELETE FROM FPADS_RECOVERY_KEYS WHERE FACULTY_ID=:fid", dict(fid=faculty_id))
            else:
                raise ValueError("Unknown request type.")
            oracle.commit()
        db.execute("""
            UPDATE requests SET status = ?, password_hash = NULL WHERE id = ?
        """, ("approved" if approve else "rejected", request_id))
        db.commit()
    except Exception:
        db.rollback()
        if oracle:
            oracle.rollback()
        raise
    finally:
        if cursor:
            cursor.close()
        if oracle:
            oracle.close()
        db.close()
