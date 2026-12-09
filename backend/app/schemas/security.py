from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class RestrictedApplicationCreate(BaseModel):
    lab_id: str | None = Field(default=None, max_length=100)
    process_name: str = Field(min_length=1, max_length=255)
    display_name: str = Field(min_length=1, max_length=255)
    category: str = Field(min_length=1, max_length=100)
    enabled: bool = True

    @field_validator("process_name")
    @classmethod
    def normalize_process_name(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not cleaned or "/" in cleaned or "\\" in cleaned:
            raise ValueError("process_name must be a process name, not a path")
        return cleaned

    @field_validator("display_name", "category")
    @classmethod
    def validate_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Value must not be empty")
        return cleaned


class RestrictedApplicationUpdate(BaseModel):
    lab_id: str | None = Field(default=None, max_length=100)
    process_name: str | None = Field(default=None, min_length=1, max_length=255)
    display_name: str | None = Field(default=None, min_length=1, max_length=255)
    category: str | None = Field(default=None, min_length=1, max_length=100)
    enabled: bool | None = None

    @field_validator("process_name")
    @classmethod
    def normalize_process_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().lower()
        if not cleaned or "/" in cleaned or "\\" in cleaned:
            raise ValueError("process_name must be a process name, not a path")
        return cleaned

    @field_validator("display_name", "category")
    @classmethod
    def validate_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Value must not be empty")
        return cleaned

    @model_validator(mode="after")
    def require_change(self):
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        return self


class RestrictedApplicationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    lab_id: str | None
    process_name: str
    display_name: str
    category: str
    enabled: bool
    created_by: str
    created_at: datetime
    updated_at: datetime


class RestrictedApplicationListResponse(BaseModel):
    items: list[RestrictedApplicationResponse]
    total: int
    limit: int
    offset: int


class EffectiveRestrictedApplication(BaseModel):
    policy_id: str
    process_name: str


class EffectiveRestrictedApplicationResponse(BaseModel):
    lab_id: str
    items: list[EffectiveRestrictedApplication]


class SecurityEventDetails(BaseModel):
    model_config = ConfigDict(extra="forbid")

    process_name: str = Field(min_length=1, max_length=255)
    policy_id: str = Field(min_length=1, max_length=128)

    @field_validator("process_name")
    @classmethod
    def normalize_process_name(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not cleaned or "/" in cleaned or "\\" in cleaned:
            raise ValueError("process_name must be a process name, not a path")
        return cleaned


class SecurityEventCreate(BaseModel):
    event_id: UUID
    event_type: Literal["APP_VIOLATION"]
    severity: Literal["INFO", "WARNING", "ERROR", "CRITICAL"] = "WARNING"
    subject_username: str = Field(min_length=1, max_length=255)
    details: SecurityEventDetails
    occurred_at: datetime

    @field_validator("subject_username")
    @classmethod
    def validate_subject_username(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("subject_username must not be empty")
        return cleaned

    @field_validator("occurred_at")
    @classmethod
    def require_aware_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("occurred_at must include a timezone")
        return value


class SecurityEventResponse(BaseModel):
    id: str
    device_id: str
    lab_id: str | None
    event_type: str
    severity: str
    subject_username: str | None
    details: dict[str, object]
    occurred_at: datetime
    received_at: datetime


class SecurityEventListResponse(BaseModel):
    items: list[SecurityEventResponse]
    total: int
    limit: int
    offset: int
