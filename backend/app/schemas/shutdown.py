from pydantic import BaseModel, ConfigDict, Field
from datetime import datetime
from typing import Optional


class ShutdownStatusResponse(BaseModel):
    device_id: str
    status: str
    remaining_seconds: Optional[int] = None
    reason: Optional[str] = None
    warning_started_at: Optional[datetime] = None
    countdown_started_at: Optional[datetime] = None


class ShutdownCancelRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=100)


class ShutdownEventCreate(BaseModel):
    event_id: str
    device_id: str
    device_session_id: Optional[str] = None
    candidate_at: datetime
    warning_started_at: Optional[datetime] = None
    countdown_started_at: Optional[datetime] = None
    cancelled_at: Optional[datetime] = None
    executed_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    status: str
    reason: str
    policy_id: Optional[str] = None
    policy_version: Optional[int] = None
    cancellation_reason: Optional[str] = None

class ShutdownEventResponse(BaseModel):
    event_id: str
    device_id: str
    device_session_id: Optional[str]
    candidate_at: datetime
    warning_started_at: Optional[datetime]
    countdown_started_at: Optional[datetime]
    cancelled_at: Optional[datetime]
    executed_at: Optional[datetime]
    completed_at: Optional[datetime]
    status: str
    reason: str
    policy_id: Optional[str]
    policy_version: Optional[int]
    cancellation_reason: Optional[str]
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
