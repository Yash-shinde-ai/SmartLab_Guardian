from datetime import datetime

from pydantic import BaseModel


class ActivityReportItem(BaseModel):
    event_id: str
    source_type: str
    event_type: str
    occurred_at: datetime
    received_at: datetime
    device_id: str
    lab_id: str | None
    schedule_id: str | None
    schedule_name: str | None
    subject_name: str | None
    subject_ref: str | None
    batch_name: str | None
    batch_ref: str | None
    teacher_admin_id: str | None
    attribution_status: str
    subject_username: str | None
    details: dict[str, object]
    severity: str | None
    alert_id: str | None
    alert_title: str | None
    alert_severity: str | None


class ActivityReportResponse(BaseModel):
    items: list[ActivityReportItem]
    total: int
    limit: int
    offset: int
