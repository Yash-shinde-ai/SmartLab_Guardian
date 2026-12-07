# PostgreSQL Backup and Restore

## Purpose and safety

This runbook describes taking a custom-format PostgreSQL backup and validating it
by restoring into the disposable database `smartlab_restore_test`. Never use the
scratch restore steps against `smartlab_guardian_audit` or another non-disposable
database. Do not run Alembic migrations during a backup validation restore.

Use PostgreSQL 16 client tools. Set connection parameters in the process environment
and keep the password in the Windows PostgreSQL password file
(`%APPDATA%\postgresql\pgpass.conf`, selected with `PGPASSFILE`) or another approved
secret provider. Do not put credentials in command arguments, scripts, or this
document. Protect the password file and backup directory with restrictive ACLs.

```powershell
$env:PGHOST = '<PostgreSQL host>'
$env:PGPORT = '5432'
$env:PGUSER = '<approved database role>'
$env:PGPASSFILE = "$env:APPDATA\postgresql\pgpass.conf"
```

Confirm these settings target the intended PostgreSQL server before continuing.

## Take a backup

Custom format supports `pg_restore` inspection and selective restore. This example
uses a timestamped filename; ensure the destination directory is access-controlled.

```powershell
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$backup = ".\backups\smartlab_guardian_audit-$stamp.dump"
pg_dump --format=custom --file="$backup" --dbname=smartlab_guardian_audit
if ($LASTEXITCODE -ne 0) { throw 'pg_dump failed' }
Get-FileHash -LiteralPath $backup -Algorithm SHA256
```

For a backup taken after migration `b7e34a9c1d20`, use a filename that identifies
that schema revision, for example:

```powershell
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$backup = ".\backups\smartlab_guardian_audit-post-b7e34a9c1d20-$stamp.dump"
pg_dump --format=custom --file="$backup" --dbname=smartlab_guardian_audit
if ($LASTEXITCODE -ne 0) { throw 'pg_dump failed' }
Get-FileHash -LiteralPath $backup -Algorithm SHA256
```

The post-migration command is a procedure example; this runbook task did not take
that backup. Store the hash separately from the backup and periodically verify it.

## Restore to a disposable database

Use a unique, approved scratch database name. This runbook is scoped to the exact
name `smartlab_restore_test`; if it already exists, stop and establish its ownership
and contents before proceeding. Never add `--create` or `--clean` to this restore.

```powershell
$backup = '.\backups\<verified-backup-file>.dump'
pg_restore --list $backup
if ($LASTEXITCODE -ne 0) { throw 'pg_restore archive inspection failed' }

psql -X -w --dbname=postgres --tuples-only --no-align `
  --command="SELECT EXISTS (SELECT 1 FROM pg_database WHERE datname='smartlab_restore_test');"
# Stop if this returns true unless the existing database is known to be your own
# empty prior test database and has been explicitly checked.

createdb -w --maintenance-db=postgres smartlab_restore_test
if ($LASTEXITCODE -ne 0) { throw 'scratch database creation failed' }

pg_restore --verbose --exit-on-error --no-owner --no-privileges `
  --dbname=smartlab_restore_test $backup
if ($LASTEXITCODE -ne 0) { throw 'scratch restore failed' }
```

`--no-owner --no-privileges` makes the restored objects owned by the current
restore role and avoids applying source role grants to a disposable database.
Use ownership/privilege restoration only when specifically required and approved.

## Verification checklist

Run verification queries on the scratch database. Keep them read-only:

```powershell
psql -X -w --dbname=smartlab_restore_test --command="BEGIN TRANSACTION READ ONLY; SELECT version_num FROM public.alembic_version; COMMIT;"
```

Check and record:

- The expected Alembic revision for the selected backup.
- Every table in `public` and its row count.
- Expected device/lab, enrollment status, and administrator-account count. Do not
  select or print password hashes or enrollment-code hashes.
- Expected schema fields and indexes for that backup revision.
- Counts of restored tables, indexes, constraints, and sequences against
  `pg_restore --list`. Constraint-backed indexes may be created from constraints
  and therefore are not all separate `INDEX` entries in the archive list.
- A small read-only join across device, telemetry, and enrollment tables.

If comparing with a live database, connect specifically to the intended live
database and start the transaction with `BEGIN TRANSACTION READ ONLY;` (or
`BEGIN; SET TRANSACTION READ ONLY;`). Do not run restore, DDL, or migration
commands on that connection.

## Cleanup

Before dropping the scratch database, connect to it and verify its current database
name is exactly `smartlab_restore_test`:

```powershell
psql -X -w --dbname=smartlab_restore_test --tuples-only --no-align `
  --command='SELECT current_database();'
# Continue only if the result is exactly: smartlab_restore_test

dropdb -w --maintenance-db=postgres smartlab_restore_test
if ($LASTEXITCODE -ne 0) { throw 'scratch database cleanup failed' }
psql -X -w --dbname=postgres --tuples-only --no-align `
  --command="SELECT EXISTS (SELECT 1 FROM pg_database WHERE datname='smartlab_restore_test');"
# Confirm the result is false.
```

Never substitute a live database name in the creation, restore, or cleanup
commands. Preserve the source backup and verify its SHA-256 again after testing.

## Known limits

- PostgreSQL custom format compresses the archive but does **not** encrypt it.
- Backups and restores are currently manual; this repository has no verified
  automated backup, retention, or rotation process.
- A successful restore test verifies the tested archive and procedure, not
  disaster-recovery readiness, point-in-time recovery, or the ability to restore
  every production dependency.
- Keep backups in an access-controlled location and define an approved encryption,
  off-host copy, retention, and full-restore schedule before production use.
