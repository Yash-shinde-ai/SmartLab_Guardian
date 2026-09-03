from dataclasses import dataclass
from enum import StrEnum


class WorkloadState(StrEnum):
    NO_SIGNIFICANT_WORKLOAD = "NO_SIGNIFICANT_WORKLOAD"
    ACTIVE_WORKLOAD = "ACTIVE_WORKLOAD"
    BACKGROUND_WORKLOAD = "BACKGROUND_WORKLOAD"
    UNKNOWN_WORKLOAD = "UNKNOWN_WORKLOAD"


@dataclass(frozen=True)
class WorkloadSignal:
    process_name: str | None = None
    cpu_percent: float | None = None
    memory_percent: float | None = None
    disk_percent: float | None = None
    process_known: bool = True


class WorkloadDetector:
    def __init__(self, protected_processes: set[str] | None = None) -> None:
        self.protected_processes = {name.lower() for name in (protected_processes or set())}

    def classify(self, signal: WorkloadSignal) -> WorkloadState:
        if not signal.process_known:
            return WorkloadState.UNKNOWN_WORKLOAD
        if not signal.process_name:
            return WorkloadState.NO_SIGNIFICANT_WORKLOAD
        process = signal.process_name.lower()
        if process not in self.protected_processes:
            return WorkloadState.NO_SIGNIFICANT_WORKLOAD
        if signal.cpu_percent is None and signal.disk_percent is None:
            return WorkloadState.UNKNOWN_WORKLOAD
        active = (signal.cpu_percent or 0) >= 20 or (signal.disk_percent or 0) >= 20
        return WorkloadState.BACKGROUND_WORKLOAD if active else WorkloadState.ACTIVE_WORKLOAD