# Architecture

The agent separates identity, configuration, collection, session correlation, and communication. Monitors return metadata events; `BackendClient` owns HTTP delivery and the existing JSONL `EventBuffer` owns bounded offline replay.

Phase 2 adds `WebActivityMonitor` and `FileActivityMonitor` without changing the activity monitor into a keyboard logger. Both event types carry UUID `event_id`, device ID, and client-generated device-session ID.

Phase 3 separates `AgentCore` from lifecycle adapters. The development CLI and optional pywin32 service both call the same core. The mode state machine starts in USER, records an ADMIN_PENDING attempt, and only reaches ADMIN_ACTIVE after backend authorization; monitoring continues in every state.

Phase 3.5 implements a two-process architecture to support Session 0 isolation on Windows:
- **Process A (Service)**: Headless. Runs `AgentCore` and an IPC server (`agent/app/ipc/server.py`).
- **Process B (Interactive UI)**: User session Tkinter application (`agent/ui/app.py`). Acts purely as an IPC client.

The UI is entirely decoupled from the database and monitoring engines. It issues commands to the service via a restricted, whitelisted IPC protocol.