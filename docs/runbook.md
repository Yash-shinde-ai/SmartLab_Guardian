# Operations runbook

## Daily (2 minutes)

1. **System Health** page: API and database healthy, and live updates connected.
2. **Dashboard**: the expected number of PCs online. The *Offline* tab lists PCs that stopped reporting.
3. Webhook channel: there should be no unexplained HIGH alerts or backup failures.

## Weekly

- Look for a new `.sgbak` in the backup folder, and run `python scripts/backup.py verify <newest file> --env-file deploy/backend.env`.
- **Security Events**: filter by HIGH. Repeated second-user sign-ins on one PC usually mean a shared or leaked account.
- **Enroll Workstations**: the *Shared token* count should be 0. Enroll those PCs so each has its own credential.

## Each term

- **Restore drill** on a spare machine:
  1. Copy the newest backup.
  2. Run `python scripts/backup.py restore <file> --force` with that machine's database URL.
  3. Run `alembic upgrade head`, start the API and sign in.
- Review the users, their roles and lab assignments.
- Rotate credentials for PCs that were repaired or reimaged.

## Common tasks

| Situation | What to do |
| --- | --- |
| PC replaced or reimaged | Rotate its credential in **Enroll Workstations**, then reinstall the agent with the new config |
| PC removed from the lab | **Decommission** it, then run `scripts\uninstall-agent.ps1` on it |
| Credential leaked | Rotate it. The old credential stops working immediately |
| Exam day | Start **Exam Mode** with exam app and site lists. Optionally turn on webcam vision for the lab after informing students. End the exam afterwards |
| A PC must stay on overnight | **Overrides**: keep it on for a set time |
| Restore after data loss | Stop the API, `python scripts/backup.py restore <file> --force`, `alembic upgrade head`, start the API |
| API will not start in production | Read the console or log: the startup check lists every unsafe setting by name |

## Incident: suspected tampering or misuse

1. Open **Security Events** and filter by the PC. Note the Windows user, times and actions.
2. Lock the screen from the **Command Center** if needed.
3. Rotate the PC's credential if the agent configuration may have been exposed.
4. Export the event history (Reports) for the record.
