from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class MaintenanceRecordCreate(BaseModel):
    issue_description: str = Field(min_length=1, max_length=2000)
    maintenance_date: datetime
    action_taken: str = Field(min_length=1, max_length=2000)
    technician_identifier: str = Field(min_length=1, max_length=255)
    resolution_status: str = Field(min_length=1, max_length=50)
    next_maintenance_date: datetime | None = None


class MaintenanceRecordUpdate(BaseModel):
    issue_description: str | None = Field(default=None, min_length=1, max_length=2000)
    maintenance_date: datetime | None = None
    action_taken: str | None = Field(default=None, min_length=1, max_length=2000)
    technician_identifier: str | None = Field(default=None, min_length=1, max_length=255)
    resolution_status: str | None = Field(default=None, min_length=1, max_length=50)
    next_maintenance_date: datetime | None = None


class MaintenanceRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    record_id: str
    device_id: str
    issue_description: str
    maintenance_date: datetime
    action_taken: str
    technician_identifier: str
    resolution_status: str
    next_maintenance_date: datetime | None
    created_at: datetime | None
    updated_at: datetime | None


class MaintenanceOverviewRecordResponse(MaintenanceRecordResponse):
    pc_number: str | None = None
    device_name: str | None = None
    lab_id: str | None = None
    lab_name: str | None = None

