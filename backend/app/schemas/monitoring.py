from datetime import datetime
from pydantic import BaseModel, Field


class WebActivityCreate(BaseModel):
    event_id: str
    device_id: str
    device_session_id: str
    browser: str = Field(min_length=1, max_length=50)
    domain: str | None = Field(default=None, max_length=255)
    url_path: str | None = Field(default=None, max_length=2048)
    timestamp: float
    visit_id: str | None = Field(default=None, max_length=64)
    event_type: str = Field(default="PAGE_VISIT", max_length=32)
    page_title: str | None = Field(default=None, max_length=512)
    full_url: str | None = Field(default=None, max_length=2048)
    visit_started_at: float | None = None
    last_activity_at: float | None = None
    ended_at: float | None = None
    active_duration_seconds: float | None = Field(default=None, ge=0.0)
    inactive_duration_seconds: float | None = Field(default=None, ge=0.0)
    idle_duration_seconds: float | None = Field(default=None, ge=0.0)
    total_duration_seconds: float | None = Field(default=None, ge=0.0)
    classification: str | None = Field(default=None, max_length=32)
    status: str = Field(default="RECORDED", max_length=24)
    subject_username: str | None = Field(default=None, max_length=120)
    tab_id: int | None = None
    window_id: int | None = None
    collector: str = Field(default="agent_process", max_length=32)


class ExtensionWebEventCreate(BaseModel):
    event_id: str
    device_id: str
    device_session_id: str | None = Field(default=None, max_length=64)
    browser: str = Field(default="Chrome", min_length=1, max_length=50)
    domain: str | None = Field(default=None, max_length=255)
    url_path: str | None = Field(default=None, max_length=2048)
    full_url: str | None = Field(default=None, max_length=2048)
    url: str | None = Field(default=None, max_length=2048)
    page_title: str | None = Field(default=None, max_length=512)
    visit_id: str | None = Field(default=None, max_length=64)
    event_type: str = Field(default="PAGE_VISIT", max_length=32)
    status: str = Field(default="ACTIVE", max_length=24)
    tab_id: int | None = None
    window_id: int | None = None
    visit_started_at: float | None = None
    last_activity_at: float | None = None
    ended_at: float | None = None
    active_duration_seconds: float | None = Field(default=None, ge=0.0)
    inactive_duration_seconds: float | None = Field(default=None, ge=0.0)
    idle_duration_seconds: float | None = Field(default=None, ge=0.0)
    total_duration_seconds: float | None = Field(default=None, ge=0.0)
    classification: str | None = Field(default=None, max_length=32)
    subject_username: str | None = Field(default=None, max_length=120)
    timestamp: float
    collector: str = Field(default="browser_extension", max_length=32)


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
    previous_file_name: str | None = Field(default=None, max_length=255)
    previous_directory: str | None = Field(default=None, max_length=2048)
    subject_username: str | None = Field(default=None, max_length=120)
    source_mechanism: str = Field(default="watchdog_rdcw", max_length=32)


class WebActivityItem(BaseModel):
    event_id: str
    visit_id: str | None = None
    device_id: str
    lab_id: str | None = None
    lab_name: str | None = None
    device_session_id: str | None = None
    browser: str
    domain: str | None = None
    url_path: str | None = None
    full_url: str | None = None
    page_title: str | None = None
    event_type: str
    visit_started_at: datetime | None = None
    last_activity_at: datetime | None = None
    ended_at: datetime | None = None
    active_duration_seconds: float
    inactive_duration_seconds: float
    idle_duration_seconds: float
    total_duration_seconds: float
    classification: str
    status: str
    subject_username: str | None = None
    tab_id: int | None = None
    window_id: int | None = None
    collector: str
    timestamp: datetime


class WebActivityListResponse(BaseModel):
    items: list[WebActivityItem]
    total: int
    limit: int
    offset: int


class FileActivityItem(BaseModel):
    event_id: str
    device_id: str
    lab_id: str | None = None
    lab_name: str | None = None
    device_session_id: str
    timestamp: datetime
    operation: str
    file_name: str
    file_extension: str
    directory: str
    process_name: str | None = None
    previous_file_name: str | None = None
    previous_directory: str | None = None
    subject_username: str | None = None
    source_mechanism: str


class FileActivityListResponse(BaseModel):
    items: list[FileActivityItem]
    total: int
    limit: int
    offset: int


class DomainAnalyticsRow(BaseModel):
    domain: str
    visits: int
    active_duration_seconds: float
    total_duration_seconds: float
    classification: str


class ClassificationBreakdownRow(BaseModel):
    classification: str
    visits: int
    active_duration_seconds: float


class TrendBucketRow(BaseModel):
    bucket: str
    academic_seconds: float
    non_academic_seconds: float
    other_seconds: float
    total_active_seconds: float
    visits: int
    file_events: int


class FileActivitySummary(BaseModel):
    total_events: int
    creates: int
    modifies: int
    renames: int
    deletes: int
    top_extensions: list[dict[str, object]]
    top_workstations: list[dict[str, object]]


class PolicyDisclosureSummary(BaseModel):
    monitoring_active: bool
    capture_full_url: bool
    privacy_excluded_domains: list[str]
    incognito_excluded: bool = True
    screenshots_disabled: bool = True
    keylogging_disabled: bool = True
    retention_days: dict[str, int]
    restricted_domains_count: int


class MonitoringAnalyticsResponse(BaseModel):
    total_browsing_seconds: float
    academic_seconds: float
    productivity_seconds: float
    non_academic_seconds: float
    restricted_seconds: float
    neutral_seconds: float
    idle_seconds: float
    total_visits: int
    most_visited_websites: list[DomainAnalyticsRow]
    top_websites_by_active_duration: list[DomainAnalyticsRow]
    classification_breakdown: list[ClassificationBreakdownRow]
    file_activity_summary: FileActivitySummary
    daily_trends: list[TrendBucketRow]
    weekly_trends: list[TrendBucketRow]
    policy_disclosure: PolicyDisclosureSummary
