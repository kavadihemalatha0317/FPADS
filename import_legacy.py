"""Copy legacy records into a chosen academic year. Dry-run unless --apply is supplied."""
import argparse
import json
import math

from backend.database import get_connection
from backend.section_b import calculate_section_b_score, COMPONENTS, MAX_SECTION_B
from backend.workflow_store import Store, read_lob


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", required=True, help="Existing open year, e.g. 2026-27")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    store = Store(get_connection)
    if not dict(store.years()).get(args.year):
        raise SystemExit("Create and open the chosen year in the admin dashboard first.")
    con = get_connection()
    try:
        cur = con.cursor()
        cur.execute("""SELECT FACULTY_ID,FACULTY_NAME,DESIGNATION,DEPARTMENT,
            HIGHEST_QUALIFICATION,TO_CHAR(DATE_OF_BIRTH,'YYYY-MM-DD'),
            TO_CHAR(DATE_OF_JOINING,'YYYY-MM-DD'),PHD_STATUS,PHD_RESEARCH_AREA FROM FACULTY""")
        faculty = cur.fetchall()
        copied = skipped = needs_b_review = 0
        for row in faculty:
            fid = row[0]
            if store.get(fid, args.year):
                skipped += 1
                continue
            keys = ("faculty_name","designation","department","qualification","dob","joining_date","phd_status","research_area")
            data = {"a": dict(zip(keys, (v or "" for v in row[1:]))), "qualifications": []}
            cur.execute("""SELECT QUALIFICATION_LEVEL,SPECIALIZATION,UNIVERSITY,COLLEGE_NAME,
                STATE_NAME,PASSING_YEAR,PERCENTAGE,CLASS_GRADE FROM QUALIFICATIONS WHERE FACULTY_ID=:fid""", dict(fid=fid))
            qkeys = ("qualification_level","specialization","university","college_name","state_name",
                     "passing_year","percentage","class_grade")
            data["qualifications"] = [dict(zip(qkeys, ("" if v is None else str(v) for v in r))) for r in cur.fetchall()]
            cur.execute("""SELECT TEACHING_PROCESS,STUDENT_FEEDBACK,RESULTS,THEORY_FILES,PRACTICAL_FILES
                FROM FPADS_SECTION_B_SCORES WHERE FACULTY_ID=:fid""", dict(fid=fid))
            b = cur.fetchone()
            if b:
                original = dict(zip(COMPONENTS, b))
                try:
                    data['b'] = calculate_section_b_score(original)
                except ValueError:
                    # Keep legacy inputs in the draft for correction under the new limits.
                    values = {key: float(value) for key, value in original.items()}
                    if any(not math.isfinite(value) or not 0 <= value <= MAX_SECTION_B for value in values.values()):
                        raise ValueError(f'Invalid legacy Section B data for faculty {fid}.') from None
                    data['b'] = dict(values, raw_total=sum(values.values()), final_score=None,
                                     maximum_score=MAX_SECTION_B, needs_review=True)
                    needs_b_review += 1
            cur.execute("SELECT SECTION_C_JSON FROM FPADS_SECTION_C_DATA WHERE FACULTY_ID=:fid", dict(fid=fid))
            c = cur.fetchone()
            if c and c[0]:
                data["c"] = json.loads(read_lob(c[0]))
            if args.apply:
                store.save(fid, args.year, 0, data, action="start", actor="legacy-import")
            copied += 1
        print(("Copied" if args.apply else "Would copy"), copied, "appraisals; skipped existing:", skipped,
              '; Section B drafts needing review:', needs_b_review)
    finally:
        con.close()


if __name__ == "__main__":
    main()
