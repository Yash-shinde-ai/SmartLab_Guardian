"""Real-time monitoring WebSocket endpoint with role and laboratory scoping."""

import asyncio
from datetime import datetime, timezone
import json
import logging
import os

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, status
from sqlalchemy.orm import Session

from ..core.database import SessionLocal
from ..models.models import AdminAccount, AdminLabAssignment, Device, Lab
from ..services.auth import AuthService
from ..services.connection_manager import ClientConnection, _as_utc, manager, revalidate_client_session

router = APIRouter()
logger = logging.getLogger("backend.ws")
auth_service = AuthService()


def get_ws_db() -> Session:
    """Helper to acquire SessionLocal compatible with test suite overrides."""
    return SessionLocal()


def _revalidate_ws_client(client: ClientConnection) -> tuple[bool, str]:
    db = get_ws_db()
    try:
        return revalidate_client_session(db, client)
    finally:
        db.close()


def _resolve_device_lab(db: Session, pc: Device) -> str | None:
    if pc.lab_id:
        return pc.lab_id
    if pc.lab_name:
        lab = db.query(Lab).filter_by(name=pc.lab_name).first()
        if lab is not None:
            return lab.lab_id
        return pc.lab_name
    return None


def _select_authorized_snapshot_device(
    db: Session,
    client: ClientConnection,
    requested_device_id: str | None = None,
) -> tuple[Device | None, str | None]:
    if requested_device_id is not None:
        if requested_device_id == "WEB_DASHBOARD":
            return None, "Requested identifier is not a workstation"
        pc = db.get(Device, requested_device_id)
        if pc is None or pc.decommissioned_at is not None:
            return None, "Device not found"
        target_lab = _resolve_device_lab(db, pc)
        if not client.is_authorized_for_lab(target_lab):
            return None, "Laboratory access denied"
        return pc, None

    # Default snapshot (no explicit device_id requested): return PC-01 only if accessible to caller
    pc01 = db.get(Device, "PC-01")
    if pc01 is not None and pc01.decommissioned_at is None and client.is_authorized_for_lab(_resolve_device_lab(db, pc01)):
        return pc01, None

    query = db.query(Device).filter(
        Device.device_id != "WEB_DASHBOARD",
        Device.decommissioned_at.is_(None),
    )
    if client.role == "SUPER_ADMIN":
        return query.order_by(Device.device_id.asc()).first(), None

    if not client.lab_ids:
        return None, None

    allowed_labs = db.query(Lab).filter(Lab.lab_id.in_(client.lab_ids)).all()
    allowed_names = [lab.name for lab in allowed_labs]
    scoped_query = query.filter(
        (Device.lab_id.in_(client.lab_ids)) | (Device.lab_name.in_(allowed_names))
    )
    return scoped_query.order_by(Device.device_id.asc()).first(), None


async def send_status_snapshot(
    websocket: WebSocket,
    client: ClientConnection,
    requested_device_id: str | None = None,
) -> bool:
    ok, reason = _revalidate_ws_client(client)
    if not ok:
        try:
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason=reason)
        except Exception:
            pass
        return False

    snap_db = get_ws_db()
    try:
        pc, err_detail = _select_authorized_snapshot_device(
            snap_db,
            client,
            requested_device_id=requested_device_id,
        )
        if err_detail == "Laboratory access denied":
            await websocket.send_json({
                "type": "error",
                "code": "FORBIDDEN",
                "detail": err_detail,
            })
            return True
        if pc:
            now_utc = datetime.now(timezone.utc)
            last_seen = _as_utc(pc.last_seen_at)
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
                },
            })
    except Exception as exc:
        logger.warning(f"Could not send status snapshot over WebSocket: {exc}")
    finally:
        snap_db.close()
    return True


def _extract_ws_subprotocol_token(websocket: WebSocket) -> tuple[str | None, str | None]:
    raw_protocols = websocket.headers.get("sec-websocket-protocol")
    if not raw_protocols:
        return None, None
    protocols = [p.strip() for p in raw_protocols.split(",") if p.strip()]
    for proto in protocols:
        if proto.startswith("bearer."):
            token = proto[7:].strip()
            if token:
                return token, proto
    return None, None


@router.websocket("/api/v1/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    if "token" in websocket.query_params:
        await websocket.close(
            code=status.WS_1008_POLICY_VIOLATION,
            reason="Query parameter token authentication is disabled",
        )
        return

    token, accepted_subprotocol = _extract_ws_subprotocol_token(websocket)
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
        if account is None or not account.enabled or account.role != session.role:
            reason = (
                "Account disabled or not found"
                if (account is None or not account.enabled)
                else "Account role changed"
            )
            if session.status == "ACTIVE":
                session.status = "REVOKED"
                session.ended_at = datetime.now(timezone.utc)
                db.commit()
            await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason=reason)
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

        admin_session_id = session.admin_session_id
        admin_id = session.admin_id
        role = session.role
        expires_at = _as_utc(session.expires_at)
    finally:
        db.close()

    if accepted_subprotocol:
        await websocket.accept(subprotocol=accepted_subprotocol)
    else:
        await websocket.accept()

    client = await manager.connect(
        websocket,
        admin_id=admin_id,
        role=role,
        lab_ids=lab_ids,
        admin_session_id=admin_session_id,
        expires_at=expires_at,
    )

    requested_device_id = websocket.query_params.get("device_id") or None
    if websocket.query_params.get("snapshot", "").lower() in {"1", "true", "yes"}:
        if not await send_status_snapshot(websocket, client, requested_device_id=requested_device_id):
            await manager.disconnect(websocket)
            return

    try:
        revalidate_interval = max(0.05, float(os.getenv("SMARTLAB_WS_REVALIDATE_SECONDS", "5.0")))
    except ValueError:
        revalidate_interval = 5.0

    recv_task: asyncio.Task[str] | None = None
    try:
        recv_task = asyncio.create_task(websocket.receive_text())
        while True:
            now_utc = datetime.now(timezone.utc)
            wait_seconds = revalidate_interval
            if client.expires_at is not None:
                remaining = (client.expires_at - now_utc).total_seconds()
                wait_seconds = min(wait_seconds, max(0.02, remaining))

            sleep_task = asyncio.create_task(asyncio.sleep(wait_seconds))
            done, _ = await asyncio.wait({recv_task, sleep_task}, return_when=asyncio.FIRST_COMPLETED)

            if sleep_task in done:
                ok, reason = _revalidate_ws_client(client)
                if not ok:
                    try:
                        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason=reason)
                    except Exception:
                        pass
                    break

            if not sleep_task.done():
                sleep_task.cancel()
                try:
                    await sleep_task
                except asyncio.CancelledError:
                    pass

            if recv_task in done:
                data = recv_task.result()
                recv_task = None

                ok, reason = _revalidate_ws_client(client)
                if not ok:
                    try:
                        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason=reason)
                    except Exception:
                        pass
                    break

                if data == "ping":
                    await websocket.send_text("pong")
                elif data in {"snapshot", "get_snapshot"}:
                    if not await send_status_snapshot(websocket, client, requested_device_id=None):
                        break
                else:
                    try:
                        parsed = json.loads(data)
                    except json.JSONDecodeError:
                        parsed = None
                    if isinstance(parsed, dict) and (parsed.get("type") == "snapshot" or parsed.get("action") == "snapshot"):
                        target_dev = parsed.get("device_id")
                        if not await send_status_snapshot(
                            websocket,
                            client,
                            requested_device_id=str(target_dev) if target_dev else None,
                        ):
                            break

                recv_task = asyncio.create_task(websocket.receive_text())
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.warning(f"WebSocket client disconnected unexpectedly: {exc.__class__.__name__}")
    finally:
        if recv_task is not None and not recv_task.done():
            recv_task.cancel()
            try:
                await recv_task
            except (asyncio.CancelledError, WebSocketDisconnect, Exception):
                pass
        await manager.disconnect(websocket)
