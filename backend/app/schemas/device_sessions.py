from pydantic import BaseModel, Field


class DeviceSessionCreate(BaseModel):
    event_id: str
    session_id: str = Field(min_length=36, max_length=36)
    device_id: str
    mode: str = Field(min_length=1, max_length=50)


class DeviceSessionEnd(BaseModel):
    event_id: str
    ended_at: float
    status: str = Field(default="stopped", min_length=1, max_length=30)
