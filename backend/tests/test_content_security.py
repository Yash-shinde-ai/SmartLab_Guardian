"""End-to-end content policy: policy -> agent control -> violation -> admin alert, with lab isolation."""
import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import AdminLabAssignment
from backend.app.services.auth import AuthService

PASSWORD = "content test password"
AGENT = "a" * 40
BROWSER = "B" * 40


@pytest.fixture
def lab(monkeypatch):
    prefix = uuid4().hex[:8]
    lab_id, other_lab, device, other = f"{prefix}-lab", f"{prefix}-other", f"{prefix}-pc", f"{prefix}-pc2"
    monkeypatch.setenv("SMARTLAB_AGENT_TOKENS", json.dumps({device: AGENT, other: AGENT}))
    monkeypatch.setenv("SMARTLAB_BROWSER_TOKENS", json.dumps({device: BROWSER}))
    client = TestClient(app)
    for pc, lab_name in ((device, lab_id), (other, other_lab)):
        assert client.post("/api/v1/devices/register", headers={"X-SmartLab-Agent-Token": AGENT}, json={
            "device_id": pc, "pc_number": pc, "device_name": pc, "lab_name": lab_name}).status_code == 200
    with SessionLocal.begin() as db:
        auth = AuthService()
        admin = auth.create_account(db, f"{prefix}-admin", PASSWORD, "LAB_ADMIN")
        auth.create_account(db, f"{prefix}-other-admin", PASSWORD, "LAB_ADMIN")
        db.add(AdminLabAssignment(assignment_id=str(uuid4()), admin_id=admin.admin_id, lab_id=lab_id, active=True))
    token = client.post("/api/v1/auth/browser/login", json={"username": f"{prefix}-admin", "password": PASSWORD}).json()["access_token"]
    other_token = client.post("/api/v1/auth/browser/login", json={"username": f"{prefix}-other-admin", "password": PASSWORD}).json()["access_token"]
    return client, lab_id, device, other, {"Authorization": f"Bearer {token}"}, {"Authorization": f"Bearer {other_token}"}


def event(kind, **extra):
    return {"event_id": str(uuid4()), "kind": kind, "recorded_at": datetime.now(timezone.utc).isoformat(), **extra}


def test_content_policy_flow(lab):
    client, lab_id, device, other, admin, outsider = lab
    policy = client.post("/api/v1/policies", headers=admin, json={
        "lab_id": lab_id, "policy_name": "Exam rules",
        "effective_from": (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(),
        "idle_threshold_seconds": 900, "warning_duration_seconds": 60,
        "restricted_applications": ["Steam.exe", " game.EXE "],
        "restricted_domains": ["https://www.Facebook.com/", "*.games.example"],
        "enforce_restrictions": True,
    })
    assert policy.status_code == 200, policy.text
    agent = {"X-SmartLab-Agent-Token": AGENT}
    control = client.get(f"/api/v1/agent/{device}/control", headers=agent).json()["policy"]
    assert control["restricted_applications"] == ["game.exe", "steam.exe"]
    assert control["restricted_domains"] == ["facebook.com", "games.example"]
    assert control["enforce_restrictions"] is True

    path = f"/api/v1/agent/{device}/security-events"
    assert client.post(path, headers=agent, json=event("RESTRICTED_APPLICATION", process_name="notepad.exe")).status_code == 409
    assert client.post(path, headers=agent, json=event("RESTRICTED_APPLICATION", process_name="STEAM.exe",
                                                       action_taken="TERMINATED", windows_user="student1")).status_code == 202
    assert client.post(path, headers=agent, json=event("CONCURRENT_LOGON", windows_user="intruder")).status_code == 202
    # Another workstation's credential cannot post for this one.
    assert client.post(path, json=event("USER_LOGON")).status_code == 401

    browser = {"X-SmartLab-Browser-Token": BROWSER}
    rules = client.get(f"/api/v1/browser-visits/policy?device_id={device}", headers=browser).json()
    assert rules["restricted_domains"] == ["facebook.com", "games.example"] and rules["enforce"] is True
    violation = {"event_id": str(uuid4()), "device_id": device, "domain": "m.facebook.com", "blocked": True}
    assert client.post("/api/v1/browser-visits/violations", headers=browser, json=violation).status_code == 202
    assert client.post("/api/v1/browser-visits/violations", headers=browser,
                       json={**violation, "event_id": str(uuid4()), "domain": "wikipedia.org"}).status_code == 409

    history = client.get("/api/v1/admin/security-events", headers=admin).json()
    kinds = {item["kind"] for item in history["items"]}
    assert {"RESTRICTED_APPLICATION", "CONCURRENT_LOGON", "RESTRICTED_WEBSITE"} <= kinds
    assert client.get("/api/v1/admin/security-events?kind=CONCURRENT_LOGON", headers=admin).json()["items"][0]["severity"] == "HIGH"
    overview = client.get("/api/v1/admin/overview", headers=admin).json()
    assert any(alert["kind"] == "CONCURRENT_LOGON" for alert in overview["alerts"])
    feed = client.get("/api/v1/admin/notifications", headers=admin).json()
    assert any(item["kind"] == "security" for item in feed)

    # Lab isolation: an admin of no lab sees none of it.
    assert client.get("/api/v1/admin/security-events", headers=outsider).json()["total"] == 0
    assert client.get("/api/v1/admin/overview", headers=outsider).json()["alerts"] == []


def test_invalid_policy_input_is_rejected(lab):
    client, lab_id, *_, admin, _ = lab
    base = {"lab_id": lab_id, "policy_name": "Bad", "effective_from": datetime.now(timezone.utc).isoformat(), "idle_threshold_seconds": 60}
    assert client.post("/api/v1/policies", headers=admin, json={**base, "restricted_domains": ["not a domain"]}).status_code == 422
    assert client.post("/api/v1/policies", headers=admin, json={**base, "restricted_applications": ["C:\\x\\y.exe"]}).status_code == 422
    assert client.post("/api/v1/policies", headers=admin, json={**base, "allowed_shutdown_start": "18:00:00"}).status_code == 422
