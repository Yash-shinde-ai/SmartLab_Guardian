import os
import threading
from datetime import datetime

from .presence import BasePresenceProvider, PresenceState, PresenceProviderType, now_utc


class SimulatedPresenceProvider(BasePresenceProvider):
    provider_name = "SIMULATED"
    provider_type = PresenceProviderType.SIMULATED
    is_real_sensor = False

    def __init__(self, initial_state: PresenceState = PresenceState.UNKNOWN, enabled: bool | None = None) -> None:
        self.enabled = enabled if enabled is not None else os.getenv("SMARTLAB_PRESENCE_SIMULATOR", "1") == "1"
        self._state = initial_state if self.enabled else PresenceState.UNKNOWN
        self._timestamp = now_utc()
        self._lock = threading.Lock()

    def set_state(self, state: PresenceState) -> None:
        if not self.enabled:
            raise RuntimeError("presence simulator is disabled")
        with self._lock:
            self._state = PresenceState(state)
            self._timestamp = now_utc()

    def get_state(self) -> PresenceState:
        with self._lock:
            return self._state

    def get_confidence(self) -> float | None:
        return None

    def get_timestamp(self) -> datetime:
        with self._lock:
            return self._timestamp