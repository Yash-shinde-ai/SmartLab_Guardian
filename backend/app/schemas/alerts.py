from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


class AlertResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    alert_id: str
    device_id: Optional[str] = None
    pc_number: Optional[str] = None
    lab_id: Optional[str] = None
    lab_name: Optional[str] = None
    title: str
    description: str
    severity: str
    category: str
    status: str
    source: str
    system_decision: Optional[str] = None
    ai_assessment: Optional[str] = None
    created_at: datetime
    acknowledged_at: Optional[datetime] = None
    acknowledged_by: Optional[str] = None
    resolved_at: Optional[datetime] = None
    resolved_by: Optional[str] = None


class AlertCreate(BaseModel):
    device_id: Optional[str] = None
    lab_id: Optional[str] = None
    title: str = Field(min_length=1, max_length=255)
    description: str = Field(min_length=1, max_length=2000)
    severity: str = "INFO"
    category: str = "System"
    source: str = "System Monitor"
    system_decision: Optional[str] = None
    ai_assessment: Optional[str] = None

    @field_validator("title", "description")
    @classmethod
    def validate_non_blank_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Value must not be empty")
        return cleaned


class AlertSummaryResponse(BaseModel):
    critical_count: int
    warning_count: int
    info_count: int
    unresolved_count: int
    total_count: int


class AlertsListResponse(BaseModel):
    alerts: list[AlertResponse]
    summary: AlertSummaryResponse
    filtered_count: int = 0
    limit: int = 100
    offset: int = 0
