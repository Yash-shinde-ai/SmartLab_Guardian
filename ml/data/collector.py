from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import csv
import time
from typing import Any, Callable

from agent.app.core.workload import WorkloadDetector, WorkloadSignal
from agent.app.monitoring.activity import UserActivityMonitor
from agent.app.monitoring.presence import PresenceState
from agent.app.monitoring.presence_simulator import SimulatedPresenceProvider
from agent.app.monitoring.telemetry import SystemTelemetry
from ml.features.feature_extractor import FeatureExtractor

VALID_LABELS = {"ACTIVE", "IDLE", "BACKGROUND_WORK", "LIKELY_UNUSED"}
DEFAULT_DATASET_VERSION = "v1"
DEFAULT_FEATURE_SCHEMA_VERSION = "v1"


@dataclass(frozen=True)
class CollectionConfig:
    label: str
    duration_seconds: int = 60
    interval_seconds: int = 5
    dataset_version: str = DEFAULT_DATASET_VERSION
    feature_schema_version: str = DEFAULT_FEATURE_SCHEMA_VERSION
    device_id: str = "local-device"
    presence_source: str = "SIMULATED"


class DatasetCollector:
    """Collect privacy-safe telemetry samples from the real workstation.

    This utility is intentionally development-only and never executes shutdown or
    policy changes. It only produces labeled feature rows for downstream model
    training and validation.
    """

    def __init__(
        self,
        telemetry_provider: Any | None = None,
        activity_provider: Any | None = None,
        device_id: str = "local-device",
        presence_source: str = "SIMULATED",
        dataset_version: str = DEFAULT_DATASET_VERSION,
        feature_schema_version: str = DEFAULT_FEATURE_SCHEMA_VERSION,
    ) -> None:
        self.telemetry_provider = telemetry_provider or SystemTelemetry()
        self.activity_provider = activity_provider or UserActivityMonitor()
        self.device_id = device_id
        self.presence_source = presence_source
        self.dataset_version = dataset_version
        self.feature_schema_version = feature_schema_version
        self.presence_provider = SimulatedPresenceProvider(enabled=True)

    def build_presence_state(self, label: str) -> PresenceState:
        if label == "LIKELY_UNUSED":
            return PresenceState.ABSENT
        return PresenceState.PRESENT

    def make_label_source(self, label: str) -> str:
        return "RULE_LABELED" if label == "LIKELY_UNUSED" else "HUMAN_LABELED"

    def collect_single(self, label: str, session_id: str | None = None) -> dict[str, Any]:
        if label not in VALID_LABELS:
            raise ValueError(f"Unsupported label: {label}")

        presence_state = self.build_presence_state(label)
        self.presence_provider.set_state(presence_state)

        telemetry = self.telemetry_provider.collect()
        activity = self.activity_provider.current_state()
        workload_state = self._classify_workload(telemetry)

        feature_payload = {
            "cpu_mean": float(telemetry.cpu_percent),
            "cpu_max": float(telemetry.cpu_percent),
            "cpu_std": 0.0,
            "memory_mean": float(telemetry.memory_percent),
            "memory_max": float(telemetry.memory_percent),
            "disk_activity": float(telemetry.disk_percent),
            "network_activity": float(max(telemetry.bytes_sent, telemetry.bytes_received) / 1024.0),
            "idle_seconds": int(activity.idle_seconds or 0),
            "application_category": "productive" if label in {"ACTIVE", "BACKGROUND_WORK"} else "idle",
            "application_duration": int(max(1, int(activity.idle_seconds or 0) // 2)),
            "presence_state": presence_state.value,
            "workload_state": workload_state.value,
            "schedule_state": "POST_SCHEDULE" if label == "LIKELY_UNUSED" else "ACTIVE_SCHEDULE",
            "time_of_day": int(datetime.now(timezone.utc).hour),
            "day_of_week": int(datetime.now(timezone.utc).weekday()),
        }
        features = FeatureExtractor().extract(feature_payload)
        timestamp = datetime.now(timezone.utc)

        record = {
            "timestamp": timestamp.isoformat(),
            "session_id": session_id or f"session-{timestamp.strftime('%Y%m%d%H%M%S')}",
            "device_id": self.device_id,
            "label": label,
            "label_source": self.make_label_source(label),
            "label_timestamp": timestamp.isoformat(),
            "presence_source": self.presence_source,
            "dataset_version": self.dataset_version,
            "feature_schema_version": self.feature_schema_version,
            **features.to_dict(),
        }
        return record

    def collect_for_duration(self, label: str, duration_seconds: int, interval_seconds: int, output_path: str | Path | None = None) -> list[dict[str, Any]]:
        if duration_seconds <= 0:
            raise ValueError("duration_seconds must be positive")
        if interval_seconds <= 0:
            raise ValueError("interval_seconds must be positive")

        session_id = f"dataset-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{label.lower()}"
        rows: list[dict[str, Any]] = []
        started_at = time.monotonic()
        while time.monotonic() - started_at < duration_seconds:
            rows.append(self.collect_single(label, session_id=session_id))
            time.sleep(interval_seconds)

        if output_path is not None:
            output_path = Path(output_path)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            self.write_csv(rows, output_path)

        return rows

    def write_csv(self, rows: list[dict[str, Any]], output_path: str | Path) -> None:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        fieldnames = [
            "timestamp",
            "session_id",
            "device_id",
            "label",
            "label_source",
            "label_timestamp",
            "presence_source",
            "dataset_version",
            "feature_schema_version",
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
        ]
        with output_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            for row in rows:
                writer.writerow({key: row.get(key, "") for key in fieldnames})

    def _classify_workload(self, telemetry: Any) -> Any:
        detector = WorkloadDetector({"python.exe"})
        signal = WorkloadSignal(
            process_name="python.exe",
            cpu_percent=float(telemetry.cpu_percent),
            memory_percent=float(telemetry.memory_percent),
            disk_percent=float(telemetry.disk_percent),
            process_known=True,
        )
        return detector.classify(signal)
