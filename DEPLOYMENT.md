# College deployment checklist

The application remains local by default. The college IT team must provision the HTTPS hostname, proxy, Oracle access, backups and monitoring before faculty use the public address.

## Before rollout

1. Back up Oracle and the private application configuration and registration queue. Test restoring the backup in a separate environment. Keep secrets and faculty data out of source control.
2. Verify the faculty directory in Oracle. Registration approval now requires an existing faculty ID and a matching directory name. HR or the authorized administrator must add new faculty to the official directory first.
3. Review the official IQAC scoring rules and supply the rules for Sections D/E before enabling those sections. They remain unconfigured in `backend/extra_sections.py`.
4. In a test schema, run `python migrate_workflow.py` for preflight. Apply missing migrations only after a backup and DBA review. Check any existing legacy imports using the documented dry run.
5. Run the isolated tests in `tests/` with the project environment. Test a real staging deployment with representative faculty and admin accounts, including a reset, a review and a restore drill.

## HTTPS setup

Use an institution-managed reverse proxy with a valid TLS certificate. Bind Waitress to loopback when the proxy runs on the same host. Block direct external access to the application port. Configure the proxy to **overwrite** incoming `X-Forwarded-For` and `X-Forwarded-Proto` headers, pass the original Host, and redirect HTTP to HTTPS. Do not accept client-supplied forwarded headers. Configure proxy request limits and monitor failed sign-ins.

Set these environment variables in the service configuration. Replace the example hostname and proxy IP with the actual values.

```text
FPADS_PRODUCTION=1
FPADS_HTTPS=1
FPADS_TRUSTED_HOSTS=fpads.example.edu
FPADS_TRUSTED_PROXY=127.0.0.1
FPADS_BIND=127.0.0.1
FPADS_PORT=5002
```

Supply a unique, randomly generated `FLASK_SECRET_KEY` of at least 32 characters, a hashed admin password and private Oracle credentials through the service's secret management. The production checks reject untrusted hosts and non-HTTPS requests. Only the configured proxy IP may supply forwarded protocol and client address information. Start `python serve.py` under the service manager. Do not run `python app.py` in production.

Verify HTTPS, secure cookies, trusted-host rejection, faculty isolation and proxy rate limits from outside the server. Keep the SQLite registration/rate-limit queue private and writable by the service. This queue supports one application host. Multiple hosts require a shared transactional replacement before rollout.

## Operations

Schedule encrypted Oracle and queue backups, restrict access, and regularly test restoration. Monitor service health, database pool errors, disk space and queue failures. Retain audit events according to college policy. Rehearse rollback using the previous code and backups. Existing drafts are preserved by these changes. Older drafts may require saving Section C again with its review confirmation before submission.
