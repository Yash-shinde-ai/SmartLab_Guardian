"""Real-time monitoring WebSocket endpoint with role and laboratory scoping."""

from datetime import datetime, timezone
import json
import logging
import os

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status
from sqlalchemy.orm import Session

from ..core.database import SessionLocal
from ..models.models import AdminAccount, AdminLabAssignment, Device
from ..services.auth import AuthService
from ..services.connection_manager import manager

router = APIRouter()
logger = logging.getLogger("backend.ws")
auth_service = AuthService()


def get_ws_db() -> Session:
    """Helper to acquire SessionLocal compatible with test suite overrides."""
    return SessionLocal()


async def send_status_snapshot(websocket: WebSocket, device_id: str = "PC-01") -> None:
    snap_db = get_ws_db()
    try:
        pc = snap_db.get(Device, device_id)
        if pc:
            now_utc = datetime.now(timezone.utc)
            last_seen = pc.last_seen_at.replace(tzinfo=timezone.utc) if (pc.last_seen_at and pc.last_seen_at.tzinfo is None) else pc.last_seen_at
            timeout = float(os.getenv("SMARTLAB_HEARTBEAT_TIMEOUT", "30.0"))
            is_active = bool(last_seen and (now_utc - last_seen).total_seconds() <= timeout)
            await websocket.send_json({
                "type": "status.snapshot",
                "timestamp": now_utc.isoformat(),
                "device_id": pc.device_id,
                "lab_id": pc.lab_id,
                "data": {
                    "device_id": pc.device_id,
                    "pc_number": pc.pc_number,
                    "device_name": pc.device_name,
                    "lab_name": pc.lab_name,
                    "lab_id": pc.lab_id,
                    "last_seen_at": last_seen.isoformat() if last_seen else None,
                    "state": "ACTIVE" if is_active else "OFFLINE",
                }
            })
    except Exception as exc:
        logger.warning(f"Could not send status snapshot over WebSocket: {exc}")
    finally:
        snap_db.close()


@router.websocket("/api/v1/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    token: str | None = None
    accepted_subprotocol: str | None = None

    raw_protocols = websocket.headers.get("sec-websocket-protocol")
    if raw_protocols:
        for proto in [p.strip() for p in raw_protocols.split(",")]:
            if proto.startswith("bearer."):
                token = proto[7:]
                accepted_subprotocol = proto
                break
            elif proto and not proto.startswith("bearer."):
                token = proto
                accepted_subprotocol = proto
                break

    if not token:
        token = websocket.query_params.get("token")

    if not token:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Missing authentication token")
        return

    db = get_ws_db()
    try:
        session = auth_service.get_session(db, token)
        if session is None:
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Invalid or expired session")
            return

        account = db.get(AdminAccount, session.admin_id)
        if account is None or not account.enabled:
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Account disabled or not found")
            return

        lab_ids: set[str] = set()
        if session.role == "SUPER_ADMIN":
            pass
        elif session.role in {"LAB_ADMIN", "FACULTY"}:
            assignments = db.query(AdminLabAssignment).filter_by(admin_id=session.admin_id, active=True).all()
            lab_ids = {a.lab_id for a in assignments}
        else:
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Insufficient role for live monitoring")
            return
    finally:
        db.close()

    if accepted_subprotocol:
        await websocket.accept(subprotocol=accepted_subprotocol)
    else:
        await websocket.accept()

    await manager.connect(websocket, admin_id=session.admin_id, role=session.role, lab_ids=lab_ids)

    # If client requested initial snapshot in query params, deliver immediately
    if websocket.query_params.get("snapshot", "").lower() in {"1", "true", "yes"}:
        await send_status_snapshot(websocket, "PC-01")

    try:
        while True:
            data = await websocket.receive_text()
            # Handle heartbeat/ping from client
            if data == "ping":
                await websocket.send_text("pong")
            elif data in {"snapshot", "get_snapshot"}:
                await send_status_snapshot(websocket, "PC-01")
    except WebSocketDisconnect:
        await manager.disconnect(websocket)
    except Exception as exc:
        logger.warning(f"WebSocket client disconnected unexpectedly: {exc.__class__.__name__}")
        await manager.disconnect(websocket)
