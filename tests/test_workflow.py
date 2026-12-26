import os
import sys
import sqlite3
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root))
with tempfile.TemporaryDirectory() as tmp:
    os.environ.update(FLASK_SECRET_KEY="test-only", FPADS_ADMIN_ID="admin",
                      FPADS_ADMIN_PASSWORD="admin-test-password",
                      FPADS_REQUEST_DB=str(Path(tmp) / "requests.sqlite3"))
    os.environ.pop("FPADS_ADMIN_PASSWORD_HASH", None)
    dbpath = str(Path(tmp) / "workflow.sqlite3")
    def connect():
        c = sqlite3.connect(dbpath, timeout=10)
        c.create_function("TO_CHAR", 2, lambda value, fmt: value)
        return c
    from werkzeug.security import generate_password_hash
    c = connect()
    c.executescript("""
      CREATE TABLE FACULTY (FACULTY_ID VARCHAR2(30) PRIMARY KEY,FACULTY_NAME TEXT,
        DESIGNATION TEXT,DEPARTMENT TEXT,HIGHEST_QUALIFICATION TEXT,DATE_OF_BIRTH TEXT,
        DATE_OF_JOINING TEXT,PHD_STATUS TEXT,PHD_RESEARCH_AREA TEXT);
      CREATE TABLE FACULTY_AUTH (FACULTY_ID TEXT PRIMARY KEY,PASSWORD_HASH TEXT);
    """)
    c.executescript((root / "backend/workflow_schema.sql").read_text(encoding="utf-8"))
    c.execute("INSERT INTO FACULTY VALUES ('F001','Test Faculty','','CSE','','','','','')")
    c.execute("INSERT INTO FACULTY_AUTH VALUES (?,?)", ("F001", generate_password_hash("faculty-test-password")))
    c.commit()
    c.close()
    import types
    db = types.ModuleType("backend.database")
    db.get_connection = connect
    sys.modules["backend.database"] = db
    import backend.workflow as workflow
    from backend.workflow_store import Store
    db.get_connection = connect
    workflow.Store = lambda connect: Store(connect, sqlite=True)
    import app as module
    module.app.config["TESTING"] = True

    def post(client, path, values):
        client.get(path)
        with client.session_transaction() as session:
            token = session["_site_csrf"]
        return client.post(path, data={**values, "site_csrf": token})

    admin = module.app.test_client()
    assert post(admin, "/admin-login", dict(admin_id="admin",password="admin-test-password")).status_code == 302
    assert post(admin, "/admin/workflow", dict(year="2026-27",open="1")).status_code == 302
    faculty = module.app.test_client()
    assert post(faculty, "/login", dict(faculty_id="F001",password="faculty-test-password")).status_code == 302
    assert faculty.get("/appraisals").status_code == 200
    assert post(faculty, "/appraisals/2026-27/start", {}).status_code == 302
    store = Store(connect, sqlite=True)
    assert store.get("F001","2026-27")["version"] == 1
    for section in ("a","qualifications","b","c"):
        assert faculty.get("/appraisals/2026-27/" + section).status_code == 200, section
    assert post(faculty, "/appraisals/2026-27/summary", dict(version="1")).status_code == 200
    assert store.get("F001", "2026-27")["status"] == "DRAFT"
    bad = post(faculty, "/appraisals/2026-27/b", dict(version="1", teaching_process="invalid"))
    assert bad.status_code == 200 and b'invalid' in bad.data
    assert b'data-has-unsaved' in bad.data
    assert post(faculty, "/appraisals/2026-27/a", dict(version="1", faculty_name="Test Faculty",
        designation="Professor", department="CSE", qualification="PhD", dob="1985-01-01",
        joining_date="2010-01-01", phd_status="Completed")).status_code == 302
    assert post(faculty, "/appraisals/2026-27/qualifications", dict(version="2",
        qualification_level="PG",specialization="CS",university="University",passing_year="2020")).status_code == 302
    view = faculty.get("/appraisals/2026-27/qualifications?edit=0")
    assert view.status_code == 200 and b'Edit qualification' in view.data and b'value="CS"' in view.data
    assert post(faculty, "/appraisals/2026-27/qualifications", dict(version="3",edit_index="0",
        qualification_level="PG",specialization="Computer Science",university="University",passing_year="2020")).status_code == 302
    assert store.get("F001", "2026-27")["data"]["qualifications"][0]["specialization"] == "Computer Science"
    assert post(faculty, "/appraisals/2026-27/b", dict(version="4",teaching_process="10",
        student_feedback="10",results="10",theory_files="10",practical_files="10")).status_code == 302
    assert post(faculty, "/appraisals/2026-27/c", dict(version="5", reviewed="yes")).status_code == 302
    assert post(faculty, "/appraisals/2026-27/summary", dict(version="6")).status_code == 302
    assert store.get("F001","2026-27")["status"] == "SUBMITTED"
    assert admin.get("/admin/workflow/F001/2026-27").status_code == 200
    assert post(admin, "/admin/workflow/F001/2026-27", dict(version="7",action="review")).status_code == 302
    assert post(admin, "/admin/workflow/F001/2026-27", dict(version="8",action="approve")).status_code == 302
    assert store.get("F001","2026-27")["status"] == "APPROVED"
    assert admin.get("/admin/workflow/report.csv").status_code == 200
    assert faculty.post("/appraisals/2026-27/a", data={}).status_code == 400
    assert faculty.get("/appraisals/recovery-key").status_code == 200
    key = store.recovery_key("F001")
    store.recover("F001", key, "replacement-password")
    assert faculty.get("/appraisals").status_code == 302
    assert b'/admin-login' not in module.app.test_client().get('/').data
    assert b'/admin-login' not in module.app.test_client().get('/choose-login').data
    assert admin.get('/logout').status_code == 405
    assert admin.post('/logout').status_code == 400
    with admin.session_transaction() as sess:
        token = sess['_site_csrf']
    assert admin.post('/logout', data={'site_csrf':token}).status_code == 302
    assert admin.get('/admin').status_code == 302
    print("SQLite workflow tests passed: login, drafts, review, report, CSRF, recovery and session revocation.")

