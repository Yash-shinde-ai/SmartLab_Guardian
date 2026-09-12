from pydantic import BaseModel, Field


class AdminAccessAttemptCreate(BaseModel):
    event_id: str
    device_id: str


class AdminLoginCreate(BaseModel):
    event_id: str
    device_id: str
    username: str = Field(min_length=1, max_length=150)
    password: str = Field(min_length=1, max_length=256)


class AdminLogoutCreate(BaseModel):
    pass