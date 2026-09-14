import logging
from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect, status
from sqlalchemy import select

from ..core.database import SessionLocal
from ..models.models import AdminAccount, AdminLabAssignment
from ..services.auth import AuthService
from ..services.connection_manager import manager

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1")
auth_service = AuthService()


@router.websocket("/ws")
async def websocket_endpoint(
    websocket: WebSocket,
    token: str | None = Query(default=None),
) -> None:
    accepted_subprotocol: str | None = None

    # Prefer Sec-WebSocket-Protocol for credential transmission
    proto_header = websocket.headers.get("sec-websocket-protocol")
    if proto_header:
        protocols = [p.strip() for p in proto_header.split(",") if p.strip()]
        # Check if any protocol element is a valid session token
        for proto in protocols:
            candidate = proto[7:].strip() if proto.startswith("bearer.") else proto
            if candidate:
                token = candidate
                accepted_subprotocol = proto
                break

    if not token:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Missing authentication token")
        return

    db = SessionLocal()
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

    try:
        while True:
            data = await websocket.receive_text()
            # Handle heartbeat/ping from client
            if data == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        await manager.disconnect(websocket)
    except Exception as exc:
        logger.warning(f"WebSocket client disconnected unexpectedly: {exc.__class__.__name__}")
        await manager.disconnect(websocket)
