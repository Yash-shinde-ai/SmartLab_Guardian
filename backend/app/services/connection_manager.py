import asyncio
from datetime import datetime, timezone
import logging
from typing import Any
from fastapi import WebSocket, status
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class ClientConnection:
    def __init__(
        self,
        websocket: WebSocket,
        admin_id: str,
        role: str,
        lab_ids: set[str],
        admin_session_id: str = "",
        expires_at: datetime | None = None,
    ):
        self.websocket = websocket
        self.admin_id = admin_id
        self.role = role
        self.lab_ids = lab_ids
        self.admin_session_id = admin_session_id
        self.expires_at = _as_utc(expires_at)

    def is_authorized_for_lab(self, lab_id: str | None) -> bool:
        if self.role == "SUPER_ADMIN":
            return True
        if not lab_id or self.role not in {"LAB_ADMIN", "FACULTY"}:
            return False
        return lab_id in self.lab_ids


def revalidate_client_session(db: Session, client: ClientConnection) -> tuple[bool, str]:
    """Revalidate an active WebSocket connection's DB session, account state, role, and lab scope."""
    from ..models.models import AdminAccount, AdminLabAssignment, AdminSession

    now = datetime.now(timezone.utc)
    if client.admin_session_id:
        session = db.get(AdminSession, client.admin_session_id)
        if session is None or session.status != "ACTIVE":
            return False, "Session revoked or logged out"
        expires_at = _as_utc(session.expires_at)
        if expires_at is not None and expires_at <= now:
            session.status = "EXPIRED"
            session.ended_at = now
            db.commit()
            return False, "Session expired"
        client.expires_at = expires_at
        client.role = session.role
    elif client.expires_at is not None and client.expires_at <= now:
        return False, "Session expired"

    account = db.get(AdminAccount, client.admin_id)
    if account is None or not account.enabled or (client.admin_session_id and account.role != client.role):
        reason = "Account disabled or not found" if (account is None or not account.enabled) else "Account role changed"
        if client.admin_session_id:
            session = db.get(AdminSession, client.admin_session_id)
            if session is not None and session.status == "ACTIVE":
                session.status = "REVOKED"
                session.ended_at = now
                db.commit()
        return False, reason

    client.role = account.role
    if client.role not in {"SUPER_ADMIN", "LAB_ADMIN", "FACULTY"}:
        return False, "Insufficient role for live monitoring"

    if client.role in {"LAB_ADMIN", "FACULTY"}:
        assignments = db.query(AdminLabAssignment).filter_by(admin_id=client.admin_id, active=True).all()
        client.lab_ids = {a.lab_id for a in assignments}

    return True, ""


class ConnectionManager:
    """
    In-process WebSocket Connection Manager.
    Tracks active client connections and broadcasts scoped events.
    
    Note: In a multi-worker or multi-process production environment,
    this in-memory manager must be replaced/augmented with a shared broker
    (e.g., Redis pub/sub).
    """

    def __init__(self):
        self.active_connections: list[ClientConnection] = []
        self._lock = asyncio.Lock()

    async def connect(
        self,
        websocket: WebSocket,
        admin_id: str,
        role: str,
        lab_ids: set[str],
        admin_session_id: str = "",
        expires_at: datetime | None = None,
    ) -> ClientConnection:
        client = ClientConnection(
            websocket=websocket,
            admin_id=admin_id,
            role=role,
            lab_ids=lab_ids,
            admin_session_id=admin_session_id,
            expires_at=expires_at,
        )
        async with self._lock:
            self.active_connections.append(client)
        logger.info(f"WebSocket client connected: admin_id={admin_id}, role={role}, active={len(self.active_connections)}")
        return client

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            self.active_connections = [c for c in self.active_connections if c.websocket != websocket]
        logger.info(f"WebSocket client disconnected, remaining active={len(self.active_connections)}")

    async def disconnect_session(
        self,
        admin_session_id: str,
        code: int = status.WS_1008_POLICY_VIOLATION,
        reason: str = "Session logged out",
    ) -> int:
        async with self._lock:
            targets = [c for c in self.active_connections if c.admin_session_id == admin_session_id]
            if targets:
                target_sockets = {c.websocket for c in targets}
                self.active_connections = [c for c in self.active_connections if c.websocket not in target_sockets]
        for client in targets:
            try:
                await client.websocket.close(code=code, reason=reason)
            except Exception:
                pass
        return len(targets)

    def _revalidate_batch(
        self, connections: list[ClientConnection]
    ) -> tuple[list[ClientConnection], list[tuple[ClientConnection, str]]]:
        from ..core.database import SessionLocal

        valid: list[ClientConnection] = []
        revoked: list[tuple[ClientConnection, str]] = []
        needs_db = any(bool(c.admin_session_id) for c in connections)
        if not needs_db:
            now = datetime.now(timezone.utc)
            for client in connections:
                if client.expires_at is not None and client.expires_at <= now:
                    revoked.append((client, "Session expired"))
                else:
                    valid.append(client)
            return valid, revoked

        db = SessionLocal()
        try:
            for client in connections:
                ok, reason = revalidate_client_session(db, client)
                if ok:
                    valid.append(client)
                else:
                    revoked.append((client, reason))
        finally:
            db.close()
        return valid, revoked

    async def broadcast(
        self,
        event_data: dict[str, Any],
        lab_id: str | None = None,
        recipient_roles: set[str] | None = None,
    ) -> None:
        """
        Revalidates active sessions and broadcasts an event dictionary strictly to authorized active connections.
        """
        async with self._lock:
            connections = list(self.active_connections)

        if not connections:
            return

        valid_connections, revoked_connections = self._revalidate_batch(connections)

        if revoked_connections:
            revoked_sockets = {c.websocket for c, _ in revoked_connections}
            async with self._lock:
                self.active_connections = [c for c in self.active_connections if c.websocket not in revoked_sockets]
            for client, reason in revoked_connections:
                try:
                    await client.websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason=reason)
                except Exception:
                    pass

        dead_connections: list[WebSocket] = []
        target_lab = lab_id if lab_id is not None else event_data.get("lab_id")
        for client in valid_connections:
            if recipient_roles is not None and client.role not in recipient_roles:
                continue
            if not client.is_authorized_for_lab(target_lab):
                continue

            try:
                await client.websocket.send_json(event_data)
            except Exception as exc:
                logger.warning(f"Error sending WebSocket message to admin_id={client.admin_id}: {exc}")
                dead_connections.append(client.websocket)

        if dead_connections:
            async with self._lock:
                self.active_connections = [c for c in self.active_connections if c.websocket not in dead_connections]


manager = ConnectionManager()
