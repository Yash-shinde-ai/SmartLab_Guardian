# Interactive UI

The Interactive UI (Process B) provides the user-facing mode selection screen
for SmartLab Guardian. It runs in the normal Windows user session and
communicates with the headless Windows Service (Process A) via a local IPC
connection.

## Architecture

- **Framework**: `tkinter`
- **Location**: `agent/ui/`
- **Entry point**: `python -m agent.ui`

The UI acts purely as an IPC client. It holds no state, does not connect to
the PostgreSQL database, and does not retain credentials.

## Startup Flow

1. The user logs into Windows.
2. The per-user startup entry runs `scripts/launch_agent.pyw`, which starts the
   headless Agent and launches `scripts/launch_agent_ui.pyw`.
3. The UI uses a per-session mutex to prevent duplicate windows. Closing the UI
   does not stop the separate headless Agent.
4. The UI attempts to connect to the Agent service via IPC.
   - If unavailable, it displays a service-unavailable screen and retries
     automatically every two seconds; Retry is also available.
5. If connected, the UI requests the current mode and enrollment status.
6. If the workstation is not enrolled, it displays a masked one-time enrollment
   code field and Connect Workstation action alongside the mode choices.
7. If the Agent reports an enrolled credential with a transient backend failure,
   the UI shows the unavailable state without requesting another enrollment code.
8. Otherwise, it presents the mode selection countdown screen, which defaults to User/Student mode.
9. Selecting Administrator Mode opens the configured dashboard `/login` page in the
   system browser and closes only the interactive UI. The headless Agent continues
   running, and the workstation remains in Student mode.
10. Administrator credentials are entered only in the browser and validated by the
    backend's normal login endpoint. The desktop UI does not create an access attempt
    or send credentials over IPC during handoff.

The login page is configured with `SMARTLAB_DASHBOARD_LOGIN_URL` (default:
`http://localhost:5173/login` for local development). Production deployments must
set this to their HTTPS dashboard `/login` URL. Credentials, query strings, and
fragments are rejected.

UI process creation and Tk initialization failures are written to
`%LOCALAPPDATA%\SmartLabGuardian\logs\ui-startup.log`.

## Agent Delivery Diagnostics

Failed Agent HTTP requests are recorded in `delivery-diagnostics.jsonl` beside
the configured `SMARTLAB_BUFFER_PATH` (default: `agent/data/events.jsonl`).
The log rotates at 1 MB and retains two backups. It contains only the UTC
timestamp, method, normalized endpoint, HTTP status, sanitized error category,
and a validated request/correlation ID when supplied. Request headers, tokens,
response bodies, and event payloads are not logged.

## Mode Selection Timeout

If the user does not select a mode within `SMARTLAB_MODE_SELECTION_TIMEOUT`
(default: 15 seconds), the UI automatically selects `USER` mode. Selecting
Administrator Mode is not authentication and does not change the Agent mode.

## Admin Authentication

The browser performs the normal server-side administrator login. Protected
dashboard routes remain guarded by the dashboard session and backend Bearer-token
authorization. No token, session ID, password, or enrollment code is included in
the handoff URL or browser launch arguments.

The IPC protocol does not accept administrator credentials. If an already-active
native administrator session exists in memory, its token is kept in AgentCore
memory only and logout uses the backend's Bearer-token contract. Logout failures
are surfaced, and expired sessions transition out of `ADMIN_ACTIVE`. The startup
UI no longer provides a native administrator login or dashboard.

## Failure Handling

- If the default browser cannot be opened, the UI shows an error and leaves Student
  Mode and retry choices available. Repeated clicks do not launch multiple browsers.
- **UI Crash**: If the UI crashes, the service continues running. The monitoring engine is unaffected. When the UI restarts, it fetches the current state from the service.
- **Service Crash**: If the service crashes, the UI will lose connection and display a "Service Unavailable" error. It does not attempt to bypass security or grant admin access locally.
