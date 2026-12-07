# Database

PostgreSQL is the primary application database. Set `SMARTLAB_DATABASE_URL` to a
`postgresql+psycopg` URL for `smartlab_guardian_audit` before starting the
backend or running Alembic. Credentials must remain in the process environment.

SQLite is supported only when `SMARTLAB_ALLOW_SQLITE=true` is explicitly set for
local development or tests; there is no production fallback.

Run migrations with:

```powershell
python -m alembic -c alembic.ini upgrade head
```

The current head revision is `b7e34a9c1d20` (following `001_initial` through `ea81c9d4b620`, including `maintenance_records`, `maintenance_audit_events`, `alerts`, durable `is_fresh`, `auth_failure_records` / `client_identity`, hashed `device_token_hash`, `workstation_enrollments`, and workstation inventory/decommission fields). Maintenance history is ordered by `maintenance_date DESC`, then `created_at DESC`, then `record_id DESC`.

To preserve existing SQLite data (either at head `b7e34a9c1d20` or the legacy archived `167392cf5922` backup revision), first run Alembic against the empty target (`upgrade head`), then validate and copy the backup with the controlled transfer utility:

```powershell
python scripts\migrate_sqlite_to_postgres.py .\smartlab.db.backup_YYYYMMDD_HHMMSS --dry-run
python scripts\migrate_sqlite_to_postgres.py .\smartlab.db.backup_YYYYMMDD_HHMMSS --execute
```

The utility refuses missing target tables and conflicting primary keys, and its
single target transaction rolls back on failure.

Migration `002_activity_monitoring` adds `web_activity`, `file_activity`, and `application_usage.application_name`. New activity tables have unique event IDs and foreign keys to both `devices` and `device_sessions`.

Use `SMARTLAB_DATABASE_URL` for both the application and Alembic. Run `py -3 -m alembic -c alembic.ini upgrade head` before startup; application import never creates tables.