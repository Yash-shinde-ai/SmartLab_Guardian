from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .validator import write_dataset_csv


@dataclass(frozen=True)
class DatasetSummary:
    samples: int
    sessions: int
    class_distribution: dict[str, int]


class DatasetStore:
    """Simple dataset storage helper for CSV-backed training data."""

    def __init__(self, base_dir: str | Path) -> None:
        self.base_dir = Path(base_dir)
        self.raw_dir = self.base_dir / "raw"
        self.processed_dir = self.base_dir / "processed"
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self.processed_dir.mkdir(parents=True, exist_ok=True)

    def save_raw(self, rows: Iterable[dict[str, object]], filename: str) -> Path:
        target = self.raw_dir / filename
        write_dataset_csv(list(rows), target, overwrite=True)
        return target

    def summarize(self, rows: Iterable[dict[str, object]]) -> DatasetSummary:
        rows = list(rows)
        distribution = {label: 0 for label in ("ACTIVE", "IDLE", "BACKGROUND_WORK", "LIKELY_UNUSED")}
        sessions: set[str] = set()
        for row in rows:
            label = str(row.get("label", "")).upper()
            if label in distribution:
                distribution[label] += 1
            sessions.add(str(row.get("session_id", "unknown-session")))
        return DatasetSummary(samples=len(rows), sessions=len(sessions), class_distribution=distribution)
