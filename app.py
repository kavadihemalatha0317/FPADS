
from flask import Flask, render_template, request, redirect, url_for, flash
from backend.database import get_connection
from backend.section_b import calculate_section_b_score

app = Flask(__name__)
import os

app.secret_key = os.environ.get("FLASK_SECRET_KEY")


# HOME PAGE
@app.route("/")
def home():
    return render_template("index.html")


# FACULTY LOGIN
@app.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":

        faculty_id = request.form.get("faculty_id")

        connection = None
        cursor = None

        try:
            connection = get_connection()
            cursor = connection.cursor()

            cursor.execute(
                "SELECT FACULTY_ID FROM FACULTY WHERE FACULTY_ID = :id",
                {"id": faculty_id}
            )

            faculty = cursor.fetchone()

            if faculty:
                return redirect(
                    url_for("section_a", faculty_id=faculty_id)
                )

            flash("Faculty ID not found.")

        except Exception as e:
            print("Login Error:", repr(e), flush=True)
            flash("Unable to login. Please try again.")

        finally:
            if cursor:
                cursor.close()

            if connection:
                connection.close()

    return render_template("login.html")


# SECTION A - GENERAL INFORMATION
@app.route("/section-a/<faculty_id>", methods=["GET", "POST"])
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

            print("SECTION A DATA SAVED SUCCESSFULLY", flush=True)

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

    # FETCH SAVED SECTION A DETAILS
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
        """, {
            "faculty_id": faculty_id
        })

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

    except Exception as e:
        print("SECTION A FETCH ERROR:", repr(e), flush=True)
        flash(f"Unable to load Section A details: {e}")

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()

    return render_template(
        "section_a.html",
        faculty_id=faculty_id,
        data=data
    )


# EDUCATIONAL QUALIFICATIONS
@app.route("/qualifications/<faculty_id>", methods=["GET", "POST"])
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

            print("Qualification Error:", repr(e), flush=True)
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
def section_b(faculty_id):

    connection = None
    cursor = None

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

    except Exception as e:
        print("SECTION B FACULTY ERROR:", repr(e), flush=True)
        flash("Unable to load faculty details.")
        return redirect(url_for("login"))

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()

    data = {}
    result = None

    if request.method == "POST":

        scores = {
            "teaching_process": request.form.get("teaching_process"),
            "student_feedback": request.form.get("student_feedback"),
            "results": request.form.get("results"),
            "theory_files": request.form.get("theory_files"),
            "practical_files": request.form.get("practical_files")
        }

        data = scores

        try:
            result = calculate_section_b_score(scores)
            flash("Section B score calculated successfully!")

        except ValueError as e:
            flash(str(e))

    return render_template(
        "section_b.html",
        faculty_id=faculty_id,
        faculty_name=faculty_name,
        data=data,
        result=result
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True, use_reloader=False)
