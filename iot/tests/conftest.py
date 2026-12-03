from __future__ import annotations

import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from iot.backend import router as router_module


@pytest.fixture()
def sqlite_database():
    """Temporary SQLAlchemy SQLite database, dropped/disposed after the test."""
    with TemporaryDirectory(prefix="smartlab_iot_tests_") as temp_dir:
        db_path = Path(temp_dir) / "iot.sqlite"
        engine = create_engine(f"sqlite:///{db_path.as_posix()}")
        yield engine
        engine.dispose()


@pytest.fixture()
def iot_client():
    app = FastAPI()
    app.include_router(router_module.router)
    with TestClient(app) as client:
        yield client


@pytest.fixture(autouse=True)
def reset_iot_memory():
    router_module._sensors.clear()
    router_module._presence_readings.clear()
    router_module._heartbeats.clear()
    router_module._latest_reading_by_device.clear()
    router_module._latest_heartbeat_by_sensor.clear()
    yield
    router_module._sensors.clear()
    router_module._presence_readings.clear()
    router_module._heartbeats.clear()
    router_module._latest_reading_by_device.clear()
    router_module._latest_heartbeat_by_sensor.clear()


@pytest.fixture(autouse=True)
def shutdown_flags_must_remain_false():
    assert os.getenv("SMARTLAB_SHUTDOWN_ENABLED", "false").lower() in {"false", "0", "no"}
    assert os.getenv("SMARTLAB_SHUTDOWN_EXECUTION_ENABLED", "false").lower() in {"false", "0", "no"}
    yield
    assert os.getenv("SMARTLAB_SHUTDOWN_ENABLED", "false").lower() in {"false", "0", "no"}
    assert os.getenv("SMARTLAB_SHUTDOWN_EXECUTION_ENABLED", "false").lower() in {"false", "0", "no"}
