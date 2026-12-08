from pydantic import BaseModel, Field, field_validator


class AdminAccessAttemptCreate(BaseModel):
    event_id: str = Field(min_length=1, max_length=36)
    device_id: str = Field(min_length=1, max_length=100)

    @field_validator("event_id", "device_id")
    @classmethod
    def strip_non_empty(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be empty")
        return stripped


class BrowserLoginCreate(BaseModel):
    username: str = Field(min_length=1, max_length=150)
    password: str = Field(min_length=1, max_length=256)

    @field_validator("username")
    @classmethod
    def strip_username(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be empty")
        return stripped


class AdminLoginCreate(BrowserLoginCreate):
    event_id: str = Field(min_length=1, max_length=36)
    device_id: str = Field(min_length=1, max_length=100)

    @field_validator("event_id", "device_id")
    @classmethod
    def strip_fields(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be empty")
        return stripped


class AdminLogoutCreate(BaseModel):
    pass
