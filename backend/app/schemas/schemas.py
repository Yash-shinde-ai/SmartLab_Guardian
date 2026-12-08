from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class DeviceRegister(BaseModel):
    device_id: str = Field(min_length=1, max_length=100)
    pc_number: str = Field(min_length=1, max_length=100)
    device_name: str = Field(min_length=1, max_length=255)
    lab_name: str = Field(min_length=1, max_length=255)
    agent_version: str | None = Field(default=None, max_length=40)


class DeviceResponse(DeviceRegister):
    model_config = ConfigDict(from_attributes=True)
    hostname: str | None = None
    details: str | None = None
    last_seen_at: datetime | None = None
    lab_id: str | None = None


class DeviceRegistrationResponse(DeviceResponse):
    device_token: str | None = None
    token_issued: bool = False


class DeviceTokenActionResponse(BaseModel):
    device_id: str
    status: str
    enrolled: bool
    device_token: str | None = None
    device_token_created_at: datetime | None = None


class DeviceTokenStatusResponse(BaseModel):
    device_id: str
    enrolled: bool
    device_token_created_at: datetime | None = None


class DeviceHeartbeatRequest(BaseModel):
    device_id: str = Field(min_length=1, max_length=100)
    pc_number: str | None = Field(default=None, max_length=100)
    status: str | None = Field(default="active", max_length=50)
    timestamp: float | None = None


class DeviceHeartbeatResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    device_id: str
    status: str
    last_seen_at: datetime
    state: str
    intelligence: dict[str, Any] | None = None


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
    is_stale: bool = False


from typing import Any


class DeviceActivityResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    event_id: str
    recorded_at: datetime
    idle_seconds: float | None = None
    is_stale: bool = False


class DeviceIntelligenceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    state: str
    decision: str
    reason: str
    explanation: str
    evidence: dict[str, Any] = Field(default_factory=dict)
    missing_signals: list[str] = Field(default_factory=list)
    confidence: float | None = None
    presence: str = "UNKNOWN"
    workload_status: str = "UNKNOWN"
    protected_workload: bool | None = None
    last_evaluated_at: datetime | None = None
    policy_id: str | None = None
    policy_version: int | None = None


class DeviceDashboardResponse(DeviceResponse):
    state: str
    intelligence: DeviceIntelligenceResponse | None = None
    telemetry: DeviceTelemetryResponse | None = None
    activity: DeviceActivityResponse | None = None


MAX_BIGINT = 9_223_372_036_854_775_807


class TelemetryCreate(BaseModel):
    event_id: str
    device_id: str
    collected_at: float
    cpu_percent: float = Field(ge=0, le=100)
    memory_percent: float = Field(ge=0, le=100)
    disk_percent: float = Field(ge=0, le=100)
    bytes_sent: int = Field(ge=0, le=MAX_BIGINT)
    bytes_received: int = Field(ge=0, le=MAX_BIGINT)
    uptime_seconds: float = Field(ge=0)


class ActivityCreate(BaseModel):
    event_id: str
    device_id: str
    recorded_at: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    replayed: bool = False
    last_user_interaction: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    last_interaction: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    idle_seconds: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class ApplicationSessionCreate(BaseModel):
    event_id: str
    device_id: str
    process_name: str = Field(min_length=1, max_length=255)
    application_name: str | None = Field(default=None, max_length=255)
    started_at: float
    ended_at: float | None = None
    duration_seconds: float | None = Field(default=None, ge=0)
    device_session_id: str | None = None


class DashboardStatsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    total_labs: int = Field(ge=0, description="Total active labs accessible to the authenticated administrator")
    total_workstations: int = Field(ge=0, description="Total registered workstations in accessible labs")
    online_workstations: int = Field(ge=0, description="Workstations with recent heartbeat within offline threshold")
    offline_workstations: int = Field(ge=0, description="Workstations exceeding offline threshold or never seen")
    idle_workstations: int = Field(ge=0, description="Online workstations with idle time exceeding active threshold")
    active_workstations: int = Field(default=0, ge=0, description="Online workstations with recent user interaction")
    energy_saved_kwh: float | None = Field(default=None, description="Energy saved in kWh (null if calculation not yet stored)")
    energy_savings_usd: float | None = Field(default=None, description="Energy cost savings in USD (null if calculation not yet stored)")

    # Convenience aliases for dashboard components
    total_pcs: int | None = None
    online: int | None = None
    offline: int | None = None
    idle: int | None = None
    active: int | None = None


class AuditLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    event_id: str
    admin_id: str
    admin_username: str | None = None
    resource_type: str
    resource_id: str
    resource_lab_id: str
    result: str
    recorded_at: datetime
