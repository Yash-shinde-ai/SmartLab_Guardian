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
        if "devices" in segments:
            index = segments.index("devices")
            if index + 1 < len(segments):
                candidate = segments[index + 1]
                if candidate and candidate != "register":
                    return candidate
    except (TypeError, ValueError):
        pass
    return None


def _inject_device_token(headers: object, device_id: str | None) -> dict[str, str]:
    result = dict(headers or {})
    if "X-Device-Token" not in result and device_id:
        with _DEVICE_TOKENS_LOCK:
            token = _DEVICE_TOKENS.get(device_id)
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


@pytest.fixture(autouse=True)
def inject_device_tokens_for_test_http(monkeypatch, request):
    """Provide test enrollment credentials and device tokens without bypassing production auth."""
    sync_request = httpx.Client.request
    async_request = httpx.AsyncClient.request

    def sync_wrapper(self, method, url, **kwargs):
        json_payload = kwargs.get("json")
        device_id = _request_device_id(str(url), json_payload)
        headers = _inject_device_token(kwargs.get("headers"), device_id)
        if (
            str(url).rstrip("/").endswith("/api/v1/devices/register")
            and Path(str(request.node.fspath)).name != "test_device_auth.py"
        ):
            enrollment_key = os.getenv("SMARTLAB_DEVICE_ENROLLMENT_KEY", "").strip()
            if enrollment_key and not any(name.lower() == "x-enrollment-key" for name in headers):
                headers["X-Enrollment-Key"] = enrollment_key
        kwargs["headers"] = headers
        response = sync_request(self, method, url, **kwargs)
        _capture_registration_token(str(url), response)
        return response

    async def async_wrapper(self, method, url, **kwargs):
        json_payload = kwargs.get("json")
        device_id = _request_device_id(str(url), json_payload)
        headers = _inject_device_token(kwargs.get("headers"), device_id)
        if (
            str(url).rstrip("/").endswith("/api/v1/devices/register")
            and Path(str(request.node.fspath)).name != "test_device_auth.py"
        ):
            enrollment_key = os.getenv("SMARTLAB_DEVICE_ENROLLMENT_KEY", "").strip()
            if enrollment_key and not any(name.lower() == "x-enrollment-key" for name in headers):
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
