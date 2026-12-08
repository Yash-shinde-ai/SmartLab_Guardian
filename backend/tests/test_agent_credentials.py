"""Agent-facing endpoints must reject forged workstation traffic once credentials are configured."""
import json
import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app

TOKEN = "t" * 40


@pytest.fixture
def enrolled(monkeypatch):
    device = f"CRED-{uuid4().hex[:8]}"
    monkeypatch.setenv("SMARTLAB_AGENT_TOKENS", json.dumps({device: TOKEN}))
    return device


def registration(device):
    return {"device_id": device, "pc_number": device, "device_name": device, "lab_name": "CRED-LAB"}


def telemetry(device):
    return {"event_id": str(uuid4()), "device_id": device, "collected_at": time.time(), "cpu_percent": 5,
            "memory_percent": 5, "disk_percent": 5, "bytes_sent": 0, "bytes_received": 0, "uptime_seconds": 1}


def test_tokens_required_once_configured(enrolled):
    client = TestClient(app)
    good = {"X-SmartLab-Agent-Token": TOKEN}
    assert client.post("/api/v1/devices/register", json=registration(enrolled)).status_code == 401
    assert client.post("/api/v1/devices/register", json=registration(enrolled), headers={"X-SmartLab-Agent-Token": "x" * 40}).status_code == 401
    assert client.post("/api/v1/devices/register", json=registration(enrolled), headers=good).status_code == 200
    assert client.post("/api/v1/telemetry", json=telemetry(enrolled)).status_code == 401
    assert client.post("/api/v1/telemetry", json=telemetry(enrolled), headers=good).status_code == 202
    # A device that is not enrolled cannot register at all.
    assert client.post("/api/v1/devices/register", json=registration("ROGUE-PC"), headers=good).status_code == 401
    attempt = {"event_id": str(uuid4()), "device_id": enrolled}
    assert client.post("/api/v1/admin/access-attempt", json=attempt).status_code == 401
    assert client.post("/api/v1/admin/access-attempt", json=attempt, headers=good).status_code == 200
    assert client.post(f"/api/v1/admin/access-attempt/{attempt['event_id']}/cancel").status_code == 401


def test_production_without_tokens_refuses_agents(monkeypatch):
    monkeypatch.setenv("SMARTLAB_ENV", "production")
    monkeypatch.delenv("SMARTLAB_AGENT_TOKENS", raising=False)
    client = TestClient(app)
    assert client.post("/api/v1/devices/register", json=registration("PROD-PC")).status_code == 401


def test_server_identity_cannot_be_hijacked():
    client = TestClient(app)
    assert client.post("/api/v1/devices/register", json=registration("WEB_DASHBOARD")).status_code in (400, 403)
