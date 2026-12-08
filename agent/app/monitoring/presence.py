from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from typing import Protocol


class PresenceState(StrEnum):
    PRESENT = "PRESENT"
    ABSENT = "ABSENT"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class PresenceReading:
    state: PresenceState
    timestamp: datetime
    confidence: float | None = None
    provider_name: str = "unknown"


class PresenceProvider(Protocol):
    def get_state(self) -> PresenceState: ...
    def get_confidence(self) -> float | None: ...
    def get_timestamp(self) -> datetime: ...

    def read_presence(self) -> PresenceReading:
        ...


class BasePresenceProvider:
    provider_name = "unknown"

    def read_presence(self) -> PresenceReading:
        return PresenceReading(
            self.get_state(),
            self.get_timestamp(),
            self.get_confidence(),
            self.provider_name,
        )


class UnavailablePresenceProvider(BasePresenceProvider):
    def get_state(self) -> PresenceState:
        return PresenceState.UNKNOWN

    def get_confidence(self) -> float | None:
        return None

    def get_timestamp(self) -> datetime:
        return now_utc()


def now_utc() -> datetime:
    return datetime.now(timezone.utc)
