# Real-Time WebSocket Architecture

## 1. WebSocket Endpoint
- **Path**: `/api/v1/ws`
- **Protocol**: `ws://` (or `wss://` in production / TLS environments)

## 2. Authentication & Authorization
- **Primary Authentication Method**: `Sec-WebSocket-Protocol` header.
  - Browser clients pass the stored `access_token` as a subprotocol when instantiating the connection:
    ```typescript
    new WebSocket(wsUrl, [token]);
    ```
  - The backend inspects `Sec-WebSocket-Protocol`, validates the session token against active `AdminSession` records via `AuthService`, and completes the handshake by accepting the subprotocol.
- **Fallback Method**: URL query parameter (`/api/v1/ws?token=<access_token>`).
  - Allowed for clients or proxy configurations that cannot supply subprotocols.
  - The full URL with query token is **never** logged to application or access logs.
- **RBAC & Lab Scoping**:
  - `SUPER_ADMIN`: Receives real-time broadcast events across all laboratories.
  - `LAB_ADMIN` / `FACULTY`: Receives real-time broadcast events strictly scoped to their assigned active laboratories (`AdminLabAssignment`).
  - `STUDENT` or unauthenticated connections: Rejected with WebSocket close code `1008 (Policy Violation)`.

## 3. Event Types & Contracts
All messages sent over the WebSocket follow the standard payload structure:

```json
{
  "type": "telemetry.updated",
  "timestamp": "2026-09-14T16:00:00.000000+00:00",
  "device_id": "PC-01",
  "lab_id": "LAB-01",
  "data": { ... }
}
```

### Implemented Event Types
1. `telemetry.updated`: Emitted only after new PC telemetry is authenticated and committed to the database.
   - `data.telemetry`: CPU, RAM, disk utilization percentages, network I/O, uptime.
   - `data.last_seen_at`: ISO timestamp of device check-in.
2. `activity.updated`: Emitted after workstation activity history is committed.
   - `data.activity`: event ID, recorded timestamp, idle seconds.
3. `state.changed`: Emitted when the deterministic decision engine evaluates or transitions workstation state.
   - `data.state`: `ACTIVE`, `IDLE`, `ABSENT`, `OFFLINE`, `PROTECTED`.
   - `data.decision`: `KEEP_ON`, `SHUTDOWN_WARNING`, etc.
4. `device.online`: Emitted when a device registers or checks in.
5. `device.offline`: Emitted when a device state transitions to offline.

## 4. Frontend Reconnection & State Handling
- **React Service & Hook**: `WebSocketService` and `useWebSocket`.
- **Connection States**: `LIVE`, `CONNECTING`, `RECONNECTING`, `OFFLINE`.
- **Backoff Strategy**: Exponential backoff (1s, 2s, 4s, 8s, 16s, max 30s) on disconnect.
- **Reset**: Backoff resets to 1s upon successful connection establishment.
- **Clean Unmount**: Automatically unregisters handlers and closes socket on component unmount without dangling reconnect timers.
- **In-Place Updates**: Dashboard updates only the affected device record in React state upon receiving an event, avoiding full device list refetches.

## 5. Architectural Limitations & Scaling Note
- **In-Process Broadcaster**: The current `ConnectionManager` maintains connection handles in-memory within the running FastAPI worker process.
- **Multi-Worker Deployment**: For multi-process / multi-worker production deployments (e.g., behind Gunicorn/Uvicorn workers or Kubernetes pods), an external pub/sub broker (such as Redis Pub/Sub or RabbitMQ) must be introduced to distribute broadcast events across all worker processes.
