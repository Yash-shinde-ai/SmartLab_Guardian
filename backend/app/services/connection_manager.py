import asyncio
import json
import logging
from typing import Any
from fastapi import WebSocket

logger = logging.getLogger(__name__)


class ClientConnection:
    def __init__(self, websocket: WebSocket, admin_id: str, role: str, lab_ids: set[str]):
        self.websocket = websocket
        self.admin_id = admin_id
        self.role = role
        self.lab_ids = lab_ids

    def is_authorized_for_lab(self, lab_id: str | None) -> bool:
        if self.role == "SUPER_ADMIN":
            return True
        if lab_id is None:
            return True
        return lab_id in self.lab_ids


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

    async def connect(self, websocket: WebSocket, admin_id: str, role: str, lab_ids: set[str]) -> ClientConnection:
        client = ClientConnection(websocket=websocket, admin_id=admin_id, role=role, lab_ids=lab_ids)
        async with self._lock:
            self.active_connections.append(client)
        logger.info(f"WebSocket client connected: admin_id={admin_id}, role={role}, active={len(self.active_connections)}")
        return client

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            self.active_connections = [c for c in self.active_connections if c.websocket != websocket]
        logger.info(f"WebSocket client disconnected, remaining active={len(self.active_connections)}")

    async def broadcast(self, event_data: dict[str, Any], lab_id: str | None = None) -> None:
        """
        Broadcasts an event dictionary to authorized active connections.
        """
        async with self._lock:
            connections = list(self.active_connections)

        dead_connections: list[WebSocket] = []
        for client in connections:
            target_lab = lab_id if lab_id is not None else event_data.get("lab_id")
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
