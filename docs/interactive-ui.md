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
2. The UI launches (either manually or via startup folder).
3. The UI attempts to connect to the service via IPC.
   - If the service is unavailable, it displays an error screen with a Retry button.
4. If connected, the UI requests the current mode status from the service.
5. If the mode is `USER`, it displays a short confirmation and closes.
6. If the mode is `ADMIN_ACTIVE`, it displays the active session details and a Logout button.
7. If no mode is active, it presents the mode selection countdown screen.

## Mode Selection Timeout

If the user does not select a mode within `SMARTLAB_MODE_SELECTION_TIMEOUT`
(default: 15 seconds), the UI automatically selects `USER` mode, notifies the
service, and closes.

## Admin Authentication

When a user selects "Administrator Mode":
1. The UI requests an admin attempt from the service via IPC.
2. The service creates an event ID and returns `ADMIN_PENDING`.
3. The UI shows a warning screen.
4. If the user continues, a login form is displayed.
5. Credentials are submitted to the service via the `SUBMIT_ADMIN_LOGIN` IPC command.
6. The service validates the credentials with the backend.
7. **Security**: The UI deletes the password from its local memory/widgets immediately after the IPC call returns. It is never logged or written to disk.

## Failure Handling

- **UI Crash**: If the UI crashes, the service continues running. The monitoring engine is unaffected. When the UI restarts, it fetches the current state from the service.
- **Service Crash**: If the service crashes, the UI will lose connection and display a "Service Unavailable" error. It does not attempt to bypass security or grant admin access locally.
