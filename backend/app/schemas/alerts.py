from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict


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
    title: str
    description: str
    severity: str = "INFO"
    category: str = "System"
    source: str = "System Monitor"
    system_decision: Optional[str] = None
    ai_assessment: Optional[str] = None


class AlertSummaryResponse(BaseModel):
    critical_count: int
    warning_count: int
    info_count: int
    unresolved_count: int
    total_count: int


class AlertsListResponse(BaseModel):
    alerts: list[AlertResponse]
    summary: AlertSummaryResponse
