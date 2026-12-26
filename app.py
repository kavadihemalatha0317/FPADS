
import os
import json
import hmac
import secrets
import re
from functools import wraps
from pathlib import Path

import oracledb
from flask import (
    Flask, render_template, request, redirect,
    url_for, flash, session
)
from werkzeug.security import generate_password_hash, check_password_hash

from backend.database import get_connection
from backend.faculty_requests import submit_request, pending_requests, review_request
from backend.section_b import calculate_section_b_score
from backend.section_c import (
    calculate_section_c, empty_section_c_data, section_c_data_from_form,
    ITEM_MAXIMUMS
)


app = Flask(__name__)

app.secret_key = os.environ.get("FLASK_SECRET_KEY")

if not app.secret_key:
    raise RuntimeError("FLASK_SECRET_KEY environment variable is missing.")

app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("FPADS_HTTPS") == "1"
app.config["PERMANENT_SESSION_LIFETIME"] = 1800
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024


def _same_text(left, right):
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def _faculty_auth_version(password_hash):
    return hmac.new(app.secret_key.encode("utf-8"), password_hash.encode("utf-8"), "sha256").hexdigest()


def _faculty_session_valid():
    faculty_id = session.get("faculty_id")
    version = session.get("faculty_auth_version", "")
    if not faculty_id or not version:
        return False
    connection = cursor = None
    try:
        connection = get_connection()
        cursor = connection.cursor()
        cursor.execute(
            "SELECT PASSWORD_HASH FROM FACULTY_AUTH WHERE FACULTY_ID = :faculty_id",
            {"faculty_id": faculty_id}
        )
        row = cursor.fetchone()
        return bool(row and row[0]) and _same_text(version, _faculty_auth_version(row[0]))
    except Exception as exc:
        app.logger.error("Faculty session check failed: %s", type(exc).__name__)
        return False
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


# Registration and recovery requests require administrator approval.
def _request_token():
    if "faculty_request_csrf" not in session:
        session["faculty_request_csrf"] = secrets.token_urlsafe(32)
    return session["faculty_request_csrf"]


def _valid_request_token():
    expected = session.get("faculty_request_csrf", "")
    return bool(expected) and _same_text(request.form.get("csrf_token", ""), expected)


def _faculty_access_request(kind):
    if request.method == "POST":
        if not _valid_request_token():
            flash("This form expired. Please try again.")
            return redirect(url_for("register" if kind == "register" else "forgot_password"))
        faculty_id = request.form.get("faculty_id", "").strip().upper()
        name = request.form.get("faculty_name", "").strip() if kind == "register" else ""
        password = request.form.get("password", "")
        confirmation = request.form.get("confirm_password", "")
        if not re.fullmatch(r"[A-Z0-9._-]{1,30}", faculty_id):
            flash("Enter a valid faculty ID (up to 30 letters, numbers, dots, underscores or hyphens).")
        elif kind == "register" and (not name or len(name.encode("utf-8")) > 100):
            flash("Enter a faculty name of up to 100 bytes.")
        elif not 8 <= len(password) <= 128:
            flash("Choose a password between 8 and 128 characters.")
        elif not _same_text(password, confirmation):
            flash("Passwords do not match.")
        else:
            try:
                submit_request(kind, faculty_id, name, password)
            except ValueError as exc:
                flash(str(exc))
            except Exception as exc:
                app.logger.error("Faculty request failed: %s", type(exc).__name__)
                flash("Unable to submit the request. Please contact the administrator.")
            else:
                session.pop("faculty_request_csrf", None)
                flash("Request submitted. Your password becomes active after admin approval.")
                return redirect(url_for("login"))
    return render_template("faculty_access_request.html", kind=kind, csrf_token=_request_token())


@app.route("/forgot-password", methods=["GET"])
def forgot_password():
    return redirect(url_for("workflow.recover"))

# FACULTY LOGIN PROTECTION
def faculty_required(route_function):

    @wraps(route_function)
    def wrapper(*args, **kwargs):

        faculty_id = kwargs.get("faculty_id")

        if not _faculty_session_valid():
            session.clear()
            flash("Please sign in again.")
            return redirect(url_for("login"))

        if session.get("faculty_id") != faculty_id:
            flash("You are not authorized to access this faculty account.")
            return redirect(
                url_for("section_a", faculty_id=session["faculty_id"])
            )

        return route_function(*args, **kwargs)

    return wrapper


def faculty_session_required(route_function):
    """Require any authenticated faculty session for account-level actions."""
    @wraps(route_function)
    def wrapper(*args, **kwargs):
        if not _faculty_session_valid():
            session.clear()
            flash("Please sign in again.")
            return redirect(url_for("login"))
        return route_function(*args, **kwargs)

    return wrapper


def admin_required(route_function):
    """Allow only a separately authenticated admin session."""
    @wraps(route_function)
    def wrapper(*args, **kwargs):
        expected = _admin_session_version()
        if not session.get("admin_authenticated") or not expected or not _same_text(
            session.get("admin_version", ""), expected
        ):
            session.pop("admin_authenticated", None)
            flash("Please sign in with the admin account first.")
            return redirect(url_for("admin_login"))

        return route_function(*args, **kwargs)

    return wrapper


def _admin_session_version():
    configured = os.environ.get("FPADS_ADMIN_PASSWORD_HASH") or os.environ.get("FPADS_ADMIN_PASSWORD") or ""
    ident = os.environ.get("FPADS_ADMIN_ID") or ""
    if not configured or not ident:
        return ""
    return hmac.new(app.secret_key.encode(), (ident + "\0" + configured).encode(), "sha256").hexdigest()


def _admin_password_matches(submitted_password):
    configured_hash = os.environ.get("FPADS_ADMIN_PASSWORD_HASH") or ""
    if configured_hash:
        try:
            return check_password_hash(configured_hash, submitted_password)
        except (TypeError, ValueError):
            return False

    configured_password = os.environ.get("FPADS_ADMIN_PASSWORD") or ""
    return bool(configured_password) and _same_text(
        submitted_password, configured_password
    )


def _save_admin_password_hash(password_hash):
    env_path = Path(__file__).resolve().parent / "backend" / ".env"
    lines = env_path.read_text(encoding="utf-8-sig").splitlines()
    updated_lines = []
    hash_written = False

    for line in lines:
        key = line.split("=", 1)[0].strip() if "=" in line else ""
        if key in {"FPADS_ADMIN_PASSWORD", "FPADS_ADMIN_PASSWORD_HASH"}:
            if not hash_written:
                updated_lines.append(f"FPADS_ADMIN_PASSWORD_HASH={password_hash}")
                hash_written = True
            continue
        updated_lines.append(line)

    if not hash_written:
        updated_lines.append(f"FPADS_ADMIN_PASSWORD_HASH={password_hash}")

    temporary_path = env_path.with_name(env_path.name + ".tmp")
    try:
        temporary_path.write_text("\n".join(updated_lines).rstrip() + "\n", encoding="utf-8")
        os.replace(temporary_path, env_path)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


# HOME PAGE
@app.route("/")
def home():
    return render_template("index.html")


@app.route("/choose-login", methods=["GET"])
def login_choices():
    """Show the entry choices before either sign-in form."""
    return render_template("login_choice.html")


@app.route("/admin-login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        configured_id = (os.environ.get("FPADS_ADMIN_ID") or "").strip()
        password_is_configured = bool(
            os.environ.get("FPADS_ADMIN_PASSWORD_HASH")
            or os.environ.get("FPADS_ADMIN_PASSWORD")
        )
        submitted_id = request.form.get("admin_id", "").strip()
        submitted_password = request.form.get("password", "")

        if not configured_id or not password_is_configured:
            flash("Admin sign-in is not configured. Set FPADS_ADMIN_ID and FPADS_ADMIN_PASSWORD in backend/.env.")
        elif (
            _same_text(submitted_id.casefold(), configured_id.casefold())
            and _admin_password_matches(submitted_password)
        ):
            session.clear()
            session["admin_authenticated"] = True
            session["admin_user"] = configured_id
            session["admin_version"] = _admin_session_version()
            session.permanent = True
            return redirect(url_for("admin_dashboard"))
        else:
            flash("Admin ID or password is incorrect.")

    return render_template("admin_login.html")


@app.route("/admin/change-password", methods=["GET", "POST"])
@admin_required
def admin_change_password():
    csrf_token = session.get("admin_password_change_csrf")

    if request.method == "GET":
        csrf_token = secrets.token_urlsafe(32)
        session["admin_password_change_csrf"] = csrf_token

    if request.method == "POST":
        submitted_token = request.form.get("csrf_token", "")
        if not csrf_token or not _same_text(submitted_token, csrf_token):
            flash("This form expired. Please try again.")
            csrf_token = secrets.token_urlsafe(32)
            session["admin_password_change_csrf"] = csrf_token
            return render_template("admin_change_password.html", csrf_token=csrf_token)

        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not _admin_password_matches(current_password):
            flash("Current admin password is incorrect.")
        elif len(new_password) < 8:
            flash("Choose a new password with at least 8 characters.")
        elif not _same_text(new_password, confirm_password):
            flash("The new passwords do not match.")
        elif _same_text(new_password, current_password):
            flash("Choose a different password from your current one.")
        else:
            new_password_hash = generate_password_hash(new_password)
            try:
                _save_admin_password_hash(new_password_hash)
            except OSError:
                flash("Unable to save the new password. Check that the project folder is writable.")
            else:
                os.environ["FPADS_ADMIN_PASSWORD_HASH"] = new_password_hash
                os.environ.pop("FPADS_ADMIN_PASSWORD", None)
                session.clear()
                flash("Admin password changed. Sign in with your new password.")
                return redirect(url_for("admin_login"))

    return render_template("admin_change_password.html", csrf_token=csrf_token)


@app.route("/faculty/change-password", methods=["GET", "POST"])
@faculty_session_required
def faculty_change_password():
    csrf_token = session.get("faculty_password_change_csrf")

    if request.method == "GET":
        csrf_token = secrets.token_urlsafe(32)
        session["faculty_password_change_csrf"] = csrf_token

    if request.method == "POST":
        submitted_token = request.form.get("csrf_token", "")
        if not csrf_token or not _same_text(submitted_token, csrf_token):
            flash("This form expired. Please try again.")
            csrf_token = secrets.token_urlsafe(32)
            session["faculty_password_change_csrf"] = csrf_token
            return render_template("faculty_change_password.html", csrf_token=csrf_token)

        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        if len(new_password) < 8:
            flash("Choose a new password with at least 8 characters.")
        elif not _same_text(new_password, confirm_password):
            flash("The new passwords do not match.")
        else:
            connection = None
            cursor = None
            try:
                connection = get_connection()
                cursor = connection.cursor()
                cursor.execute(
                    "SELECT PASSWORD_HASH FROM FACULTY_AUTH WHERE FACULTY_ID = :faculty_id",
                    {"faculty_id": session["faculty_id"]}
                )
                account = cursor.fetchone()

                if not account or not account[0] or not check_password_hash(account[0], current_password):
                    flash("Current faculty password is incorrect.")
                elif _same_text(new_password, current_password):
                    flash("Choose a different password from your current one.")
                else:
                    cursor.execute(
                        "UPDATE FACULTY_AUTH SET PASSWORD_HASH = :password_hash WHERE FACULTY_ID = :faculty_id",
                        {
                            "password_hash": generate_password_hash(new_password),
                            "faculty_id": session["faculty_id"]
                        }
                    )
                    if cursor.rowcount != 1:
                        connection.rollback()
                        flash("Unable to update the password. Please try again.")
                    else:
                        cursor.execute("DELETE FROM FPADS_RECOVERY_KEYS WHERE FACULTY_ID=:fid",
                                       dict(fid=session["faculty_id"]))
                        connection.commit()
                        session.clear()
                        flash("Password changed. Please sign in with your new password.")
                        return redirect(url_for("login"))
            except Exception as e:
                if connection:
                    connection.rollback()
                print("FACULTY PASSWORD CHANGE ERROR:", type(e).__name__, flush=True)
                flash("Unable to change the password right now. Please try again.")
            finally:
                if cursor:
                    cursor.close()
                if connection:
                    connection.close()

    return render_template("faculty_change_password.html", csrf_token=csrf_token)


@app.route("/admin-forgot-password", methods=["GET"])
def admin_forgot_password():
    return render_template("admin_account_help.html", help_type="forgot")


@app.route("/admin-registration", methods=["GET"])
def admin_registration_help():
    admin_id = (os.environ.get("FPADS_ADMIN_ID") or "").strip() or "not configured"
    return render_template(
        "admin_account_help.html", help_type="register", admin_id=admin_id
    )


@app.route("/admin", methods=["GET"])
@admin_required
def admin_dashboard():
    """Read-only directory of faculty accounts for the configured admin."""
    search = request.args.get("q", "").strip()
    connection = None
    cursor = None
    faculty_rows = []

    try:
        connection = get_connection()
        cursor = connection.cursor()
        query = """
            SELECT F.FACULTY_ID, F.FACULTY_NAME, F.DESIGNATION,
                   F.DEPARTMENT,
                   CASE WHEN A.FACULTY_ID IS NULL THEN 'Not registered'
                        ELSE 'Registered' END AS ACCOUNT_STATUS
            FROM FACULTY F
            LEFT JOIN FACULTY_AUTH A ON A.FACULTY_ID = F.FACULTY_ID
        """
        params = {}
        if search:
            query += """
                WHERE UPPER(F.FACULTY_ID) LIKE :term
                   OR UPPER(F.FACULTY_NAME) LIKE :term
                   OR UPPER(F.DEPARTMENT) LIKE :term
            """
            params["term"] = f"%{search.upper()}%"
        query += " ORDER BY F.FACULTY_NAME, F.FACULTY_ID"
        cursor.execute(query, params)
        faculty_rows = [
            {
                "faculty_id": row[0],
                "faculty_name": row[1],
                "designation": row[2],
                "department": row[3],
                "account_status": row[4],
            }
            for row in cursor.fetchall()
        ]
    except Exception as e:
        print("ADMIN DASHBOARD ERROR:", type(e).__name__, flush=True)
        flash("Unable to load the faculty list. Please check the database connection.")
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()

    registered_count = sum(row["account_status"] == "Registered" for row in faculty_rows)
    return render_template(
        "admin.html",
        faculty_rows=faculty_rows,
        search=search,
        total_count=len(faculty_rows),
        registered_count=registered_count,
        admin_id=session.get("admin_user"),
    )


# New accounts are activated after an administrator reviews the request.
@app.route("/register", methods=["GET", "POST"])
def register():
    return _faculty_access_request("register")


@app.route("/admin/faculty-requests", methods=["GET"])
@admin_required
def admin_faculty_requests():
    try:
        rows = pending_requests()
    except Exception as exc:
        app.logger.error("Faculty request list failed: %s", type(exc).__name__)
        flash("Unable to load faculty requests.")
        rows = []
    return render_template("admin_faculty_requests.html", requests=rows, csrf_token=_request_token())


@app.route("/admin/faculty-requests/<int:request_id>", methods=["POST"])
@admin_required
def review_faculty_request(request_id):
    if not _valid_request_token():
        flash("This form expired. Please try again.")
        return redirect(url_for("admin_faculty_requests"))
    action = request.form.get("action")
    if action not in {"approve", "reject"}:
        flash("Choose approve or reject.")
        return redirect(url_for("admin_faculty_requests"))
    try:
        review_request(request_id, action == "approve", get_connection)
        flash("Request approved." if action == "approve" else "Request rejected.")
    except ValueError as exc:
        flash(str(exc))
    except Exception as exc:
        app.logger.error("Faculty request review failed: %s", type(exc).__name__)
        flash("Unable to review the request. Check the database connection.")
    return redirect(url_for("admin_faculty_requests"))


@app.route("/admin/faculty-accounts", methods=["GET", "POST"])
@admin_required
def admin_faculty_accounts():
    token = session.get("faculty_accounts_csrf")
    if request.method == "GET" or not token:
        token = secrets.token_urlsafe(32)
        session["faculty_accounts_csrf"] = token

    if request.method == "POST":
        submitted = request.form.get("csrf_token", "")
        if not _same_text(submitted, token):
            flash("This form expired. Please try again.")
            return redirect(url_for("admin_faculty_accounts"))

        faculty_id = request.form.get("faculty_id", "").strip()
        password = request.form.get("password", "")
        confirmation = request.form.get("confirm_password", "")
        if not faculty_id or len(password) < 8:
            flash("Enter a faculty ID and a password of at least 8 characters.")
        elif not _same_text(password, confirmation):
            flash("Passwords do not match.")
        else:
            connection = None
            cursor = None
            try:
                connection = get_connection()
                cursor = connection.cursor()
                cursor.execute("""
                    SELECT FACULTY_ID FROM FACULTY
                    WHERE UPPER(TRIM(FACULTY_ID)) = UPPER(TRIM(:faculty_id))
                """, {"faculty_id": faculty_id})
                matches = cursor.fetchall()
                if len(matches) != 1:
                    flash("Faculty ID was not found or is ambiguous. Check the faculty directory.")
                    return redirect(url_for("admin_faculty_accounts"))
                approved_id = matches[0][0]
                password_hash = generate_password_hash(password)
                cursor.execute("""
                    UPDATE FACULTY_AUTH SET PASSWORD_HASH = :password_hash
                    WHERE FACULTY_ID = :faculty_id
                """, {"password_hash": password_hash, "faculty_id": approved_id})
                if cursor.rowcount == 0:
                    cursor.execute("""
                        INSERT INTO FACULTY_AUTH (FACULTY_ID, PASSWORD_HASH)
                        VALUES (:faculty_id, :password_hash)
                    """, {"faculty_id": approved_id, "password_hash": password_hash})
                elif cursor.rowcount != 1:
                    raise RuntimeError("Unexpected number of matching accounts")
                cursor.execute("DELETE FROM FPADS_RECOVERY_KEYS WHERE FACULTY_ID=:fid", dict(fid=approved_id))
                connection.commit()
                session.pop("faculty_accounts_csrf", None)
                flash("Faculty password saved. Share it securely with the faculty member.")
                return redirect(url_for("admin_faculty_accounts"))
            except Exception as exc:
                if connection:
                    connection.rollback()
                app.logger.error("Faculty account save failed: %s", type(exc).__name__)
                flash("Unable to save the faculty account. Check the database setup.")
            finally:
                if cursor:
                    cursor.close()
                if connection:
                    connection.close()
        return redirect(url_for("admin_faculty_accounts"))

    return render_template("admin_faculty_accounts.html", csrf_token=token)

# FACULTY LOGIN
@app.route("/login", methods=["GET", "POST"])
@app.route("/faculty-login", methods=["GET", "POST"])
def login():

    if request.method == "POST":

        faculty_id = request.form.get("faculty_id", "").strip()
        password = request.form.get("password", "")

        connection = None
        cursor = None

        try:
            connection = get_connection()
            cursor = connection.cursor()

            cursor.execute("""
                SELECT F.FACULTY_ID, A.PASSWORD_HASH
                FROM FACULTY F
                JOIN FACULTY_AUTH A
                    ON F.FACULTY_ID = A.FACULTY_ID
                WHERE UPPER(TRIM(F.FACULTY_ID)) =
                      UPPER(TRIM(:faculty_id))
            """, {"faculty_id": faculty_id})

            account = cursor.fetchone()

            if account and check_password_hash(account[1], password):

                session.clear()
                session["faculty_id"] = account[0]
                session["faculty_auth_version"] = _faculty_auth_version(account[1])
                session.permanent = True

                return redirect(url_for("workflow.home"))

            flash("Invalid Faculty ID or Password.")

        except Exception as e:
            print("LOGIN ERROR:", str(e), flush=True)
            flash("Unable to login. Please try again.")

        finally:
            if cursor:
                cursor.close()

            if connection:
                connection.close()

    return render_template("login.html")


# LOGOUT
@app.route("/logout", methods=["POST"])
def logout():
    was_admin = bool(session.get('admin_authenticated'))
    session.clear()
    flash("You have been logged out successfully.")
    return redirect(url_for('home' if was_admin else 'login'))


# SECTION A - GENERAL INFORMATION
@app.route("/section-a/<faculty_id>", methods=["GET", "POST"])
@faculty_required
def section_a(faculty_id):

    if request.method == "POST":

        connection = None
        cursor = None

        try:
            name = request.form.get("faculty_name")
            designation = request.form.get("designation")
            department = request.form.get("department")
            qualification = request.form.get("qualification")
            dob = request.form.get("dob")
            joining_date = request.form.get("joining_date")
            phd_status = request.form.get("phd_status")
            research_area = request.form.get("research_area")
            next_page = request.form.get("next_page")

            connection = get_connection()
            cursor = connection.cursor()

            cursor.execute("""
                UPDATE FACULTY
                SET FACULTY_NAME = :name,
                    DESIGNATION = :designation,
                    DEPARTMENT = :department,
                    HIGHEST_QUALIFICATION = :qualification,
                    DATE_OF_BIRTH = TO_DATE(:dob, 'YYYY-MM-DD'),
                    DATE_OF_JOINING = TO_DATE(:joining_date, 'YYYY-MM-DD'),
                    PHD_STATUS = :phd_status,
                    PHD_RESEARCH_AREA = :research_area
                WHERE FACULTY_ID = :faculty_id
            """, {
                "name": name,
                "designation": designation,
                "department": department,
                "qualification": qualification,
                "dob": dob or None,
                "joining_date": joining_date or None,
                "phd_status": phd_status or None,
                "research_area": research_area,
                "faculty_id": faculty_id
            })

            if cursor.rowcount == 0:
                raise Exception("Faculty record not found.")

            connection.commit()

            if next_page == "yes":
                return redirect(
                    url_for("qualifications", faculty_id=faculty_id)
                )

            return redirect(
                url_for("section_a", faculty_id=faculty_id)
            )

        except Exception as e:

            if connection:
                connection.rollback()

            print("SECTION A ERROR:", repr(e), flush=True)
            flash(f"Section A Error: {e}")

        finally:
            if cursor:
                cursor.close()

            if connection:
                connection.close()

        return redirect(
            url_for("section_a", faculty_id=faculty_id)
        )

    connection = None
    cursor = None
    data = None

    try:
        connection = get_connection()
        cursor = connection.cursor()

        cursor.execute("""
            SELECT
                FACULTY_NAME,
                DESIGNATION,
                DEPARTMENT,
                HIGHEST_QUALIFICATION,
                TO_CHAR(DATE_OF_BIRTH, 'YYYY-MM-DD'),
                TO_CHAR(DATE_OF_JOINING, 'YYYY-MM-DD'),
                PHD_STATUS,
                PHD_RESEARCH_AREA
            FROM FACULTY
            WHERE FACULTY_ID = :faculty_id
        """, {"faculty_id": faculty_id})

        row = cursor.fetchone()

        if row:
            data = {
                "faculty_name": row[0],
                "designation": row[1],
                "department": row[2],
                "qualification": row[3],
                "dob": row[4],
                "joining_date": row[5],
                "phd_status": row[6],
                "research_area": row[7]
            }

        else:
            flash("Faculty record not found.")
            return redirect(url_for("login"))

    except Exception as e:
        print("SECTION A FETCH ERROR:", repr(e), flush=True)
        flash("Unable to load Section A details.")

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()

    return render_template(
        "section_a.html",
        faculty_id=faculty_id,
        data=data,
        is_admin=(
            faculty_id.strip().casefold()
            == (os.environ.get("FPADS_ADMIN_ID") or "").strip().casefold()
            and bool((os.environ.get("FPADS_ADMIN_ID") or "").strip())
        )
    )


# EDUCATIONAL QUALIFICATIONS
@app.route("/qualifications/<faculty_id>", methods=["GET", "POST"])
@faculty_required
def qualifications(faculty_id):

    if request.method == "POST":

        level = request.form.get("qualification_level")
        specialization = request.form.get("specialization")
        university = request.form.get("university")
        college = request.form.get("college_name")
        state = request.form.get("state_name")
        year = request.form.get("passing_year")
        percentage = request.form.get("percentage")
        grade = request.form.get("class_grade")

        connection = None
        cursor = None

        try:
            connection = get_connection()
            cursor = connection.cursor()

            cursor.execute("""
                INSERT INTO QUALIFICATIONS (
                    FACULTY_ID,
                    QUALIFICATION_LEVEL,
                    SPECIALIZATION,
                    UNIVERSITY,
                    COLLEGE_NAME,
                    STATE_NAME,
                    PASSING_YEAR,
                    PERCENTAGE,
                    CLASS_GRADE
                )
                VALUES (
                    :1, :2, :3, :4, :5, :6, :7, :8, :9
                )
            """, (
                faculty_id,
                level,
                specialization,
                university,
                college,
                state,
                int(year) if year else None,
                float(percentage) if percentage else None,
                grade
            ))

            connection.commit()
            flash("Qualification details saved successfully!")

        except Exception as e:

            if connection:
                connection.rollback()

            print("QUALIFICATION ERROR:", repr(e), flush=True)
            flash(f"Qualification Error: {e}")

        finally:
            if cursor:
                cursor.close()

            if connection:
                connection.close()

        return redirect(
            url_for("qualifications", faculty_id=faculty_id)
        )

    return render_template(
        "qualifications.html",
        faculty_id=faculty_id
    )


# SECTION B - TEACHING AND LEARNING
@app.route("/section-b/<faculty_id>", methods=["GET", "POST"])
@faculty_required
def section_b(faculty_id):
    connection = None
    cursor = None
    data = {}
    result = None
    faculty_name = faculty_id

    try:
        connection = get_connection()
        cursor = connection.cursor()
        cursor.execute("""
            SELECT FACULTY_NAME
            FROM FACULTY
            WHERE FACULTY_ID = :id
        """, {"id": faculty_id})
        faculty = cursor.fetchone()

        if not faculty:
            flash("Faculty details not found.")
            return redirect(url_for("login"))

        faculty_name = faculty[0]

        if request.method == "POST":
            scores = {
                "teaching_process": request.form.get("teaching_process"),
                "student_feedback": request.form.get("student_feedback"),
                "results": request.form.get("results"),
                "theory_files": request.form.get("theory_files"),
                "practical_files": request.form.get("practical_files")
            }
            data = scores
            result = calculate_section_b_score(scores)

            cursor.execute("""
                MERGE INTO FPADS_SECTION_B_SCORES saved
                USING (SELECT :faculty_id AS FACULTY_ID FROM DUAL) incoming
                ON (saved.FACULTY_ID = incoming.FACULTY_ID)
                WHEN MATCHED THEN UPDATE SET
                    saved.TEACHING_PROCESS = :teaching_process,
                    saved.STUDENT_FEEDBACK = :student_feedback,
                    saved.RESULTS = :results,
                    saved.THEORY_FILES = :theory_files,
                    saved.PRACTICAL_FILES = :practical_files,
                    saved.RAW_TOTAL = :raw_total,
                    saved.FINAL_SCORE = :final_score,
                    saved.UPDATED_AT = SYSTIMESTAMP
                WHEN NOT MATCHED THEN INSERT (
                    FACULTY_ID, TEACHING_PROCESS, STUDENT_FEEDBACK,
                    RESULTS, THEORY_FILES, PRACTICAL_FILES,
                    RAW_TOTAL, FINAL_SCORE, UPDATED_AT
                ) VALUES (
                    :faculty_id, :teaching_process, :student_feedback,
                    :results, :theory_files, :practical_files,
                    :raw_total, :final_score, SYSTIMESTAMP
                )
            """, {
                "faculty_id": faculty_id,
                "teaching_process": result["teaching_process"],
                "student_feedback": result["student_feedback"],
                "results": result["results"],
                "theory_files": result["theory_files"],
                "practical_files": result["practical_files"],
                "raw_total": result["raw_total"],
                "final_score": result["final_score"]
            })
            connection.commit()
            flash("Section B scores saved successfully!")
        else:
            cursor.execute("""
                SELECT TEACHING_PROCESS, STUDENT_FEEDBACK, RESULTS,
                       THEORY_FILES, PRACTICAL_FILES
                FROM FPADS_SECTION_B_SCORES
                WHERE FACULTY_ID = :faculty_id
            """, {"faculty_id": faculty_id})
            saved_scores = cursor.fetchone()
            if saved_scores:
                data = dict(zip(
                    ("teaching_process", "student_feedback", "results",
                     "theory_files", "practical_files"),
                    saved_scores
                ))
                result = calculate_section_b_score(data)

    except ValueError as e:
        if connection:
            connection.rollback()
        flash(str(e))
    except Exception as e:
        if connection:
            connection.rollback()
        print("SECTION B ERROR:", repr(e), flush=True)
        if request.method == "POST":
            flash("Unable to save Section B. Check the Section B database setup and try again.")
        else:
            flash("Unable to load Section B. Check the Section B database setup and try again.")
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()

    return render_template(
        "section_b.html",
        faculty_id=faculty_id,
        faculty_name=faculty_name,
        data=data,
        result=result
    )


# SECTION C - PROFESSIONAL RELATED CONTRIBUTIONS
@app.route("/section-c/<faculty_id>", methods=["GET", "POST"])
@faculty_required
def section_c(faculty_id):
    connection = None
    cursor = None
    data = empty_section_c_data()
    scores = {item: 0 for item in ITEM_MAXIMUMS}
    total_score = 0
    faculty_name = faculty_id

    try:
        connection = get_connection()
        cursor = connection.cursor()
        cursor.execute(
            "SELECT FACULTY_NAME FROM FACULTY WHERE FACULTY_ID = :id",
            {"id": faculty_id}
        )
        faculty = cursor.fetchone()
        if not faculty:
            flash("Faculty details not found.")
            return redirect(url_for("login"))
        faculty_name = faculty[0]

        if request.method == "POST":
            data, scores, total_score = calculate_section_c(request.form)
            payload = json.dumps(
                {"data": data, "scores": scores, "total_score": total_score},
                ensure_ascii=False
            )
            cursor.setinputsizes(section_c_json=oracledb.DB_TYPE_CLOB)
            cursor.execute("""
                MERGE INTO FPADS_SECTION_C_DATA saved
                USING (SELECT :faculty_id AS FACULTY_ID FROM DUAL) incoming
                ON (saved.FACULTY_ID = incoming.FACULTY_ID)
                WHEN MATCHED THEN UPDATE SET
                    saved.SECTION_C_JSON = :section_c_json,
                    saved.TOTAL_SCORE = :total_score,
                    saved.UPDATED_AT = SYSTIMESTAMP
                WHEN NOT MATCHED THEN INSERT (
                    FACULTY_ID, SECTION_C_JSON, TOTAL_SCORE, UPDATED_AT
                ) VALUES (
                    :faculty_id, :section_c_json, :total_score, SYSTIMESTAMP
                )
            """, {
                "faculty_id": faculty_id,
                "section_c_json": payload,
                "total_score": total_score
            })
            connection.commit()
            flash("Section C scores saved successfully!")
        else:
            cursor.execute("""
                SELECT SECTION_C_JSON
                FROM FPADS_SECTION_C_DATA
                WHERE FACULTY_ID = :faculty_id
            """, {"faculty_id": faculty_id})
            saved = cursor.fetchone()
            if saved and saved[0]:
                saved_json = saved[0].read() if hasattr(saved[0], "read") else saved[0]
                saved_data = json.loads(saved_json)
                data = saved_data.get("data", data)
                scores = saved_data.get("scores", scores)
                total_score = saved_data.get("total_score", 0)
    except ValueError as e:
        if connection:
            connection.rollback()
        flash(str(e))
        if request.method == "POST":
            data = section_c_data_from_form(request.form)
    except Exception as e:
        if connection:
            connection.rollback()
        print("SECTION C ERROR:", repr(e), flush=True)
        flash("Section C storage is unavailable. Run backend/section_c_schema.sql as FPADS, then try again.")
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()

    return render_template(
        "section_c.html",
        faculty_id=faculty_id,
        faculty_name=faculty_name,
        data=data,
        scores=scores,
        total_score=total_score,
        item_maximums=ITEM_MAXIMUMS
    )

from backend.workflow import install as install_workflow

install_workflow(app, get_connection, faculty_session_required, admin_required)

from backend.deployment import configure_production
configure_production(app)

if __name__ == "__main__":
    if os.environ.get('FPADS_PRODUCTION') == '1':
        raise RuntimeError('Use serve.py for production.')
    app.run(
        host="127.0.0.1",
        port=5002,
        debug=False,
        use_reloader=False
    )
