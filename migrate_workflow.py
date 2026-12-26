"""Create additive workflow tables. Run without --apply to inspect only."""
import argparse
from pathlib import Path
from backend.database import get_connection

TABLES = {"FPADS_YEARS", "FPADS_APPRAISALS", "FPADS_APPRAISAL_EVENTS", "FPADS_RECOVERY_KEYS"}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    con = get_connection()
    try:
        cur = con.cursor()
        cur.execute("""SELECT TABLE_NAME FROM USER_TABLES WHERE TABLE_NAME IN
            ('FPADS_YEARS','FPADS_APPRAISALS','FPADS_APPRAISAL_EVENTS','FPADS_RECOVERY_KEYS')""")
        existing = {r[0] for r in cur.fetchall()}
        if existing == TABLES:
            print("Workflow tables already exist. Verify their definitions before use.")
            return
        if existing:
            raise SystemExit("Partial migration detected. Ask the DBA to inspect it before continuing.")
        if not args.apply:
            print("Four workflow tables would be created. No changes made.")
            return
        sql = (Path(__file__).parent / "backend" / "workflow_schema.sql").read_text(encoding="utf-8")
        sql = "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--"))
        for statement in sql.split(";"):
            if statement.strip():
                cur.execute(statement)
        con.commit()
        print("Workflow tables created.")
    finally:
        con.close()

if __name__ == "__main__":
    main()
