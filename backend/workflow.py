"""Year-specific appraisal workflow."""
import csv
import io
import hashlib
import hmac
import re
import secrets
import sqlite3
import time
from datetime import date
from pathlib import Path
import os
from flask import Blueprint, abort, flash, redirect, render_template, request, send_file, session, url_for
from .section_b import calculate_section_b_score, SECTION_B_LIMITS, MAX_SECTION_B
from .section_c import calculate_section_c, empty_section_c_data, ITEM_MAXIMUMS
from .workflow_store import Store
from .extra_sections import EXTRA_SECTIONS
from .appraisal_presentation import B_FIELDS, SECTION_LABELS, STATUS_LABELS, profile_errors, progress

SECTIONS = ("a", "qualifications", "b", "c")
PROFILE = ("faculty_name", "designation", "department", "qualification", "dob", "joining_date", "phd_status", "research_area")


def install(app, connect, faculty_required, admin_required):
    bp = Blueprint("workflow", __name__)
    store = Store(connect)

    def failure(exc):
        if isinstance(exc, ValueError):
            flash(str(exc))
        else:
            app.logger.error("Workflow failed: %s", type(exc).__name__)
            flash("Unable to complete the request. Check the database connection.")

    def site_token():
        if "_site_csrf" not in session:
            session["_site_csrf"] = secrets.token_urlsafe(32)
        return session["_site_csrf"]

    app.jinja_env.globals["site_csrf"] = site_token
    app.jinja_env.globals.update(section_labels=SECTION_LABELS, status_labels=STATUS_LABELS,
                                 extra_sections=EXTRA_SECTIONS, section_b_limits=SECTION_B_LIMITS,
                                 section_b_max=MAX_SECTION_B)

    def allow_attempt():
        path = os.environ.get("FPADS_REQUEST_DB") or str(
            Path(__file__).resolve().parent / "faculty_requests.sqlite3")
        address = request.remote_addr or 'unknown'
        account = (request.form.get('faculty_id') or request.form.get('admin_id') or '').strip().upper()[:100]
        identities = [(f'ip:{address}', 300), (f'account:{address}:{account}', 15)]
        stamp = int(time.time()) // 300
        db = sqlite3.connect(path, timeout=10)
        try:
            db.execute("""CREATE TABLE IF NOT EXISTS rate_limits
                       (identity TEXT PRIMARY KEY, window INTEGER NOT NULL, count INTEGER NOT NULL)""")
            with db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("DELETE FROM rate_limits WHERE window < ?", (stamp - 1,))
                allowed = True
                for identity, limit in identities:
                    digest = hmac.new(app.secret_key.encode(), identity.encode(), hashlib.sha256).hexdigest()
                    row = db.execute('SELECT window,count FROM rate_limits WHERE identity=?', (digest,)).fetchone()
                    count = row[1] + 1 if row and row[0] == stamp else 1
                    db.execute("""INSERT INTO rate_limits(identity,window,count) VALUES (?,?,?)
                        ON CONFLICT(identity) DO UPDATE SET window=excluded.window,count=excluded.count""",
                        (digest, stamp, count))
                    allowed = allowed and count <= limit
            return allowed
        finally:
            db.close()

    @app.before_request
    def protect_forms():
        if request.method == "POST":
            expected = session.get("_site_csrf", "")
            supplied = request.form.get("site_csrf", "")
            if not expected or not secrets.compare_digest(expected.encode(), supplied.encode()):
                abort(400, "This form expired. Reload the page and try again.")
            if request.endpoint in {"login", "admin_login", "register", "forgot_password", "workflow.recover"}:
                try:
                    allowed = allow_attempt()
                except sqlite3.Error:
                    abort(503, "Sign-in protection is temporarily unavailable.")
                if not allowed:
                    abort(429, "Too many attempts. Try again in five minutes.")
        if request.endpoint in {"section_a", "qualifications", "section_b", "section_c"}:
            if request.method != "GET":
                abort(409, "Open the year-specific appraisal to edit.")
            return redirect(url_for("workflow.home"))

    def fid():
        return session["faculty_id"]

    def profile(faculty_id):
        con = connect()
        try:
            cur = con.cursor()
            cur.execute("""SELECT FACULTY_NAME,DESIGNATION,DEPARTMENT,HIGHEST_QUALIFICATION,
                TO_CHAR(DATE_OF_BIRTH,'YYYY-MM-DD'),TO_CHAR(DATE_OF_JOINING,'YYYY-MM-DD'),
                PHD_STATUS,PHD_RESEARCH_AREA FROM FACULTY WHERE FACULTY_ID=:fid""", dict(fid=faculty_id))
            row = cur.fetchone()
            if not row:
                raise ValueError("Faculty record not found.")
            return dict(zip(PROFILE, (v or "" for v in row)))
        finally:
            con.close()

    @bp.route("/appraisals")
    @faculty_required
    def home():
        try:
            years = []
            for y, opened, item in store.faculty_years(fid()):
                years.append((y, bool(opened), item, progress(item['data'], EXTRA_SECTIONS, item['status']) if item else {}))
        except Exception as exc:
            failure(exc)
            years = []
        return render_template("workflow_home.html", years=years, extra_sections=EXTRA_SECTIONS)

    @bp.route("/appraisals/<year>/start", methods=["POST"])
    @faculty_required
    def start(year):
        try:
            store.save(fid(), year, 0, {"a": profile(fid()), "qualifications": []}, action="start")
        except Exception as exc:
            failure(exc)
        return redirect(url_for("workflow.home"))

    def section_page(item, year, section, submitted=None):
        data = item['data']
        editable = item['status'] in ('DRAFT', 'CHANGES_REQUESTED') and bool(dict(store.years()).get(year))
        version = submitted.get('version', item['version']) if submitted is not None else item['version']
        common = dict(year=year, faculty_id=fid(), version=version, editable=editable,
                      has_unsaved=submitted is not None)
        if section == 'a':
            fields = {k: submitted.get(k, '') for k in PROFILE} if submitted is not None else data.get('a', {})
            return render_template('section_a.html', data=fields, is_admin=False, **common)
        if section == 'qualifications':
            rows = data.get('qualifications', [])
            raw_index = submitted.get('edit_index') if submitted is not None else request.args.get('edit')
            try:
                edit_index = int(raw_index) if raw_index is not None else None
            except (TypeError, ValueError):
                edit_index = None
            if edit_index is not None and not 0 <= edit_index < len(rows):
                edit_index = None
            values = submitted if submitted is not None else (rows[edit_index] if edit_index is not None else {})
            return render_template('workflow_qualifications.html', qualifications=rows, edit_index=edit_index,
                                   form_values=values, **common)
        if section == 'b':
            saved = data.get('b', {})
            fields = {k: submitted.get(k, '') for k in B_FIELDS} if submitted is not None else saved
            result, score_warning = None, None
            if saved:
                try:
                    result = calculate_section_b_score(saved)
                except ValueError as exc:
                    score_warning = f'Saved scores need correction. {exc}'
            return render_template('section_b.html', data=fields, result=result, score_warning=score_warning,
                faculty_name=data.get('a', {}).get('faculty_name', fid()), **common)
        if section in EXTRA_SECTIONS:
            return render_template(EXTRA_SECTIONS[section]['template'],
                data=submitted if submitted is not None else data.get(section, {}), **common)
        c = data.get('c', {})
        fields = c.get('data', empty_section_c_data())
        if submitted is not None:
            fields = empty_section_c_data()
            for group, rows in fields.items():
                for i, row in enumerate(rows):
                    for key in row:
                        row[key] = submitted.get(f'{group}_{key}_{i}', '')
        return render_template('section_c.html', data=fields, scores=c.get('scores', {}),
            total_score=c.get('total_score', 0), reviewed=(submitted.get('reviewed') == 'yes'
                if submitted is not None else c.get('reviewed', False)), item_maximums=ITEM_MAXIMUMS,
            faculty_name=data.get('a', {}).get('faculty_name', fid()), **common)

    @bp.route("/appraisals/<year>/<section>", methods=["GET", "POST"])
    @faculty_required
    def section(year, section):
        if section not in SECTIONS and section not in EXTRA_SECTIONS:
            abort(404)
        try:
            item = store.get(fid(), year)
            if not item:
                raise ValueError("Start this appraisal first.")
            data = item["data"]
            editable = item["status"] in ("DRAFT", "CHANGES_REQUESTED")
            if request.method == "POST":
                if not editable:
                    raise ValueError("This appraisal is locked for review.")
                version = int(request.form.get("version", "0"))
                if section == "a":
                    fields = {k: request.form.get(k, "").strip() for k in PROFILE}
                    if not fields["faculty_name"] or not fields["department"]:
                        raise ValueError("Name and department are required.")
                    if any(len(v) > 250 for v in fields.values()):
                        raise ValueError("A profile field is too long.")
                    for key in ("dob", "joining_date"):
                        if fields[key]:
                            date.fromisoformat(fields[key])
                    data["a"] = fields
                elif section == "qualifications":
                    rows = data.setdefault("qualifications", [])
                    remove = request.form.get("remove")
                    edit = request.form.get('edit_index')
                    if remove is not None and edit is not None:
                        raise ValueError('Choose either edit or remove.')
                    if remove is not None:
                        index = int(remove)
                        if not 0 <= index < len(rows):
                            raise ValueError("Qualification not found.")
                        rows.pop(index)
                    else:
                        index = None
                        if edit is not None:
                            try:
                                index = int(edit)
                            except ValueError:
                                raise ValueError('Qualification not found.') from None
                            if not 0 <= index < len(rows):
                                raise ValueError('Qualification not found.')
                        keys = ("qualification_level","specialization","university","college_name",
                                "state_name","passing_year","percentage","class_grade")
                        entry = {k: request.form.get(k, "").strip() for k in keys}
                        if not entry["qualification_level"] or not entry["specialization"]:
                            raise ValueError("Level and specialization are required.")
                        if any(len(v) > 200 for v in entry.values()):
                            raise ValueError("Qualification field is too long.")
                        if entry["passing_year"] and not 1950 <= int(entry["passing_year"]) <= 2100:
                            raise ValueError("Invalid passing year.")
                        if entry["percentage"] and not 0 <= float(entry["percentage"]) <= 100:
                            raise ValueError("Invalid percentage.")
                        key = lambda r: tuple(str(r.get(k) or '').casefold() for k in
                            ("qualification_level","specialization","university","passing_year"))
                        if any(i != index and key(r) == key(entry) for i, r in enumerate(rows)):
                            raise ValueError("This qualification is already saved.")
                        if index is None:
                            rows.append(entry)
                        else:
                            rows[index] = entry
                elif section == "b":
                    if any(not request.form.get(k, '').strip() for k in B_FIELDS):
                        raise ValueError('Enter all five Section B scores. Use 0 where appropriate.')
                    data["b"] = calculate_section_b_score(request.form)
                elif section == "c":
                    c, scores, total = calculate_section_c(request.form)
                    data["c"] = dict(data=c, scores=scores, total_score=total,
                                     reviewed=request.form.get('reviewed') == 'yes')
                else:
                    data[section] = EXTRA_SECTIONS[section]["calculate"](request.form)
                store.save(fid(), year, version, data)
                flash("Draft saved.")
                return redirect(url_for("workflow.section", year=year, section=section))
            return section_page(item, year, section)
        except Exception as exc:
            failure(exc)
            if request.method == 'POST' and 'item' in locals() and item:
                return section_page(item, year, section, request.form)
            return redirect(url_for("workflow.home"))

    @bp.route("/appraisals/<year>/summary", methods=["GET", "POST"])
    @faculty_required
    def summary(year):
        try:
            item = store.get(fid(), year)
            if not item:
                raise ValueError("Appraisal not found.")
            if request.method == "POST":
                completed = progress(item['data'], EXTRA_SECTIONS, item['status'])
                missing = [SECTION_LABELS.get(k, EXTRA_SECTIONS.get(k, {}).get('label', k))
                           for k, done in completed.items() if not done]
                if missing:
                    raise ValueError('Complete before submitting: ' + ', '.join(missing) + '.')
                store.save(fid(), year, int(request.form.get("version", "0")), item["data"], action="submit")
                flash("Appraisal submitted for review.")
                return redirect(url_for("workflow.home"))
            return render_template("workflow_summary.html", year=year, item=item,
                completion=progress(item['data'], EXTRA_SECTIONS, item['status']),
                year_open=bool(dict(store.years()).get(year)))
        except Exception as exc:
            failure(exc)
            if 'item' in locals() and item:
                return render_template('workflow_summary.html', year=year, item=item,
                    completion=progress(item['data'], EXTRA_SECTIONS, item['status']),
                    year_open=bool(dict(store.years()).get(year)))
            return redirect(url_for("workflow.home"))

    @bp.route("/appraisals/recovery-key", methods=["GET", "POST"])
    @faculty_required
    def recovery_key():
        key = None
        if request.method == "POST":
            try:
                key = store.recovery_key(fid())
            except Exception as exc:
                failure(exc)
        response = app.make_response(render_template("workflow_key.html", key=key))
        response.headers["Cache-Control"] = "no-store"
        return response

    @bp.route("/recover", methods=["GET", "POST"])
    def recover():
        if request.method == "POST":
            password = request.form.get("password", "")
            key = request.form.get("key", "")
            if not 8 <= len(password) <= 128 or password != request.form.get("confirm", ""):
                flash("Passwords must match and contain 8–128 characters.")
            elif not key or len(key) > 128:
                flash("Enter your recovery key.")
            else:
                try:
                    store.recover(request.form.get("faculty_id", "").strip(), key, password)
                    session.clear()
                    flash("Password reset. Generate a new recovery key after signing in.")
                    return redirect(url_for("login"))
                except Exception as exc:
                    failure(exc)
        return render_template("workflow_recover.html")

    @bp.route("/admin/workflow", methods=["GET", "POST"])
    @admin_required
    def admin():
        try:
            if request.method == "POST":
                year = request.form.get("year", "")
                if not re.fullmatch(r"20\d\d-\d\d", year) or int(year[5:]) != (int(year[:4])+1) % 100:
                    raise ValueError("Use a year such as 2026-27.")
                store.set_year(year, 1 if request.form.get("open") == "1" else 0)
                flash("Academic year saved.")
                return redirect(url_for("workflow.admin"))
            return render_template("workflow_admin.html", years=store.years(), submissions=store.submissions())
        except Exception as exc:
            failure(exc)
            return render_template("workflow_admin.html", years=[], submissions=[])

    @bp.route("/admin/workflow/<faculty_id>/<year>", methods=["GET", "POST"])
    @admin_required
    def review(faculty_id, year):
        try:
            item = store.get(faculty_id, year)
            if not item:
                raise ValueError("Appraisal not found.")
            if request.method == "POST":
                action = request.form.get("action", "")
                if action not in ("review", "approve", "changes"):
                    raise ValueError("Invalid review action.")
                note = request.form.get("note", "").strip()
                if len(note.encode("utf-8")) > 1000 or (action == "changes" and not note):
                    raise ValueError("Add a short note when requesting changes.")
                store.save(faculty_id, year, int(request.form.get("version", "0")),
                           action=action, note=note, actor="admin:" + session.get("admin_user", ""))
                flash("Review saved.")
                return redirect(url_for("workflow.admin"))
            return render_template("workflow_review.html", year=year, faculty_id=faculty_id, item=item)
        except Exception as exc:
            failure(exc)
            return redirect(url_for("workflow.admin"))

    @bp.route("/admin/workflow/report.csv")
    @admin_required
    def report():
        def cell(value):
            text = str(value)
            return "'" + text if text.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")) else text
        try:
            out = io.StringIO(newline="")
            writer = csv.writer(out)
            writer.writerow(["Faculty ID","Year","Status","Section B","Section C"])
            for f,y,status,d in store.report_rows():
                writer.writerow([cell(v) for v in (f,y,status,d.get("b",{}).get("final_score",""),
                                                   d.get("c",{}).get("total_score",""))])
            return send_file(io.BytesIO(out.getvalue().encode("utf-8")), mimetype="text/csv",
                             as_attachment=True, download_name="appraisal-report.csv")
        except Exception as exc:
            failure(exc)
            return redirect(url_for("workflow.admin"))

    app.register_blueprint(bp)
