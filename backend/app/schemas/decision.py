from datetime import date, datetime, time, timezone

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class ScheduleCreate(BaseModel):
    lab_id: str = Field(min_length=1, max_length=100)
    schedule_name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=1000)
    weekday: int | None = Field(default=None, ge=0, le=6)
    schedule_date: date | None = None
    start_time: time
    end_time: time
    enabled: bool = True


class ScheduleResponse(ScheduleCreate):
    model_config = ConfigDict(from_attributes=True)
    schedule_id: str


class PolicyCreate(BaseModel):
    lab_id: str | None = Field(default=None, max_length=100)
    policy_name: str = Field(min_length=1, max_length=255)
    effective_from: datetime
    effective_until: datetime | None = None
    idle_threshold_seconds: int = Field(ge=1)
    minimum_confidence: float | None = Field(default=None, ge=0, le=1)
    warning_duration_seconds: int = Field(default=0, ge=0)
    allowed_shutdown_start: time | None = None
    allowed_shutdown_end: time | None = None
    protected_workloads: list[str] = []
    presence_required: bool = True
    enabled: bool = True

    @field_validator("effective_from", "effective_until", mode="before")
    @classmethod
    def normalize_effective_datetime(cls, value):
        if value is None:
            return None
        if isinstance(value, str):
            value = datetime.fromisoformat(value)
        return _as_utc(value)


class OverrideCreate(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)
    expires_at: datetime

    @field_validator("expires_at", mode="before")
    @classmethod
    def normalize_expiry(cls, value):
        if isinstance(value, str):
            value = datetime.fromisoformat(value)
        return _as_utc(value)


class OverrideResponse(OverrideCreate):
    model_config = ConfigDict(from_attributes=True)
    override_id: str
    device_id: str
    admin_session_id: str
    started_at: datetime
    status: str


class DecisionCreate(BaseModel):
    event_id: str
    device_id: str
    device_session_id: str | None = None
    state: str = Field(min_length=1, max_length=40)
    decision: str = Field(min_length=1, max_length=40)
    reason: str = Field(min_length=1, max_length=2000)
    policy_id: str | None = None
    policy_version: int | None = Field(default=None, ge=1)
    recorded_at: datetime

    @field_validator("recorded_at", mode="before")
    @classmethod
    def normalize_recorded_at(cls, value):
        if isinstance(value, str):
            value = datetime.fromisoformat(value)
        return _as_utc(value)