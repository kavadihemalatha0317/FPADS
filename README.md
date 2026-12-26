# FPADS year-wise workflow

See `DEPLOYMENT.md` for the college HTTPS rollout checklist and directory verification requirements. Production mode is opt-in and requires an institution-managed proxy.

## Included

Faculty registration and admin approval, password recovery keys, year-specific
drafts, Sections A/B/C and qualifications, final submission, review and change
requests, CSV summary reports, CSRF protection, attempt limits, and audit events.
Existing Oracle tables and the local registration queue are retained.
Sections D/E are extension points in backend/extra_sections.py. Their rules
must be supplied by the college before they can be enabled.

## Before deployment

1. Back up the application, configuration, Oracle database and local request
   queue. The included migration only creates four new tables. Oracle DDL commits
   implicitly. Have a DBA review and run it in a test schema first.
2. Keep the existing backend/.env private. Configure FLASK_SECRET_KEY, Oracle
   connection settings, FPADS_ADMIN_ID and preferably FPADS_ADMIN_PASSWORD_HASH.
   Use a strong unique admin password. Do not commit secrets or SQLite files.
3. Install requirements in a virtual environment. Oracle thick mode still uses
   the client configuration in backend/database.py. Verify it on the server.
4. Run \`python migrate_workflow.py\` for preflight, then
   \`python migrate_workflow.py --apply\` after backup and approval. A partial
   migration stops subsequent runs for DBA inspection.
5. Start locally with \`python app.py\` and open http://127.0.0.1:5002.
   Sign in as admin, open Years and Reviews, and create the correct academic year.
6. To copy legacy records into that year, run
   \`python import_legacy.py --year 2026-27\` for a dry run. Use the actual year
   agreed by the college. Then run the same command with \`--apply\` if appropriate.
   Existing year records are skipped. Legacy tables are never modified by import.
   Import before faculty start drafts for that year. The import is per faculty,
   so an interrupted run can be resumed.

## Production

Run \`python serve.py\` behind an institution-managed HTTPS reverse proxy. Set
FPADS_HTTPS=1 when HTTPS is correctly configured. The default bind is loopback.
Configure an appropriate trusted proxy and rate limiting at the proxy. Do not
trust arbitrary forwarded IP headers. The local SQLite request/rate-limit store
requires a private writable directory and a single application host. For
multiple hosts, move it to a shared transactional service before rollout.
Restrict access to configuration, database backups and the request store.
Arrange scheduled Oracle backups, restore drills, monitoring and load tests.
The built-in Flask server is for local development only.

Review the scoring formulas against the official IQAC rubric before use.
The current Section B cap is 150 and Section C uses the existing project rules.
Recovery keys are displayed once after sign-in. Faculty should store them
privately. Lost keys require verified administrator assistance.

## Workflow

Faculty sign in, select an open year, save each section, and submit the summary.
Admins begin review, approve, or request changes with a note. Approved
appraisals are locked. Reopen a closed year before faculty edit it. Concurrent
edits are rejected if the version has changed. A recovery key is consumed
after use and must be regenerated.

## Rollback

Stop the app and restore the previous source and configuration if necessary.
The new tables are additive. Preserve them and their data for the DBA to review.
Do not drop tables containing submissions. The old application does not read
year-specific drafts. Use the database backup and DBA procedures for restoration.
