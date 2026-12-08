from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.app.api import assistant
from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import AdminLabAssignment
from backend.app.services.auth import AuthService

PASSWORD = "assistant password"


@pytest.fixture
def faculty(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    prefix = uuid4().hex[:8]
    client = TestClient(app)
    for pc, lab in ((f"{prefix}-pc", f"{prefix}-lab"), (f"{prefix}-other", f"{prefix}-otherlab")):
        client.post("/api/v1/devices/register", json={"device_id": pc, "pc_number": pc, "device_name": pc, "lab_name": lab})
    with SessionLocal.begin() as db:
        account = AuthService().create_account(db, f"{prefix}-fac", PASSWORD, "FACULTY")
        db.add(AdminLabAssignment(assignment_id=str(uuid4()), admin_id=account.admin_id, lab_id=f"{prefix}-lab", active=True))
    token = client.post("/api/v1/auth/browser/login", json={"username": f"{prefix}-fac", "password": PASSWORD}).json()["access_token"]
    return client, {"Authorization": f"Bearer {token}"}, prefix


def ask(client, headers, text):
    return client.post("/api/v1/assistant/chat", headers=headers, json={"messages": [{"role": "user", "content": text}]})


def test_requires_login():
    assert TestClient(app).post("/api/v1/assistant/chat", json={"messages": [{"role": "user", "content": "hi"}]}).status_code == 401


def test_built_in_guidance_without_gemini(faculty):
    client, headers, _ = faculty
    response = ask(client, headers, "who signed in on a second account?")
    assert response.status_code == 200
    data = response.json()
    assert data["source"] == "built-in" and "workstations are online" in data["reply"]
    assert data["actions"] == [{"type": "navigate", "label": "Open Alerts", "path": "/alerts", "device_id": None, "minutes": None, "reason": None}]
    # Faculty is never sent to the super-admin Users page or admin-only Security Events.
    assert ask(client, headers, "change a user role").json()["actions"] == []


def test_model_proposals_are_validated(faculty, monkeypatch):
    client, headers, prefix = faculty
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.setattr(assistant, "ask_gemini", lambda *_: {"reply": "Done", "actions": [
        {"type": "navigate", "path": "/users", "label": "Users"},                       # role not allowed
        {"type": "cancel_shutdown", "device_id": f"{prefix}-pc", "label": "Cancel"},    # faculty cannot cancel
        {"type": "create_override", "device_id": f"{prefix}-other", "label": "x"},      # other lab
        {"type": "delete_everything", "label": "x"},                                    # unknown action
    ]})
    assert ask(client, headers, "do it").json()["actions"] == []
    monkeypatch.setattr(assistant, "ask_gemini", lambda *_: {"reply": "Keeping it on", "actions": [
        {"type": "create_override", "device_id": f"{prefix}-pc", "minutes": 99999, "label": "Keep on"},
    ]})
    action = ask(client, headers, "keep my pc on").json()["actions"][0]
    assert action["device_id"] == f"{prefix}-pc" and action["minutes"] == 1440 and action["reason"]
