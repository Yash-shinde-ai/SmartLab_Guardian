from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class WorkstationEnrollmentCreate(BaseModel):
    device_id: str = Field(min_length=1, max_length=100)
    device_name: str = Field(min_length=1, max_length=255)
    hostname: str | None = Field(default=None, max_length=255)
    details: str | None = Field(default=None, max_length=1000)
    lab_id: str = Field(min_length=1, max_length=100)

    @field_validator("device_id", "device_name", "lab_id")
    @classmethod
    def trim_nonempty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be empty")
        return value

    @field_validator("hostname", "details")
    @classmethod
    def trim_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class WorkstationUpdate(BaseModel):
    device_name: str = Field(min_length=1, max_length=255)
    hostname: str | None = Field(default=None, max_length=255)
    details: str | None = Field(default=None, max_length=1000)
    lab_id: str = Field(min_length=1, max_length=100)

    @field_validator("device_name", "lab_id")
    @classmethod
    def trim_nonempty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be empty")
        return value

    @field_validator("hostname", "details")
    @classmethod
    def trim_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class EnrollmentCodeExchange(BaseModel):
    enrollment_code: str = Field(min_length=32, max_length=128)
    lab_name: str | None = Field(default=None, max_length=100)


class WorkstationEnrollmentIssueResponse(BaseModel):
    device_id: str
    pc_number: str
    device_name: str
    hostname: str | None = None
    details: str | None = None
    lab_id: str
    lab_name: str
    status: Literal["PENDING"]
    enrollment_code: str
    expires_at: datetime


class WorkstationEnrollmentStatusResponse(BaseModel):
    device_id: str
    pc_number: str
    device_name: str
    hostname: str | None = None
    details: str | None = None
    lab_id: str | None
    lab_name: str
    status: Literal[
        "NOT_ENROLLED", "PENDING", "ENROLLING", "ACTIVE", "FAILED", "REVOKED"
    ]
    last_seen_at: datetime | None
    expires_at: datetime | None


class WorkstationEnrollmentTokenResponse(BaseModel):
    device_id: str
    device_token: str
    status: Literal["ENROLLING"]


class WorkstationEnrollmentConfirmResponse(BaseModel):
    device_id: str
    status: Literal["ACTIVE"]


class WorkstationDecommissionResponse(BaseModel):
    device_id: str
    status: Literal["DECOMMISSIONED"]
    decommissioned_at: datetime
