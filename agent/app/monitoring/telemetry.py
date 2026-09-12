from dataclasses import asdict, dataclass
import time

import psutil


@dataclass(frozen=True)
class TelemetrySnapshot:
    collected_at: float
    cpu_percent: float
    memory_percent: float
    disk_percent: float
    bytes_sent: int
    bytes_received: int
    uptime_seconds: float

    def as_dict(self) -> dict[str, float | int]:
        return asdict(self)


class SystemTelemetry:
    def collect(self) -> TelemetrySnapshot:
        disk = psutil.disk_usage("/")
        network = psutil.net_io_counters()
        boot_time = psutil.boot_time()
        return TelemetrySnapshot(
            collected_at=time.time(),
            cpu_percent=psutil.cpu_percent(interval=None),
            memory_percent=psutil.virtual_memory().percent,
            disk_percent=disk.percent,
            bytes_sent=network.bytes_sent,
            bytes_received=network.bytes_recv,
            uptime_seconds=max(0.0, time.time() - boot_time),
        )
