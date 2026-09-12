# Frontend-Backend Gaps

The following endpoints are required by the React Dashboard but are missing from the current backend implementation.

| Endpoint | Purpose | Request | Response | Required Role | Current Backend Status |
| --- | --- | --- | --- | --- | --- |
| `GET /labs` | List all laboratories (filtered by admin assignment) | None | List of Labs | All Admins | Missing |
| `GET /labs/{lab_id}` | Get lab details and stats | None | Lab Details | Assigned Admin | Missing |
| `GET /labs/{lab_id}/devices` | List PCs in a lab | None | List of Devices | Assigned Admin | Missing |
| `GET /dashboard/stats` | Overview statistics (Total Labs, PCs, Online, Offline, etc) | None | Stats Object | All Admins | Missing |
| `GET /devices` | List all devices (filtered by admin assignment) | None | List of Devices | All Admins | Missing |
| `GET /devices/{device_id}` | Get specific device details | None | Device details | Assigned Admin | Missing |
| `GET /notifications` | List notifications (Admin access attempts, alerts) | None | List of Notifications | Assigned Admin | Missing |
| `GET /audit-logs` | List audit logs (Logins, policy changes, etc) | None | List of Logs | All Admins | Missing |
| `GET /ml/status` | Get ML model status / version | None | ML Status | All Admins | Missing |
| `GET /devices/{device_id}/ml-prediction` | Get current ML prediction | None | ML Prediction | Assigned Admin | Missing |
