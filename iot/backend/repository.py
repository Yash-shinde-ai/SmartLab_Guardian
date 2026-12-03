from __future__ import annotations

from typing import Any, Protocol


class IoTRepository(Protocol):
    """Phase A repository interface.

    Phase B will implement this interface against the ORM models and SQLAlchemy
    session. The default Phase A router uses in-memory storage instead.
    """

    def register_sensor(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Register or idempotently confirm a stable sensor identity."""
        ...

    def store_presence_reading(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Persist a validated presence reading and return its acceptance result."""
        ...

    def store_heartbeat(self, sensor_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Persist a validated sensor heartbeat and update sensor availability."""
        ...

    def get_reading_by_event_id(self, event_id: str) -> dict[str, Any] | None:
        """Find an accepted reading by event ID for duplicate protection."""
        ...

    def get_heartbeat_by_event_id(self, event_id: str) -> dict[str, Any] | None:
        """Find an accepted heartbeat by event ID for duplicate protection."""
        ...

    def get_sensor(self, sensor_id: str) -> dict[str, Any] | None:
        """Find a sensor registration by stable sensor ID."""
        ...
