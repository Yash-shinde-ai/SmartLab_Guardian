from datetime import datetime, timezone
from typing import Any
from pydantic import BaseModel, Field


class WSEvent(BaseModel):
    type: str
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    device_id: str | None = None
    lab_id: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)
