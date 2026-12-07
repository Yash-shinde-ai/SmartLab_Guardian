# Workstation enrollment

The Workstations page creates a device record and a ten-minute, single-use enrollment code. The backend stores only the code's SHA-256 digest. The code is shown once to an authenticated `SUPER_ADMIN` or lab-scoped `LAB_ADMIN`; it is not a device token.

The initial workstation creation, retry, and Agent exchange endpoints require HTTPS except for loopback development. The Agent rejects non-loopback HTTP backend URLs and does not send device credentials over them. For remote deployments, terminate TLS at the trusted ingress/reverse proxy and do not expose the backend over plain HTTP.

The migration `ea81c9d4b620_add_workstation_enrollments.py` adds the enrollment-state table. The workstation CRUD implementation also requires `b7e34a9c1d20_add_workstation_decommissioned_at.py`, which adds hostname/details inventory fields and a nullable soft-decommission timestamp. Apply the required migrations through the approved database process before enabling these features; this repository change does not apply them to any database. Enrollment and device-auth downgrade functions fail closed if enrollment records or credential state would be lost. Prefer a compatible forward application rollback; do not downgrade credential-bearing databases as an ordinary rollback.

## Manage the workstation fleet

Authorized `SUPER_ADMIN` and lab-scoped `LAB_ADMIN` users can create, inspect,
edit the workstation name, hostname/details metadata and lab assignment, connect/retry
enrollment, refresh status, disconnect by revoking credentials, or
decommission a workstation from its action menu. A lab reassignment requires
authorization for both labs and is blocked while enrollment is pending or the
Agent credential is active. After reassignment, update the endpoint's lab
configuration before issuing a new enrollment code. A hostname entered in the
dashboard is inventory metadata only; it does not rename Windows remotely. A
blank hostname is populated from the Agent's reported host name when available.
The device ID is immutable.

Decommissioning revokes the credential and any unused enrollment code, writes
an audit event, and hides the workstation from the active fleet. It is a
soft-decommission: the device row, telemetry, and historical records remain
intact, and the ID cannot be registered again. The current dashboard does not
provide an undecommission/restore operation.

The **Reconnect / check status** action refreshes backend enrollment state. It
cannot remotely start an uninstalled, powered-off, or stopped Windows Agent;
the Agent service must be running on the endpoint. An active but offline Agent
will authenticate and send new heartbeats when its service reconnects. A new
one-time code is issued only when the current enrollment state permits it.

## Enroll a Windows Agent

The dashboard cannot start an Agent on a powered-off or uninstalled PC. The
one-time prerequisite is that the approved Windows deployment process has
installed and started the headless Agent service and made the interactive
SmartLab Guardian app available to the signed-in workstation user. The service
and interactive app must run on the intended PC; the app communicates with the
service over local IPC. Do not copy enrollment codes to another device.

1. In Workstations, locate the existing workstation (for PC-01, do not create a
   duplicate) and select **Activate / Connect**. An authorized admin may also
   add a new workstation using **Add Workstation**. The dashboard checks the
   current status before issuing credentials; a still-valid pending code is
   not reissued.
2. Keep the one-time code in the authorized Workstations dialog. Transfer it
   only to the assigned PC. Do not put it in chat, email, scripts, command-line
   arguments, logs, or shared storage.
3. On the assigned PC, open the installed SmartLab Guardian interactive app
   (for a repository-based installation, double-click
   `scripts\\launch_agent_ui.pyw`) and enter the code in the masked
   **Connect Workstation** field. The workstation's existing
   device ID, PC number, display name, lab assignment, and HTTPS backend
   configuration must match the dashboard registration. Do not add
   administrator credentials to Agent configuration.
4. The local service exchanges the code once, securely stores the device token
   with a restricted Windows ACL, removes the consumed code file, and confirms
   device authentication. The token is never displayed to or returned to the
   dashboard. The workstation's telemetry buffer is retained through
   authentication failures and recovery.
5. In Workstations, verify the enrollment reaches `ACTIVE`, the last contact
   is recent, and new telemetry arrives. `ACTIVE` is not proof of current
   connectivity by itself: check the heartbeat age and telemetry freshness.
   A dashboard test or code exchange alone does not prove that PC-01 is
   connected.

If the code expires or is consumed but the Agent could not save its token, an
authorized administrator can issue a replacement after the current challenge
is no longer valid. Retry invalidates an orphaned token and prior code. A code
is bound to the device ID and laboratory chosen at creation; the exchange
endpoint does not accept a caller-selected lab.

The current repository documents the Windows service and interactive UI as
separate components; it does not provide a one-click Windows installer or
remote service bootstrap. If the service or local app is not already deployed
on PC-01, an authorized technician must complete that one-time installation
and startup through the organization's approved device-management process.

The per-user Windows startup entry launches `scripts\\launch_agent.pyw`. That
launcher starts the headless Agent and the interactive UI; the UI waits for
local IPC to become available and prevents duplicate windows. If the startup
entry is not registered, run `python scripts/manage_startup.py register` from
the repository root for the signed-in workstation user.

If the code expires or is consumed but the Agent could not save its token, an authorized administrator can use **Retry** to issue a fresh code. Retry invalidates an orphaned token and any prior code. A code is bound to the device ID and laboratory chosen at creation; the exchange endpoint does not accept a caller-selected lab.

The enrollment status is independent of the workstation's live operational state. `ACTIVE` confirms an authenticated Agent connection; `last_seen_at` indicates its most recent backend contact. `PENDING` codes expire and become `FAILED`; `ENROLLING` indicates an exchange awaiting authenticated confirmation; revoked device credentials report `REVOKED`.
