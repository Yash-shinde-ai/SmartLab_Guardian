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

The current head includes structured `maintenance_records` and
`maintenance_audit_events` tables. Maintenance history is ordered by
`maintenance_date DESC`, then `created_at DESC`, then `record_id DESC`.

To preserve existing SQLite data, first run Alembic against the empty target,
then validate and copy the backup with the controlled transfer utility:

```powershell
python scripts\migrate_sqlite_to_postgres.py .\smartlab.db.backup_YYYYMMDD_HHMMSS --dry-run
python scripts\migrate_sqlite_to_postgres.py .\smartlab.db.backup_YYYYMMDD_HHMMSS
```

The utility refuses missing target tables and conflicting primary keys, and its
single target transaction rolls back on failure.

Migration `002_activity_monitoring` adds `web_activity`, `file_activity`, and `application_usage.application_name`. New activity tables have unique event IDs and foreign keys to both `devices` and `device_sessions`.

Use `SMARTLAB_DATABASE_URL` for both the application and Alembic. Run `py -3 -m alembic -c alembic.ini upgrade head` before startup; application import never creates tables.