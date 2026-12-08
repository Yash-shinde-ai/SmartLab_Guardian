# Classroom features

## Command Center

Instructors (Faculty and above, only in their own labs) reach seats directly from the dashboard:
- **Message**: a pop-up on the student's screen, with presets such as "Save your work, the class ends in 5 minutes".
- **Lock screens**: locks the Windows session. Students keep their work and sign in again.

Targets are a whole lab or chosen seats. Each command is stored with its sender, picked up by the PC on its next
check-in (about 5 seconds) and confirmed back. The dashboard shows *done / waiting / failed* per batch. Commands
expire after the chosen time, so a PC that was off never acts on an old instruction.

How the agent runs a command depends on where it runs:
- **As a Windows service** (session 0), it cannot touch the user's desktop. It hands the command to the student UI
  over the local IPC pipe; the UI shows the message or locks the screen, then reports the result.
- **In the signed-in session** (dev runner), it acts directly.

## Exam Mode

A Lab Admin switches a lab into Exam Mode and can add exam-only blocked applications and websites. While it is on:
- No PC in the lab can shut down. The server treats the exam as an active class, both in the control snapshot and
  when confirming each shutdown step.
- Exam lists are merged into the lab policy, and enforcement is requested. PCs close blocked apps only where local
  enforcement is enabled; the browser extension blocks the sites.
- Restricted app/site use and second-user sign-ins become **HIGH** alerts marked "During exam".
- The student UI shows an *Exam in progress* banner.
- With webcam vision on, crowded seats and seats left empty become alerts.

## Raise Hand help queue

A student presses **Raise hand** in the SmartLab window and can add a short note. The request:
- appears live in the **Help Queue** (oldest first, with a waiting timer)
- makes the seat glow on the **Lab View**
- shows a count badge in the sidebar

The instructor clicks **On my way** (the student sees it), then **Resolved**. Each PC can have at most one open
request. Requests nobody closes expire after 3 hours. The page also reports average response time.

## Smart Attendance

Upload the class list once per class: Windows user name, then the display name, pasted straight from a spreadsheet.
For any class on any date, attendance is rebuilt from the real `USER_LOGON` / `USER_LOGOFF` events on that lab's PCs:

| Status | Meaning |
| --- | --- |
| Present | Signed in on a lab PC during the class, within the grace period |
| Late | First seen after start plus `SMARTLAB_LATE_GRACE_MINUTES` |
| Absent | On the class list, never signed in during the class |
| Not on the list | Signed in during the class but not on the class list |

`DOMAIN\user`, `user@domain` and `user` count as the same student. Sessions that ended before class do not count,
and PCs in other labs are ignored. The register shows each student's seat. **Export CSV** downloads it, with cells
protected against spreadsheet formula injection. Deleting a class deletes its list.
