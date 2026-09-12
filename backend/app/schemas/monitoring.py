from pydantic import BaseModel, Field


class WebActivityCreate(BaseModel):
    event_id: str
    device_id: str
    device_session_id: str
    browser: str = Field(min_length=1, max_length=50)
    domain: str | None = Field(default=None, max_length=255)
    url_path: str | None = Field(default=None, max_length=2048)
    timestamp: float


class FileActivityCreate(BaseModel):
    event_id: str
    device_id: str
    device_session_id: str
    timestamp: float
    operation: str = Field(pattern=r"^FILE_(OPEN|CREATE|MODIFY|RENAME|DELETE)$")
    file_name: str = Field(min_length=1, max_length=255)
    file_extension: str = Field(max_length=50)
    directory: str = Field(min_length=1, max_length=2048)
    process_name: str | None = Field(default=None, max_length=255)