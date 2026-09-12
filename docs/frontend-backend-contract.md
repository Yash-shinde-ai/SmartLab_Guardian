# Frontend-Backend API Contract

This document outlines the API endpoints and IPC commands available for the SmartLab Guardian frontend.

## IPC Protocol (PySide6 Local UI -> AgentCore)

Command | Purpose
--- | ---
`GET_STATUS` | Get current workstation status
`GET_MODE` | Get current mode (USER / ADMIN)
`REQUEST_USER_MODE` | Transition to User Mode
`REQUEST_ADMIN_MODE` | Request Admin Mode (creates pending attempt)
`CANCEL_ADMIN_MODE` | Cancel a pending Admin Mode attempt
`SUBMIT_ADMIN_LOGIN` | Submit admin credentials for login
`GET_ADMIN_SESSION` | Get current admin session details
`LOGOUT_ADMIN` | Logout admin session

## Backend API (React Dashboard -> FastAPI)

Prefix: `/api/v1`

### Authentication
* `POST /admin/access-attempt` - Create local access attempt
* `POST /admin/access-attempt/{event_id}/cancel` - Cancel local access attempt
* `POST /auth/admin/login` - Admin login (returns session)
* `POST /auth/admin/logout` - Admin logout
* `GET /admin/super-admin-check` - Super Admin check
* `POST /admin/{admin_id}/labs/{lab_id}` - Assign lab
* `DELETE /admin/{admin_id}/labs/{lab_id}` - Unassign lab

### Monitoring
* `POST /web-activity` - Receive web activity
* `POST /file-activity` - Receive file activity
* `GET /devices/{device_id}/web-activity` - Get device web activity
* `GET /devices/{device_id}/file-activity` - Get device file activity
* `GET /devices/{device_id}/applications` - Get device application activity

### Decision & Schedules & Policies
* `POST /labs/{lab_id}/schedules` - Create schedule
* `GET /labs/{lab_id}/schedules` - List schedules
* `PUT /schedules/{schedule_id}` - Update schedule
* `DELETE /schedules/{schedule_id}` - Delete schedule
* `POST /policies` - Create policy
* `PUT /policies/{policy_id}` - Revise policy
* `GET /policies` - List policies
* `POST /devices/{device_id}/overrides` - Create override
* `GET /devices/{device_id}/overrides` - List overrides
* `DELETE /overrides/{override_id}` - Cancel override
* `POST /decisions` - Record decision
* `GET /devices/{device_id}/state` - Get device state
* `GET /devices/{device_id}/decisions` - List device decisions

### Shutdown
* `POST /shutdown-events` - Record shutdown event
* `GET /devices/{device_id}/shutdown-status` - Get shutdown status
* `POST /devices/{device_id}/shutdown/cancel` - Cancel shutdown
* `GET /devices/{device_id}/shutdown-events` - List shutdown events
