# SmartLab Guardian

SmartLab Guardian manages a real computer lab from one dashboard. A Windows agent on every lab PC reports live
telemetry and sign-ins. A FastAPI backend applies lab policy. A React dashboard shows every seat in real time and
lets instructors act on them. There is no demo data: everything on screen comes from enrolled PCs.

## What it does

| Area | Features |
| --- | --- |
| Monitoring | Live dashboard (2-second WebSocket updates), lab seat map, workstation table, student activity, Gemini lab summaries |
| Classroom | **Command Center** (message or lock any seats or a whole lab, with delivery confirmation), **Exam Mode** (blocks shutdown, enforces exam app/site lists, escalates violations), **Raise Hand help queue**, **Smart Attendance** from real Windows sign-ins, **Webcam Vision** (privacy-safe seat presence, model plug-in) |
| Security | Windows sign-in/out, second-user and lock detection, restricted apps and websites (report or enforce), security event history, alert banner, notifications, audit log |
| Control | Class timetables, versioned lab policies, safe idle shutdown with warning and countdown (off by default), keep-on overrides |
| Administration | Role-based access (Super Admin, Lab Admin, Faculty) scoped per lab, per-PC enrollment with hashed credentials, AI Lab Copilot (Ctrl+J), command palette (Ctrl+K) |
| Operations | Encrypted backups and restore, retention roll-up, rotating logs, webhook alerts, production configuration checks, HTTPS, Docker/systemd/Windows auto-start |

## Run locally on Windows

Use Python 3.11 or later and Node.js 22 or later. From the repository root in PowerShell:

    py -3 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt -r agent/requirements.txt
    npm.cmd --prefix dashboard ci
    if (-not (Test-Path .env)) { Copy-Item .env.example .env }
    .\.venv\Scripts\python.exe -m alembic upgrade head
    .\.venv\Scripts\python.exe -m scripts.create_local_admin

Start each part in its own window:

    .\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --env-file .env
    npm.cmd --prefix dashboard run dev -- --host 127.0.0.1 --port 5173 --strictPort

If port 8000 is taken, run the backend on another port and start the dashboard with
`$env:SMARTLAB_API_URL = 'http://127.0.0.1:8010'` first.

Open http://127.0.0.1:5173 and sign in. To add a PC, open **Enroll Workstations**, enroll it, and save the shown
configuration as `agent.env`. Then either install the agent with `scripts\install-agent.ps1` (see
[deployment](docs/deployment.md)), or try it in the foreground:

    Get-Content agent.env | ForEach-Object { $k, $v = $_ -split '=', 2; Set-Item "env:$k" $v }
    .\.venv\Scripts\python.exe -m agent.app.main --dev

Shutdown execution and app enforcement stay disabled unless you explicitly switch them on.

## Documentation

- [Deployment (tasks 34-43)](docs/deployment.md): server, HTTPS, agent installer, secrets, backups, monitoring
- [Operations runbook](docs/runbook.md): daily checks, restore, credential rotation, incidents
- [Classroom features](docs/classroom.md): Command Center, Exam Mode, Raise Hand, Smart Attendance
- [Webcam vision](docs/vision.md): privacy model and how to plug in a deep-learning model
- [Architecture](docs/architecture.md), [security](docs/security.md), [safe shutdown](docs/safe-shutdown.md), [RBAC](docs/admin-rbac.md)

## Smart Lab Intelligence

Put a Gemini API key in `GEMINI_API_KEY` in `.env` and restart the backend (`GEMINI_MODEL` overrides the default).
Gemini receives only aggregate CPU, memory and disk figures for the labs the signed-in account can access. Without a
key, Lab Copilot still answers with its built-in assistant.

## Tests

    .\.venv\Scripts\python.exe -m pytest backend/tests agent/tests
    npm.cmd --prefix dashboard test
    npm.cmd --prefix dashboard run build
