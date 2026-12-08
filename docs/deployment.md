# Deployment

This guide takes SmartLab Guardian from a laptop to a real lab: one server (Windows or Linux) and the agent on every
lab PC. Each section maps to a task in the project plan.

## 1. Secrets and production settings (task 37)

    python scripts/generate_secrets.py --origin https://smartlab.college.edu --out deploy/backend.env

This writes `SMARTLAB_ENV=production`, a backup encryption key and browser-extension tokens. It never overwrites an
existing file. Keep the file readable only by administrators, and store a copy of `SMARTLAB_BACKUP_KEY` away from
the backups: without it, backups cannot be read.

With `SMARTLAB_ENV=production`, the API refuses to start when settings are unsafe and lists the problems. It checks for:
- dashboard origins that are not HTTPS
- short or reused tokens
- invalid token JSON
- a backup folder without a key
- a webhook that is not HTTPS

Workstation credentials are not in this file. Each PC gets its own through **Enroll Workstations**.

## 2. Server: run the API automatically (tasks 34, 35)

The API also serves the built dashboard (`dashboard/dist`, overridable with `SMARTLAB_DASHBOARD_DIR`), so one address
covers both. Client-side routes fall back to `index.html`, and `/api/*` is never shadowed.

**Windows server** (elevated PowerShell):

    .\scripts\install-backend.ps1 -EnvFile deploy\backend.env -Port 8000

This script:
1. Builds the dashboard.
2. Runs migrations.
3. Registers the "SmartLab Guardian Backend" task, which starts at boot as SYSTEM and restarts on failure.
4. Locks the env file down to SYSTEM and Administrators.

**Linux server**: copy the project to `/opt/smartlab-guardian`, create `.venv`, build the dashboard, then install
`deploy/smartlab-backend.service` with systemd. Migrations run before every start.

**Docker** (PostgreSQL + API + Caddy with automatic HTTPS):

    POSTGRES_PASSWORD=... SMARTLAB_DOMAIN=smartlab.college.edu docker compose -f deploy/docker-compose.yml up -d --build

## 3. HTTPS (task 38)

Use one of these:
- **Caddy** (recommended): `deploy/Caddyfile`. With a public domain it obtains a certificate automatically. For a
  campus-only name, enable `tls internal` and trust Caddy's root certificate on lab PCs.
- **uvicorn TLS**: pass `-CertFile` and `-KeyFile` to `install-backend.ps1`.

Agents refuse to send credentials over plain HTTP except to localhost. For a private CA, give the agent the
certificate with `SMARTLAB_CA_BUNDLE`; the installer's `-CaBundle` option copies it into place.

The API adds `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy` and, behind HTTPS, HSTS headers.

## 4. Lab PCs: enroll and install the agent (tasks 36, 42)

1. In the dashboard open **Enroll Workstations**, choose the lab, and enter the device ID (for example `LAB1-PC07`),
   seat number and computer name.
2. Copy the configuration shown. It contains a one-time credential; only its SHA-256 hash is stored.
3. On the PC, save it as `agent.env` and run in an elevated PowerShell:

       .\scripts\install-agent.ps1 -ConfigFile .\agent.env -BackendUrl https://smartlab.college.edu

The installer:
- copies the agent to `C:\Program Files\SmartLabGuardian` with its own Python environment
- writes the configuration to `C:\ProgramData\SmartLabGuardian\agent.env`, readable only by SYSTEM and Administrators
- installs the auto-restarting `SmartLabGuardian` service
- starts the student UI at every sign-in (raise hand, instructor messages, exam banner, camera notice)

Delete the original `agent.env` afterwards.

Safety switches stay off unless given: `-EnableShutdown`, `-EnableEnforcement` (close restricted apps) and
`-EnableVision` (installs OpenCV and allows the webcam).

Managing enrolled PCs:
- **Rotate** issues a new credential; the old one stops working at once.
- **Decommission** refuses the PC permanently and removes it from live views.
- An enrolled PC keeps the lab and seat the administrator assigned, whatever its local config says.
- `scripts\uninstall-agent.ps1` removes the agent from a PC.

## 5. Browser extension policy

To force-install the extension and stop students bypassing it, use Group Policy or the registry for Chrome and Edge:
- `ExtensionInstallForcelist`: the extension ID with your update URL
- `IncognitoModeAvailability = 1` (Chrome) or `InPrivateModeAvailability = 1` (Edge)
- `DeveloperToolsAvailability = 2` on student accounts

Give each PC's extension a browser token from `SMARTLAB_BROWSER_TOKENS`.

## 6. Backups and restore (tasks 39, 40)

Scheduled backups run inside the API when `SMARTLAB_BACKUP_DIR` and `SMARTLAB_BACKUP_KEY` are set:
- every `SMARTLAB_BACKUP_INTERVAL_HOURS` (default 24)
- keeping the newest `SMARTLAB_BACKUP_KEEP` (default 30)

Backups are encrypted and authenticated with Fernet (AES-128-CBC plus HMAC-SHA256) and carry a SHA-256 checksum.
SQLite is copied with the online backup API; PostgreSQL uses `pg_dump`.

    python scripts/backup.py create  --env-file deploy/backend.env
    python scripts/backup.py verify  backups/smartlab-20261208-020000.sgbak --env-file deploy/backend.env
    python scripts/backup.py restore backups/smartlab-20261208-020000.sgbak --env-file deploy/backend.env --force

Stop the API before restoring. A SQLite restore keeps the previous database as `<name>.before-restore` and checks
integrity before swapping. Practise a restore every term on a spare machine (see the [runbook](runbook.md)).

## 7. Logs, alerts and data retention (task 41)

- Logs go to `SMARTLAB_LOG_DIR/backend.log` (10 MB x 10 rotating files) and the console.
- `SMARTLAB_ALERT_WEBHOOK_URL` (Slack, Teams, Discord or any JSON endpoint) receives HIGH security alerts, server
  errors and failed backups, with a 5-minute cooldown per alert type.
- Every 15 minutes, raw telemetry and activity older than `SMARTLAB_RAW_RETENTION_DAYS` (default 14) are rolled into
  hourly usage rows and deleted. Expired instructor commands and forgotten help requests are closed in the same pass.

## Settings reference

| Variable | Default | Purpose |
| --- | --- | --- |
| `SMARTLAB_LATE_GRACE_MINUTES` | 10 | Attendance: later than this after class start counts as late |
| `SMARTLAB_EXAM_ABSENCE_SECONDS` | 120 | Webcam: empty seat during an exam raises an alert after this |
| `SMARTLAB_AFTER_HOURS_ALERTS` | 0 | Webcam: alert when someone is at a PC outside class hours |
| `SMARTLAB_MAINTENANCE_MINUTES` | 15 | Upkeep interval (set `SMARTLAB_MAINTENANCE_ENABLED=0` to disable) |
