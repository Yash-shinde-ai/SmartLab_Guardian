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
    subject_name: str | None = Field(default=None, max_length=255)
    subject_ref: str | None = Field(default=None, max_length=100)
    batch_name: str | None = Field(default=None, max_length=255)
    batch_ref: str | None = Field(default=None, max_length=100)
    teacher_admin_id: str | None = Field(default=None, max_length=36)
    workstation_ids: list[str] = Field(default_factory=list)

    @field_validator("lab_id", "schedule_name")
    @classmethod
    def validate_non_empty_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Value must not be empty")
        return cleaned

    @field_validator("subject_name", "subject_ref", "batch_name", "batch_ref", "teacher_admin_id")
    @classmethod
    def normalize_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("workstation_ids")
    @classmethod
    def normalize_workstation_ids(cls, value: list[str]) -> list[str]:
        cleaned = {item.strip() for item in value if isinstance(item, str) and item.strip()}
        return sorted(cleaned)

    @field_validator("weekday", mode="before")
    @classmethod
    def reject_boolean_weekday(cls, value):
        if isinstance(value, bool):
            raise ValueError("Weekday must be an integer between 0 and 6")
        return value

    @model_validator(mode="after")
    def validate_schedule_window(self):
        if self.end_time <= self.start_time:
            raise ValueError("End time must be after start time")
        if self.weekday is not None and self.schedule_date is not None:
            raise ValueError("Specify either weekday or schedule_date, not both")
        return self


class ScheduleResponse(ScheduleCreate):
    model_config = ConfigDict(from_attributes=True)
    schedule_id: str
    created_by: str | None = None
    teacher_name: str | None = None


class ScheduleTeacherResponse(BaseModel):
    admin_id: str
    username: str
    role: str
    lab_ids: list[str] = Field(default_factory=list)


class PolicyCreate(BaseModel):
    lab_id: str | None = Field(default=None, max_length=100)
    policy_name: str = Field(min_length=1, max_length=255)
    effective_from: datetime
    effective_until: datetime | None = None
    idle_threshold_seconds: int = Field(ge=1)
    minimum_confidence: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    warning_duration_seconds: int = Field(default=0, ge=0)
    allowed_shutdown_start: time | None = None
    allowed_shutdown_end: time | None = None
    protected_workloads: list[str] = []
    restricted_applications: list[str] = Field(default_factory=list, max_length=100)
    restricted_domains: list[str] = Field(default_factory=list, max_length=200)
    enforce_restrictions: bool = False
    capture_full_url: bool = True
    privacy_excluded_domains: list[str] = Field(default_factory=list, max_length=200)
    web_retention_days: int = Field(default=30, ge=1, le=3650)
    file_retention_days: int = Field(default=30, ge=1, le=3650)
    presence_required: bool = True
    enabled: bool = True

    @field_validator("lab_id")
    @classmethod
    def normalize_lab_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("policy_name")
    @classmethod
    def validate_policy_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Policy name must not be empty")
        return cleaned

    @field_validator("protected_workloads")
    @classmethod
    def normalize_protected_workloads(cls, value: list[str]) -> list[str]:
        cleaned = sorted({item.strip() for item in value if isinstance(item, str) and item.strip()})
        if len(",".join(cleaned)) > 2000:
            raise ValueError("Protected workloads exceed maximum storage length of 2000 characters")
        return cleaned

    @field_validator("restricted_applications", mode="after")
    @classmethod
    def normalize_applications(cls, value: list[str]) -> list[str]:
        names = {item.strip().casefold() for item in value if item and item.strip()}
        for name in names:
            if len(name) > 100 or "/" in name or "\\" in name:
                raise ValueError("Restricted applications must be process names such as game.exe")
        return sorted(names)

    @field_validator("restricted_domains", "privacy_excluded_domains", mode="after")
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

    @field_validator("effective_from", "effective_until", mode="before")
    @classmethod
    def normalize_effective_datetime(cls, value):
        if value is None:
            return None
        if isinstance(value, str):
            value = datetime.fromisoformat(value)
        return _as_utc(value)

    @model_validator(mode="after")
    def validate_policy_window(self):
        if (self.allowed_shutdown_start is None) != (self.allowed_shutdown_end is None):
            raise ValueError("Both allowed_shutdown_start and allowed_shutdown_end must be set together")
        if self.allowed_shutdown_start is not None and self.allowed_shutdown_start == self.allowed_shutdown_end:
            raise ValueError("allowed_shutdown_start and allowed_shutdown_end must differ")
        if self.effective_until is not None and self.effective_until <= self.effective_from:
            raise ValueError("effective_until must be after effective_from")
        return self


class PolicyStatusUpdate(BaseModel):
    enabled: bool


class PolicyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    policy_id: str
    lab_id: str | None = None
    policy_name: str
    version: int
    effective_from: datetime
    effective_until: datetime | None = None
    idle_threshold_seconds: int
    minimum_confidence: float | None = None
    warning_duration_seconds: int
    allowed_shutdown_start: time | None = None
    allowed_shutdown_end: time | None = None
    protected_workloads: str
    restricted_applications: str = ""
    restricted_domains: str = ""
    enforce_restrictions: bool = False
    capture_full_url: bool = True
    privacy_excluded_domains: str = ""
    web_retention_days: int = 30
    file_retention_days: int = 30
    presence_required: bool
    enabled: bool
    created_by: str


class OverrideCreate(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)
    expires_at: datetime

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Override reason must not be empty")
        return cleaned

    @field_validator("expires_at", mode="before")
    @classmethod
    def normalize_expiry(cls, value):
        if isinstance(value, str):
            value = datetime.fromisoformat(value)
        return _as_utc(value)


class OverrideExtend(BaseModel):
    expires_at: datetime
    reason: str | None = Field(default=None, min_length=1, max_length=1000)

    @field_validator("reason")
    @classmethod
    def validate_optional_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Override reason must not be empty")
        return cleaned

    @field_validator("expires_at", mode="before")
    @classmethod
    def normalize_extend_expiry(cls, value):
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