from datetime import datetime
from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


class PresenceDiagnosticsReport(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    device_id: str = Field(..., min_length=1, max_length=100)
    status: Literal["PRESENT", "NO_PERSON_DETECTED", "UNKNOWN"] = Field(
        ..., description="Must be one of: PRESENT, NO_PERSON_DETECTED, UNKNOWN"
    )
    timestamp: datetime
    detector_name: str = Field(default="MediaPipe BlazePose Person Detector", max_length=150)
    model_version: Optional[str] = Field(
        default="person_detection_mediapipe_2023mar.onnx (2023mar)", max_length=150
    )
    inference_latency_ms: Optional[float] = Field(default=None, ge=0.0)
    detection_count: int = Field(default=0, ge=0)
    confidence_score: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Uncalibrated detector score (sigmoid output), NOT an absolute probability",
    )
    error_code: Optional[str] = Field(default=None, max_length=100)
    diagnostics_note: Optional[str] = Field(default=None, max_length=1000)
    camera_available: bool = False
    controls_shutdown: bool = Field(
        default=False, description="Strictly False - diagnostics cannot control shutdowns"
    )

    @field_validator("controls_shutdown")
    @classmethod
    def validate_never_controls_shutdown(cls, v: bool) -> bool:
        if v is not False:
            raise ValueError("controls_shutdown must strictly be False for diagnostics-only presence.")
        return False


class PresenceDiagnosticsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    device_id: str
    pc_number: str
    lab_id: Optional[str] = None
    lab_name: str
    status: str  # PRESENT, NO_PERSON_DETECTED, or UNKNOWN
    monitoring_enabled: bool = True
    timestamp: datetime
    detector_name: str
    model_version: Optional[str] = None
    inference_latency_ms: Optional[float] = None
    detection_count: int = 0
    confidence_score: Optional[float] = None
    confidence_description: str = "Uncalibrated detector output score (0.0 to 1.0); not an absolute probability"
    error_code: Optional[str] = None
    diagnostics_note: Optional[str] = None
    camera_available: bool = False
    is_stale: bool = False
    last_updated_seconds_ago: float = 0.0
    last_successful_observation_at: Optional[datetime] = None
    last_successful_status: Optional[str] = None
    controls_shutdown: bool = False
    disclaimer: str = (
        "EXPERIMENTAL DIAGNOSTICS ONLY: This presence evaluation is isolated and strictly diagnostics-only. "
        "It does not trigger, authorize, or execute workstation shutdowns."
    )
