"""Year-specific appraisal persistence. Existing legacy tables remain untouched."""
import json
import secrets
from datetime import datetime, timezone

from werkzeug.security import generate_password_hash, check_password_hash

KEY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def normalize_recovery_key(key):
    compact = "".join(key.split()).replace("-", "").upper()
    if len(compact) == 20 and all(ch in KEY_ALPHABET for ch in compact):
        return compact
    # Previously issued keys are case-sensitive and remain valid.
    return key


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read_lob(value):
    return value.read() if hasattr(value, "read") else value


def event(cursor, fid, year, actor, action):
    cursor.execute("""
        INSERT INTO FPADS_APPRAISAL_EVENTS
        (EVENT_ID,FACULTY_ID,YEAR_CODE,ACTOR,ACTION_NAME,EVENT_AT)
        VALUES (:eid,:fid,:year,:actor,:action,:stamp)
    """, dict(eid=secrets.token_hex(16), fid=fid, year=year,
              actor=actor[:100], action=action, stamp=now()))


class Store:
    def __init__(self, connect, sqlite=False):
        self.connect = connect
        self.sqlite = sqlite

    def lock(self):
        return "" if self.sqlite else " FOR UPDATE"

    def payload_bind(self, cursor):
        if not self.sqlite:
            import oracledb
            cursor.setinputsizes(payload=oracledb.DB_TYPE_CLOB)

    def years(self):
        con = self.connect()
        try:
            cur = con.cursor()
            cur.execute("SELECT YEAR_CODE, IS_OPEN FROM FPADS_YEARS ORDER BY YEAR_CODE DESC")
            return cur.fetchall()
        finally:
            con.close()

    def faculty_years(self, fid):
        con = self.connect()
        try:
            cur = con.cursor()
            cur.execute("""SELECT y.YEAR_CODE,y.IS_OPEN,a.STATUS,a.VERSION_NO,a.PAYLOAD,a.REVIEW_NOTE
                FROM FPADS_YEARS y LEFT JOIN FPADS_APPRAISALS a
                ON a.YEAR_CODE=y.YEAR_CODE AND a.FACULTY_ID=:fid ORDER BY y.YEAR_CODE DESC""", dict(fid=fid))
            return [(year, bool(opened), None if status is None else dict(status=status, version=version,
                    data=json.loads(read_lob(payload)), note=note or ''))
                    for year, opened, status, version, payload, note in cur.fetchall()]
        finally:
            con.close()

    def report_rows(self):
        con = self.connect()
        try:
            cur = con.cursor()
            cur.execute("""SELECT FACULTY_ID,YEAR_CODE,STATUS,PAYLOAD FROM FPADS_APPRAISALS
                WHERE STATUS IN ('SUBMITTED','UNDER_REVIEW','CHANGES_REQUESTED','APPROVED')
                ORDER BY YEAR_CODE DESC,FACULTY_ID""")
            for fid, year, status, payload in cur:
                yield fid, year, status, json.loads(read_lob(payload))
        finally:
            con.close()

    def set_year(self, year, is_open):
        con = self.connect()
        try:
            cur = con.cursor()
            cur.execute("UPDATE FPADS_YEARS SET IS_OPEN=:v WHERE YEAR_CODE=:y", dict(v=is_open,y=year))
            if not cur.rowcount:
                cur.execute("INSERT INTO FPADS_YEARS (YEAR_CODE,IS_OPEN) VALUES (:y,:v)", dict(y=year,v=is_open))
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()

    def get(self, fid, year):
        con = self.connect()
        try:
            cur = con.cursor()
            cur.execute("""SELECT STATUS,VERSION_NO,PAYLOAD,REVIEW_NOTE FROM FPADS_APPRAISALS
                           WHERE FACULTY_ID=:fid AND YEAR_CODE=:year""", dict(fid=fid,year=year))
            row = cur.fetchone()
            return None if not row else dict(status=row[0], version=row[1],
                data=json.loads(read_lob(row[2])), note=row[3] or "")
        finally:
            con.close()

    def save(self, fid, year, version, data=None, action="save", note="", actor=None):
        con = self.connect()
        try:
            cur = con.cursor()
            cur.execute("SELECT IS_OPEN FROM FPADS_YEARS WHERE YEAR_CODE=:y", dict(y=year))
            yr = cur.fetchone()
            if not yr or (not yr[0] and action not in ("approve","review","changes")):
                raise ValueError("This academic year is closed or unavailable.")
            cur.execute("""SELECT STATUS,VERSION_NO,PAYLOAD FROM FPADS_APPRAISALS
                           WHERE FACULTY_ID=:fid AND YEAR_CODE=:year""" + self.lock(), dict(fid=fid,year=year))
            row = cur.fetchone()
            if not row:
                if action != "start":
                    raise ValueError("Start this appraisal first.")
                self.payload_bind(cur)
                cur.execute("""INSERT INTO FPADS_APPRAISALS
                    (FACULTY_ID,YEAR_CODE,STATUS,VERSION_NO,PAYLOAD,UPDATED_AT)
                    VALUES (:fid,:year,'DRAFT',1,:payload,:stamp)""",
                    dict(fid=fid,year=year,payload=json.dumps(data or {}, allow_nan=False),stamp=now()))
            else:
                status, current, payload = row
                if current != version:
                    raise ValueError("This appraisal changed in another window. Reload before saving.")
                transitions = {
                    ("DRAFT","save"): "DRAFT", ("CHANGES_REQUESTED","save"): "DRAFT",
                    ("DRAFT","submit"): "SUBMITTED", ("CHANGES_REQUESTED","submit"): "SUBMITTED",
                    ("SUBMITTED","review"): "UNDER_REVIEW", ("UNDER_REVIEW","approve"): "APPROVED",
                    ("SUBMITTED","changes"): "CHANGES_REQUESTED",
                    ("UNDER_REVIEW","changes"): "CHANGES_REQUESTED",
                }
                target = transitions.get((status,action))
                if not target:
                    raise ValueError("This action is unavailable in the current status.")
                if action == "submit" and not all((data or {}).get(k) for k in ("a","qualifications","b","c")):
                    raise ValueError("Complete Sections A, qualifications, B and C before submitting.")
                if action in ("review","approve","changes"):
                    payload = read_lob(payload)
                else:
                    payload = json.dumps(data, allow_nan=False)
                self.payload_bind(cur)
                cur.execute("""UPDATE FPADS_APPRAISALS SET STATUS=:status,VERSION_NO=VERSION_NO+1,
                    PAYLOAD=:payload,UPDATED_AT=:stamp,REVIEW_NOTE=:note
                    WHERE FACULTY_ID=:fid AND YEAR_CODE=:year AND VERSION_NO=:version""",
                    dict(status=target,payload=payload,stamp=now(),note=note or None,
                         fid=fid,year=year,version=version))
                if cur.rowcount != 1:
                    raise ValueError("Concurrent update. Reload and try again.")
            event(cur, fid, year, actor or fid, action)
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()

    def submissions(self):
        con = self.connect()
        try:
            cur = con.cursor()
            cur.execute("""SELECT FACULTY_ID,YEAR_CODE,STATUS,VERSION_NO FROM FPADS_APPRAISALS
                WHERE STATUS IN ('SUBMITTED','UNDER_REVIEW','CHANGES_REQUESTED','APPROVED')
                ORDER BY YEAR_CODE DESC,FACULTY_ID""")
            return cur.fetchall()
        finally:
            con.close()

    def recovery_key(self, fid):
        key = "".join(secrets.choice(KEY_ALPHABET) for _ in range(20))
        hashed = generate_password_hash(key)
        con = self.connect()
        try:
            cur = con.cursor()
            cur.execute("DELETE FROM FPADS_RECOVERY_KEYS WHERE FACULTY_ID=:fid", dict(fid=fid))
            cur.execute("INSERT INTO FPADS_RECOVERY_KEYS (FACULTY_ID,KEY_HASH) VALUES (:fid,:h)", dict(fid=fid,h=hashed))
            con.commit()
            return "-".join(key[i:i+5] for i in range(0, 20, 5))
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()

    def recover(self, fid, key, password):
        con = self.connect()
        try:
            cur = con.cursor()
            cur.execute("SELECT KEY_HASH FROM FPADS_RECOVERY_KEYS WHERE FACULTY_ID=:fid" + self.lock(), dict(fid=fid))
            row = cur.fetchone()
            if not row or not check_password_hash(row[0], normalize_recovery_key(key)):
                raise ValueError("Invalid faculty ID or recovery key.")
            cur.execute("UPDATE FACULTY_AUTH SET PASSWORD_HASH=:h WHERE FACULTY_ID=:fid",
                        dict(h=generate_password_hash(password),fid=fid))
            if cur.rowcount != 1:
                raise ValueError("Invalid faculty ID or recovery key.")
            cur.execute("DELETE FROM FPADS_RECOVERY_KEYS WHERE FACULTY_ID=:fid", dict(fid=fid))
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()
