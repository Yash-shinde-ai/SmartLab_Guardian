from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class DeviceRegister(BaseModel):
    device_id: str = Field(min_length=1, max_length=100)
    pc_number: str = Field(min_length=1, max_length=100)
    device_name: str = Field(min_length=1, max_length=255)
    lab_name: str = Field(min_length=1, max_length=255)


class DeviceResponse(DeviceRegister):
    model_config = ConfigDict(from_attributes=True)
    last_seen_at: datetime | None = None
    lab_id: str | None = None


class DeviceTelemetryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    event_id: str
    collected_at: datetime
    cpu_percent: float
    memory_percent: float
    disk_percent: float
    bytes_sent: int
    bytes_received: int
    uptime_seconds: float


class DeviceActivityResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    event_id: str
    recorded_at: datetime
    idle_seconds: float | None = None


class DeviceDashboardResponse(DeviceResponse):
    state: str
    telemetry: DeviceTelemetryResponse | None = None
    activity: DeviceActivityResponse | None = None


class TelemetryCreate(BaseModel):
    event_id: str
    device_id: str
    collected_at: float
    cpu_percent: float = Field(ge=0, le=100)
    memory_percent: float = Field(ge=0, le=100)
    disk_percent: float = Field(ge=0, le=100)
    bytes_sent: int = Field(ge=0)
    bytes_received: int = Field(ge=0)
    uptime_seconds: float = Field(ge=0)


class ActivityCreate(BaseModel):
    event_id: str
    device_id: str
    last_user_interaction: float | None = None
    last_interaction: float | None = None
    idle_seconds: float | None = Field(default=None, ge=0)


class ApplicationSessionCreate(BaseModel):
    event_id: str
    device_id: str
    process_name: str = Field(min_length=1, max_length=255)
    application_name: str | None = Field(default=None, max_length=255)
    started_at: float
    ended_at: float | None = None
    duration_seconds: float | None = Field(default=None, ge=0)
    device_session_id: str | None = None
