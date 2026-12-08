from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from typing import Protocol, Type


class PresenceState(StrEnum):
    PRESENT = "PRESENT"
    ABSENT = "ABSENT"
    UNKNOWN = "UNKNOWN"


class PresenceProviderType(StrEnum):
    SIMULATED = "SIMULATED"
    WEBCAM = "WEBCAM"
    CUSTOM_PHYSICAL = "CUSTOM_PHYSICAL"
    UNKNOWN = "UNKNOWN"


class SensorHealthStatus(StrEnum):
    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"
    UNAVAILABLE = "UNAVAILABLE"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    FAILED_FRAME_CAPTURE = "FAILED_FRAME_CAPTURE"
    STALE_DATA = "STALE_DATA"
    LOW_QUALITY = "LOW_QUALITY"
    UNCERTAIN_DETECTION = "UNCERTAIN_DETECTION"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class PresenceReading:
    state: PresenceState
    timestamp: datetime
    confidence: float | None = None
    provider_name: str = "unknown"
    provider_type: PresenceProviderType = PresenceProviderType.UNKNOWN
    health_status: SensorHealthStatus = SensorHealthStatus.HEALTHY
    is_real_sensor: bool = False

    def __post_init__(self) -> None:
        # Fail-closed enforcement:
        # Camera permission denial, unavailable camera, failed frame capture, stale frames,
        # poor image quality, degraded health, or uncertain detections MUST produce UNKNOWN rather than ABSENT/PRESENT.
        if self.health_status != SensorHealthStatus.HEALTHY and self.state != PresenceState.UNKNOWN:
            object.__setattr__(self, "state", PresenceState.UNKNOWN)


class PresenceProvider(Protocol):
    def get_state(self) -> PresenceState: ...
    def get_confidence(self) -> float | None: ...
    def get_timestamp(self) -> datetime: ...
    def read_presence(self) -> PresenceReading: ...


class BasePresenceProvider:
    provider_name: str = "unknown"
    provider_type: PresenceProviderType = PresenceProviderType.UNKNOWN
    is_real_sensor: bool = False

    def get_state(self) -> PresenceState:
        return PresenceState.UNKNOWN

    def get_confidence(self) -> float | None:
        return None

    def get_timestamp(self) -> datetime:
        return now_utc()

    def get_presence(self) -> PresenceState:
        """Alias for get_state to ensure compatibility."""
        return self.get_state()

    def is_healthy(self) -> bool:
        return self.get_health_status() == SensorHealthStatus.HEALTHY

    def get_health_status(self) -> SensorHealthStatus:
        return SensorHealthStatus.HEALTHY

    def read_presence(self) -> PresenceReading:
        return PresenceReading(
            state=self.get_state(),
            timestamp=self.get_timestamp(),
            confidence=self.get_confidence(),
            provider_name=self.provider_name,
            provider_type=self.provider_type,
            health_status=self.get_health_status(),
            is_real_sensor=self.is_real_sensor,
        )


class PresenceValidator:
    """Explicitly validates presence providers against an approved whitelist of classes/types and health checks.
    
    Prevents trusting arbitrary provider-name strings as proof of real sensor availability.
    """
    _approved_classes: set[Type[BasePresenceProvider]] = set()
    _approved_types: set[PresenceProviderType] = set()

    @classmethod
    def register_approved_provider_class(
        cls,
        provider_cls: Type[BasePresenceProvider],
        provider_type: PresenceProviderType,
    ) -> None:
        """Explicitly registers an approved physical sensor provider class (e.g. a future LaptopWebcamPresenceProvider)."""
        if not issubclass(provider_cls, BasePresenceProvider):
            raise TypeError(f"{provider_cls} must subclass BasePresenceProvider")
        if (
            provider_type == PresenceProviderType.SIMULATED
            or getattr(provider_cls, "provider_type", None) == PresenceProviderType.SIMULATED
            or provider_cls.__name__ == "SimulatedPresenceProvider"
        ):
            raise ValueError("Cannot register simulated provider class as approved real sensor")
        cls._approved_classes.add(provider_cls)
        cls._approved_types.add(provider_type)

    @classmethod
    def unregister_approved_provider_class(cls, provider_cls: Type[BasePresenceProvider]) -> None:
        cls._approved_classes.discard(provider_cls)

    @classmethod
    def clear_approved_provider_classes(cls) -> None:
        cls._approved_classes.clear()
        cls._approved_types.clear()

    @classmethod
    def validate_provider_authorization(
        cls,
        provider: BasePresenceProvider | None,
        reading: PresenceReading | None,
    ) -> tuple[bool, str]:
        """Validates that a presence provider and its reading are authorized, healthy, and a genuine physical sensor."""
        if provider is None:
            return False, "MISSING_PRESENCE_PROVIDER_INSTANCE"

        # 1. Reject simulated providers unconditionally
        if getattr(provider, "provider_type", None) == PresenceProviderType.SIMULATED or getattr(provider, "provider_name", "") == "SIMULATED":
            return False, "SIMULATED_PROVIDER_CANNOT_AUTHORIZE_SHUTDOWN"

        if not getattr(provider, "is_real_sensor", False):
            return False, "PROVIDER_NOT_MARKED_AS_REAL_SENSOR"

        # 2. Must be an explicitly approved implementation class (cannot spoof with just a string!)
        if type(provider) not in cls._approved_classes:
            return False, f"UNAPPROVED_PROVIDER_IMPLEMENTATION:{type(provider).__name__}"

        # 3. Provider health check
        try:
            if not provider.is_healthy():
                return False, f"PROVIDER_UNHEALTHY:{provider.get_health_status()}"
        except Exception as e:
            return False, f"PROVIDER_HEALTH_CHECK_EXCEPTION:{type(e).__name__}"

        # 4. Reading validation
        if reading is None:
            return False, "MISSING_PRESENCE_READING"

        if not reading.is_real_sensor:
            return False, "READING_NOT_FROM_REAL_SENSOR"

        if reading.provider_type not in cls._approved_types:
            return False, f"UNAPPROVED_READING_TYPE:{reading.provider_type}"

        if reading.health_status != SensorHealthStatus.HEALTHY:
            return False, f"READING_UNHEALTHY:{reading.health_status}"

        # 5. Reading timestamp freshness (presence readings must be fresh, within 30s)
        now = datetime.now(timezone.utc)
        age = (now - reading.timestamp).total_seconds()
        if age > 30.0 or age < -5.0:
            return False, f"STALE_PRESENCE_READING:{int(age)}s"

        return True, "AUTHORIZED"


class UnavailablePresenceProvider(BasePresenceProvider):
    def get_state(self) -> PresenceState:
        return PresenceState.UNKNOWN

    def get_confidence(self) -> float | None:
        return None

    def get_timestamp(self) -> datetime:
        return now_utc()


def now_utc() -> datetime:
    return datetime.now(timezone.utc)
