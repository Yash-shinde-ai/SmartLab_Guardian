from __future__ import annotations

from dataclasses import dataclass, asdict


@dataclass(frozen=True)
class WorkstationFeatures:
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

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


class FeatureExtractor:
    """Deterministic, privacy-safe feature extraction for workstation state inference."""

    FEATURE_NAMES = (
        "cpu_mean",
        "cpu_max",
        "cpu_std",
        "memory_mean",
        "memory_max",
        "disk_activity",
        "network_activity",
        "idle_seconds",
        "application_category",
        "application_duration",
        "presence_state",
        "workload_state",
        "schedule_state",
        "time_of_day",
        "day_of_week",
    )

    def extract(self, payload: dict[str, object]) -> WorkstationFeatures:
        values = {name: payload.get(name) for name in self.FEATURE_NAMES}

        for key in ("cpu_mean", "cpu_max", "cpu_std", "memory_mean", "memory_max", "disk_activity", "network_activity"):
            if values[key] is None:
                raise ValueError(f"Missing required feature: {key}")

        if not isinstance(values["application_category"], str):
            raise ValueError("application_category must be a string")
        if not isinstance(values["presence_state"], str):
            raise ValueError("presence_state must be a string")
        if not isinstance(values["workload_state"], str):
            raise ValueError("workload_state must be a string")
        if not isinstance(values["schedule_state"], str):
            raise ValueError("schedule_state must be a string")

        return WorkstationFeatures(
            cpu_mean=float(values["cpu_mean"]),
            cpu_max=float(values["cpu_max"]),
            cpu_std=float(values["cpu_std"]),
            memory_mean=float(values["memory_mean"]),
            memory_max=float(values["memory_max"]),
            disk_activity=float(values["disk_activity"]),
            network_activity=float(values["network_activity"]),
            idle_seconds=int(values["idle_seconds"]),
            application_category=str(values["application_category"]),
            application_duration=int(values["application_duration"]),
            presence_state=str(values["presence_state"]),
            workload_state=str(values["workload_state"]),
            schedule_state=str(values["schedule_state"]),
            time_of_day=int(values["time_of_day"]),
            day_of_week=int(values["day_of_week"]),
        )
