from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime


@dataclass(frozen=True)
class LabeledSample:
    timestamp: datetime
    session_id: str
    device_id: str
    cpu_mean: float
    cpu_max: float
    cpu_std: float
    memory_mean: float
    memory_max: float
    disk_activity: float
    network_activity: float
    idle_seconds: int
    application_category: str
    application_duration: int
    presence_state: str
    workload_state: str
    schedule_state: str
    time_of_day: int
    day_of_week: int
    label: str
    label_source: str
    label_timestamp: datetime

    def to_dict(self) -> dict[str, object]:
        return asdict(self)
