# Windows Service

SmartLab Guardian runs as a Windows Service (Process A) and a separate
interactive UI (Process B).  This document covers the service.

## Session 0 Isolation

Windows services run in **Session 0** — a non-interactive desktop that is
isolated from the regular user desktop (Session 1+).  Session 0 services
cannot create visible windows, use Tkinter, or otherwise interact with the
screen.  All UI for SmartLab Guardian is handled by **Process B**
(`agent/ui/`), which runs in the user session.

## Service Responsibilities

* AgentCore lifecycle (start, monitor, stop)
* Device identity
* Monitoring engine (telemetry, applications, file activity, web activity)
* Backend communication and event buffering
* Device sessions and policy state
* IPC server — accepts connections from the UI process

The service does **not** create any desktop windows, Tkinter instances, or
display dialogs.

## Installation

Run from an **elevated** PowerShell prompt in the project root:

```powershell
pip install -r agent\requirements-windows.txt
.\scripts\service_install.ps1
.\scripts\service_start.ps1
.\scripts\service_status.ps1
```

## Service Management Commands

| Script                              | Equivalent `python` command              |
|-------------------------------------|------------------------------------------|
| `.\scripts\service_install.ps1`     | `python -m agent.service install`        |
| `.\scripts\service_start.ps1`       | `python -m agent.service start`          |
| `.\scripts\service_stop.ps1`        | `python -m agent.service stop`           |
| `.\scripts\service_status.ps1`      | `python -m agent.service status`         |
| `.\scripts\service_uninstall.ps1`   | `python -m agent.service remove`         |

## Development Mode

Run the same AgentCore in the foreground (no service installation):

```powershell
python -m agent.app.main --dev
```

This starts the IPC server so you can connect the interactive UI separately:

```powershell
python -m agent.ui
```

The monitoring logic is **identical** between development and service modes.
Only the lifecycle wrapper differs.

## Startup Sequence

```
Windows boots
└─ SmartLab Guardian Service starts (Session 0)
   ├─ AgentConfig loaded from environment
   ├─ DeviceIdentity resolved
   ├─ BackendClient initialised
   ├─ Monitoring started (telemetry, apps, files, web)
   └─ IPCServer started (named pipe or socket fallback)

User logs in (Session 1)
└─ SmartLab Guardian UI started (auto-run or manual)
   ├─ Connects to IPCServer via named pipe
   ├─ Calls GET_STATUS to learn current mode
   └─ Displays mode selection screen
```

## Service Account

Configure the service to run under a **least-privilege** account:

* Grant the account read access to the deployment directory.
* Grant write access only to the log and buffer directories.
* Do **not** run the service as `LocalSystem` in production.

Protect the deployment directory with Windows ACLs so students cannot
modify the service executable, configuration, or startup policy.

## Environment Configuration

Place a `.env` file (or set system environment variables) before installing:

| Variable                          | Description                       | Default          |
|-----------------------------------|-----------------------------------|------------------|
| `SMARTLAB_DEVICE_ID`              | Unique device identifier          | `PC-01`          |
| `SMARTLAB_BACKEND_URL`            | Backend API root URL              | `http://localhost:8000` |
| `SMARTLAB_DASHBOARD_LOGIN_URL`    | Administrator dashboard login URL  | `http://localhost:5173/login` |
| `SMARTLAB_MODE_SELECTION_TIMEOUT` | UI auto-selection timeout (s)     | `15`             |
| `SMARTLAB_TELEMETRY_INTERVAL`     | Monitoring loop interval (s)      | `5`              |
| `SMARTLAB_LOG_LEVEL`              | Logging verbosity                 | `INFO`           |

Activity timestamps sent by the Agent are Unix epoch seconds (UTC instants).
The backend's shared freshness window is 120 seconds, or 24 times the default
5-second monitoring interval; it also allows up to 300 seconds of future clock
skew. Buffered activity is sent with `replayed: true` and remains historical,
not live state. The API remains compatible with older Agents that omit this
optional field.

Set `SMARTLAB_DASHBOARD_LOGIN_URL` to the deployment's HTTPS dashboard `/login`
page. The default is for local development only; user information, query strings,
and fragments are not accepted in this URL.

## Limitations

* Only one interactive Windows session is supported (no terminal server /
  multi-user).  See `docs/architecture.md` for context.
* Runtime installation and reboot behaviour are not claimed as tested in
  the development environment.
* `pywin32` must be installed before the service can be registered.