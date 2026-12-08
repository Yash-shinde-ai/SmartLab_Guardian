from datetime import date, datetime, time, timezone

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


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
    restricted_applications: list[str] = Field(default_factory=list, max_length=100)
    restricted_domains: list[str] = Field(default_factory=list, max_length=200)
    enforce_restrictions: bool = False
    presence_required: bool = True
    enabled: bool = True

    @field_validator("restricted_applications", mode="after")
    @classmethod
    def normalize_applications(cls, value: list[str]) -> list[str]:
        names = {item.strip().casefold() for item in value if item and item.strip()}
        for name in names:
            if len(name) > 100 or "/" in name or "\\" in name:
                raise ValueError("Restricted applications must be process names such as game.exe")
        return sorted(names)

    @field_validator("restricted_domains", mode="after")
    @classmethod
    def normalize_domains(cls, value: list[str]) -> list[str]:
        domains = set()
        for item in value:
            domain = (item or "").strip().casefold().removeprefix("https://").removeprefix("http://").split("/")[0]
            domain = domain.removeprefix("*.").removeprefix("www.")
            if not domain:
                continue
            if len(domain) > 253 or "." not in domain or any(c.isspace() for c in domain):
                raise ValueError(f"Invalid restricted domain: {item}")
            domains.add(domain)
        return sorted(domains)

    @model_validator(mode="after")
    def window_has_two_ends(self):
        if (self.allowed_shutdown_start is None) != (self.allowed_shutdown_end is None):
            raise ValueError("A shutdown window needs both a start and an end time")
        if self.effective_until is not None and self.effective_until <= self.effective_from:
            raise ValueError("A policy must end after it starts")
        return self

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