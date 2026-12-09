from dataclasses import dataclass, field
import ipaddress
import os
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv


def backend_url_uses_secure_transport(backend_url: str) -> bool:
    parsed = urlparse(backend_url)
    if not parsed.hostname:
        return False
    if parsed.scheme == "https":
        return True
    if parsed.scheme != "http":
        return False
    hostname = parsed.hostname.lower().rstrip(".")
    if hostname == "localhost":
        return True
    try:
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


def validate_dashboard_login_url(login_url: str) -> str:
    parsed = urlparse(login_url)
    if (
        not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path.rstrip("/") != "/login"
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(
            "dashboard_login_url must be a /login URL without credentials, query, or fragment"
        )
    if not backend_url_uses_secure_transport(login_url):
        raise ValueError(
            "dashboard_login_url must use HTTPS except for loopback hosts"
        )
    return login_url


@dataclass(frozen=True)
class AgentConfig:
    device_id: str
    pc_number: str
    device_name: str
    lab_name: str
    backend_url: str
    telemetry_interval: float
    mode_selection_timeout: float
    buffer_max_events: int
    log_level: str
    buffer_path: Path
    device_token_path: Path | None = None
    enrollment_code_path: Path | None = None
    web_monitor_enabled: bool = False
    file_monitor_enabled: bool = False
    file_monitor_paths: tuple[Path, ...] = ()
    file_monitor_excludes: tuple[str, ...] = ()
    application_monitor_enabled: bool = True
    typed_content_enabled: bool = False
    shutdown_enabled: bool = False
    shutdown_warning_seconds: int = 60
    voice_enabled: bool = False
    voice_repeat_interval: int = 15
    shutdown_execution_enabled: bool = False
    webcam_presence_enabled: bool = False
    webcam_index: int = 0
    heartbeat_interval: float = 5.0
    heartbeat_timeout: float = 30.0
    admin_access_attempt_ttl_seconds: int = 300
    dashboard_login_url: str = "http://localhost:5173/login"
    enforcement_enabled: bool = False
    session_monitor_enabled: bool = True
    vision_enabled: bool = False
    vision_interval: float = 5.0
    vision_detector: str = ""
    vision_camera_index: int = 0
    ca_bundle: str = ""
    browser_bridge_enabled: bool = True
    browser_bridge_port: int = 8765
    agent_token: str = field(default="", repr=False)

    @classmethod
    def from_environment(cls, env_file: str | Path | None = None) -> "AgentConfig":
        if env_file:
            load_dotenv(env_file, override=False)
        else:
            default_env = Path(__file__).resolve().parents[3] / ".env"
            if default_env.exists():
                load_dotenv(default_env, override=False)
        def read_bool(name: str, default: bool = False) -> bool:
            return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}

        def read_paths(name: str) -> tuple[Path, ...]:
            return tuple(Path(item.strip()) for item in os.getenv(name, "").split(",") if item.strip())

        try:
            access_attempt_ttl = int(os.getenv("SMARTLAB_ACCESS_ATTEMPT_TTL_SECONDS", "300"))
        except ValueError:
            access_attempt_ttl = 300

        buffer_path = Path(os.getenv("SMARTLAB_BUFFER_PATH", "agent/data/events.jsonl"))
        config = cls(
            device_id=os.getenv("SMARTLAB_DEVICE_ID", "PC-01"),
            pc_number=os.getenv("SMARTLAB_PC_NUMBER", "PC-01"),
            device_name=os.getenv("SMARTLAB_DEVICE_NAME", os.getenv("COMPUTERNAME", "PC-01")),
            lab_name=os.getenv("SMARTLAB_LAB_NAME", "LAB-01"),
            backend_url=os.getenv("SMARTLAB_BACKEND_URL", "http://localhost:8000").rstrip("/"),
            telemetry_interval=max(0.5, float(os.getenv("SMARTLAB_TELEMETRY_INTERVAL", "5"))),
            mode_selection_timeout=max(1.0, float(os.getenv("SMARTLAB_MODE_SELECTION_TIMEOUT", "15"))),
            buffer_max_events=max(1, int(os.getenv("SMARTLAB_BUFFER_MAX_EVENTS", "1000"))),
            log_level=os.getenv("SMARTLAB_LOG_LEVEL", "INFO").upper(),
            buffer_path=buffer_path,
            device_token_path=Path(
                os.getenv("SMARTLAB_DEVICE_TOKEN_PATH", "").strip()
                or str(buffer_path.parent / "device.token")
            ),
            enrollment_code_path=Path(
                os.getenv("SMARTLAB_DEVICE_ENROLLMENT_CODE_PATH", "").strip()
                or str(buffer_path.parent / "enrollment.code")
            ),
            web_monitor_enabled=read_bool("SMARTLAB_WEB_MONITOR_ENABLED"),
            file_monitor_enabled=read_bool("SMARTLAB_FILE_MONITOR_ENABLED"),
            file_monitor_paths=read_paths("SMARTLAB_FILE_MONITOR_PATHS"),
            file_monitor_excludes=tuple(item.strip() for item in os.getenv("SMARTLAB_FILE_MONITOR_EXCLUDE", "").split(",") if item.strip()),
            application_monitor_enabled=read_bool("SMARTLAB_APPLICATION_MONITOR_ENABLED", True),
            typed_content_enabled=read_bool("SMARTLAB_TYPED_CONTENT_ENABLED"),
            shutdown_enabled=read_bool("SMARTLAB_SHUTDOWN_ENABLED", False),
            shutdown_warning_seconds=max(1, int(os.getenv("SMARTLAB_SHUTDOWN_WARNING_SECONDS", "60"))),
            voice_enabled=read_bool("SMARTLAB_VOICE_ENABLED", False),
            voice_repeat_interval=max(1, int(os.getenv("SMARTLAB_VOICE_REPEAT_INTERVAL", "15"))),
            shutdown_execution_enabled=read_bool("SMARTLAB_SHUTDOWN_EXECUTION_ENABLED", False),
            webcam_presence_enabled=read_bool("SMARTLAB_WEBCAM_PRESENCE_ENABLED", False),
            webcam_index=int(os.getenv("SMARTLAB_WEBCAM_INDEX", "0")),
            heartbeat_interval=max(0.5, float(os.getenv("SMARTLAB_HEARTBEAT_INTERVAL", "5"))),
            heartbeat_timeout=max(1.0, float(os.getenv("SMARTLAB_HEARTBEAT_TIMEOUT", "30"))),
            admin_access_attempt_ttl_seconds=max(1, access_attempt_ttl),
            dashboard_login_url=os.getenv(
                "SMARTLAB_DASHBOARD_LOGIN_URL",
                "http://localhost:5173/login",
            ).strip(),
            enforcement_enabled=read_bool("SMARTLAB_ENFORCEMENT_ENABLED", False),
            session_monitor_enabled=read_bool("SMARTLAB_SESSION_MONITOR_ENABLED", True),
            vision_enabled=read_bool("SMARTLAB_VISION_ENABLED", False),
            vision_interval=max(1.0, float(os.getenv("SMARTLAB_VISION_INTERVAL", "5"))),
            vision_detector=os.getenv("SMARTLAB_VISION_DETECTOR", "").strip(),
            vision_camera_index=max(0, int(os.getenv("SMARTLAB_VISION_CAMERA_INDEX", "0"))),
            ca_bundle=os.getenv("SMARTLAB_CA_BUNDLE", "").strip(),
            browser_bridge_enabled=read_bool("SMARTLAB_BROWSER_BRIDGE_ENABLED", True),
            browser_bridge_port=int(os.getenv("SMARTLAB_BROWSER_BRIDGE_PORT", "8765")),
            agent_token=os.getenv("SMARTLAB_AGENT_TOKEN", "").strip(),
        )
        config.validate()
        return config

    def validate(self) -> None:
        for name, value in (("device_id", self.device_id), ("pc_number", self.pc_number), ("lab_name", self.lab_name)):
            if not value.strip():
                raise ValueError(f"{name} must not be empty")
        parsed = urlparse(self.backend_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("backend_url must be an http or https URL")
        if not backend_url_uses_secure_transport(self.backend_url):
            raise ValueError("backend_url must use HTTPS except for loopback hosts")
        if self.telemetry_interval <= 0 or self.buffer_max_events <= 0 or self.mode_selection_timeout <= 0:
            raise ValueError("intervals, timeout, and buffer maximum must be positive")
        if self.heartbeat_interval <= 0 or self.heartbeat_timeout <= self.heartbeat_interval:
            raise ValueError("heartbeat_interval must be positive and heartbeat_timeout must exceed heartbeat_interval")
        if self.admin_access_attempt_ttl_seconds <= 0:
            raise ValueError("admin_access_attempt_ttl_seconds must be positive")
        if self.ca_bundle and not Path(self.ca_bundle).is_file():
            raise ValueError("SMARTLAB_CA_BUNDLE must point to a certificate file")
        if not self.buffer_path.name:
            raise ValueError("buffer_path must name a file")
        if self.file_monitor_enabled and not self.file_monitor_paths:
            raise ValueError("file_monitor_paths must be configured when file monitoring is enabled")
        if self.typed_content_enabled:
            raise ValueError("typed content monitoring requires an explicit authorization mechanism")
        if self.shutdown_warning_seconds <= 0 or self.voice_repeat_interval <= 0:
            raise ValueError("shutdown warning and voice repeat intervals must be positive")
        if self.browser_bridge_port < 0 or self.browser_bridge_port > 65535:
            raise ValueError("browser_bridge_port must be between 0 and 65535")
