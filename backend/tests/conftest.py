import os
import tempfile
import uuid
import json
import threading
from pathlib import Path
from urllib.parse import urlparse

import pytest
import httpx


_TEST_DB_PATH: Path | None = None
_DEVICE_TOKENS: dict[str, str] = {}
_DEVICE_TOKENS_LOCK = threading.Lock()
_TEST_ENROLLMENT_KEY = "test-only-enrollment-key-for-isolated-suite"


def _request_device_id(url: str, json_payload: object) -> str | None:
    if isinstance(json_payload, dict):
        device_id = json_payload.get("device_id")
        if isinstance(device_id, str) and device_id:
            return device_id
    try:
        parsed = urlparse(str(url))
        segments = parsed.path.strip("/").split("/")
        if "device-sessions" in segments:
            index = segments.index("device-sessions")
            if index + 1 < len(segments):
                session_id = segments[index + 1]
                try:
                    from backend.app.core.database import SessionLocal
                    from backend.app.models.models import DeviceSession
                    with SessionLocal() as db:
                        session = db.get(DeviceSession, session_id)
                        if session is not None:
                            return session.device_id
                except Exception:
                    pass
        if "access-attempt" in segments:
            index = segments.index("access-attempt")
            if index + 1 < len(segments):
                event_id = segments[index + 1]
                try:
                    from backend.app.core.database import SessionLocal
                    from backend.app.models.models import AdminAccessEvent
                    with SessionLocal() as db:
                        event = db.get(AdminAccessEvent, event_id)
                        if event is not None and event.device_id:
                            return event.device_id
                except Exception:
                    pass
        if "devices" in segments:
            index = segments.index("devices")
            if index + 1 < len(segments):
                candidate = segments[index + 1]
                if candidate and candidate != "register":
                    return candidate
    except (TypeError, ValueError):
        pass
    return None


def _should_inject_device_token(request_fspath: object) -> bool:
    return Path(str(request_fspath)).name not in {
        "test_api_shutdown.py",
        "test_device_auth.py",
        "test_agent_credentials.py",
    }


def _device_has_registered_token(device_id: str) -> bool:
    try:
        from backend.app.core.database import SessionLocal
        from backend.app.models.models import Device

        with SessionLocal() as session:
            device = session.get(Device, device_id)
            return bool(device is not None and device.device_token_hash)
    except Exception:
        return True


def _inject_device_token(
    headers: object,
    device_id: str | None,
    request_fspath: object = "",
    url: str = "",
) -> dict[str, str]:
    result = dict(headers or {})
    if not _should_inject_device_token(request_fspath):
        return result
    if "X-Device-Token" not in result and device_id:
        is_register = str(url).rstrip("/").endswith("/api/v1/devices/register")
        with _DEVICE_TOKENS_LOCK:
            token = _DEVICE_TOKENS.get(device_id)
        if token and is_register and not _device_has_registered_token(device_id):
            with _DEVICE_TOKENS_LOCK:
                _DEVICE_TOKENS.pop(device_id, None)
            token = None
        if token:
            result["X-Device-Token"] = token
    return result


def _capture_registration_token(url: str, response: httpx.Response) -> None:
    if str(url).rstrip("/").endswith("/api/v1/devices/register") and response.status_code == 200:
        try:
            body = response.json()
        except (json.JSONDecodeError, AttributeError):
            return
        device_id = body.get("device_id")
        token = body.get("device_token")
        if isinstance(device_id, str) and isinstance(token, str) and token:
            with _DEVICE_TOKENS_LOCK:
                _DEVICE_TOKENS[device_id] = token


def _should_inject_enrollment_key(request_fspath: object, url: str, headers: dict[str, str]) -> bool:
    if not str(url).rstrip("/").endswith("/api/v1/devices/register"):
        return False
    if Path(str(request_fspath)).name in {"test_device_auth.py", "test_agent_credentials.py"}:
        return False
    if os.getenv("SMARTLAB_ENV", "development").strip().lower() == "production":
        return False
    if os.getenv("SMARTLAB_AGENT_TOKENS", "").strip() not in ("", "{}"):
        return False
    return not any(
        name.lower() in {"x-enrollment-key", "x-smartlab-agent-token", "x-device-token", "authorization"}
        for name in headers
    )


@pytest.fixture(autouse=True)
def inject_device_tokens_for_test_http(monkeypatch, request):
    """Provide test enrollment credentials and device tokens without bypassing production auth."""
    sync_request = httpx.Client.request
    async_request = httpx.AsyncClient.request

    def sync_wrapper(self, method, url, **kwargs):
        json_payload = kwargs.get("json")
        device_id = _request_device_id(str(url), json_payload)
        headers = _inject_device_token(kwargs.get("headers"), device_id, request.node.fspath, str(url))
        if _should_inject_enrollment_key(request.node.fspath, str(url), headers):
            enrollment_key = os.getenv("SMARTLAB_DEVICE_ENROLLMENT_KEY", "").strip()
            if enrollment_key:
                headers["X-Enrollment-Key"] = enrollment_key
        kwargs["headers"] = headers
        response = sync_request(self, method, url, **kwargs)
        _capture_registration_token(str(url), response)
        return response

    async def async_wrapper(self, method, url, **kwargs):
        json_payload = kwargs.get("json")
        device_id = _request_device_id(str(url), json_payload)
        headers = _inject_device_token(kwargs.get("headers"), device_id, request.node.fspath, str(url))
        if _should_inject_enrollment_key(request.node.fspath, str(url), headers):
            enrollment_key = os.getenv("SMARTLAB_DEVICE_ENROLLMENT_KEY", "").strip()
            if enrollment_key:
                headers["X-Enrollment-Key"] = enrollment_key
        kwargs["headers"] = headers
        response = await async_request(self, method, url, **kwargs)
        _capture_registration_token(str(url), response)
        return response

    monkeypatch.setattr(httpx.Client, "request", sync_wrapper)
    monkeypatch.setattr(httpx.AsyncClient, "request", async_wrapper)
    yield


def _sqlite_temp_path() -> Path:
    temp_root = Path(tempfile.gettempdir())
    return temp_root / f"smartlab_guardian_tests_{uuid.uuid4().hex}.sqlite"


def _cleanup_sqlite_artifacts(db_path: Path) -> None:
    for candidate in (
        db_path,
        db_path.with_name(db_path.name + "-wal"),
        db_path.with_name(db_path.name + "-shm"),
        db_path.with_name(db_path.name + ".journal"),
    ):
        try:
            candidate.unlink(missing_ok=True)
        except OSError:
            pass


def pytest_configure(config):
    global _TEST_DB_PATH
    _TEST_DB_PATH = _sqlite_temp_path()
    os.environ["SMARTLAB_DATABASE_URL"] = f"sqlite:///{_TEST_DB_PATH.as_posix()}"
    os.environ.setdefault("SMARTLAB_DEVICE_ENROLLMENT_KEY", _TEST_ENROLLMENT_KEY)

    from alembic import command
    from alembic.config import Config

    root_dir = Path(__file__).resolve().parents[2]
    alembic_cfg = Config(str(root_dir / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", os.environ["SMARTLAB_DATABASE_URL"])
    command.upgrade(alembic_cfg, "head")


@pytest.fixture(scope="session", autouse=True)
def isolated_test_db():
    yield
    import backend.app.core.database as database_module

    database_module.engine.dispose()
    if _TEST_DB_PATH is not None:
        _cleanup_sqlite_artifacts(_TEST_DB_PATH)


def pytest_unconfigure(config):
    import backend.app.core.database as database_module

    try:
        database_module.engine.dispose()
    except Exception:
        pass
    if _TEST_DB_PATH is not None:
        _cleanup_sqlite_artifacts(_TEST_DB_PATH)
