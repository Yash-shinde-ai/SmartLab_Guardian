from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import AdminLabAssignment, AdminSession, ShutdownEvent
from backend.app.services.auth import AuthService

PASSWORD = "test only password"


@pytest.fixture
def setup():
    prefix = uuid4().hex[:12]
    lab1, lab2 = f"{prefix}-lab1", f"{prefix}-lab2"
    pc1, pc2 = f"{prefix}-pc1", f"{prefix}-pc2"
    super_user, lab_user = f"{prefix}-super", f"{prefix}-lab"
    with TestClient(app) as client:
        for device, lab in ((pc1, lab1), (pc2, lab2)):
            response = client.post("/api/v1/devices/register", json={
                "device_id": device, "pc_number": device, "device_name": device, "lab_name": lab,
            })
            assert response.status_code == 200, response.text
        with SessionLocal.begin() as db:
            auth = AuthService()
            auth.create_account(db, super_user, PASSWORD, "SUPER_ADMIN")
            account = auth.create_account(db, lab_user, PASSWORD, "LAB_ADMIN")
            db.add(AdminLabAssignment(assignment_id=str(uuid4()), admin_id=account.admin_id, lab_id=lab1, active=True))
        yield client, super_user, lab_user, lab1, lab2, pc1, pc2


def login(client, user):
    response = client.post("/api/v1/auth/browser/login", json={"username": user, "password": PASSWORD})
    assert response.status_code == 200, response.text
    data = response.json()
    return {"Authorization": f"Bearer {data['access_token']}"}, data


def test_browser_login_live_dashboard_and_scoped_detail(setup):
    client, _, lab_user, lab1, _, pc1, pc2 = setup
    headers, _ = login(client, lab_user)
    now = datetime.now(timezone.utc)
    for device, cpu in ((pc1, 28), (pc2, 91)):
        response = client.post("/api/v1/telemetry", json={
            "event_id": str(uuid4()), "device_id": device, "collected_at": now.timestamp(),
            "cpu_percent": cpu, "memory_percent": 42, "disk_percent": 70,
            "bytes_sent": 9_000_000_000, "bytes_received": 10, "uptime_seconds": 30,
        })
        assert response.status_code == 202
    overview = client.get("/api/v1/admin/overview", headers=headers)
    assert overview.status_code == 200, overview.text
    data = overview.json()
    assert data["counts"] == {"registered": 1, "online": 1, "offline": 0}
    assert [lab["lab_id"] for lab in data["labs"]] == [lab1]
    assert data["devices"][0]["device_id"] == pc1
    assert data["devices"][0]["latest_telemetry"]["cpu_percent"] == 28
    assert data["devices"][0]["latest_telemetry"]["bytes_sent"] == 9_000_000_000
    assert data["health"]["schema_revision"]
    for detail in ("applications", "web-activity", "file-activity", "decisions", "state"):
        assert client.get(f"/api/v1/devices/{pc2}/{detail}", headers=headers).status_code == 403
    assert client.get("/api/v1/admin/users", headers=headers).status_code == 403
    assert client.get("/api/v1/auth/admin/session", headers=headers).json()["username"] == lab_user
    assert client.post("/api/v1/auth/admin/logout", headers=headers).status_code == 200
    assert client.get("/api/v1/admin/overview", headers=headers).status_code == 401


def test_role_changes_revoke_rest_and_websocket_sessions(setup):
    client, super_user, lab_user, *_ = setup
    super_headers, _ = login(client, super_user)
    lab_headers, lab_login = login(client, lab_user)
    with client.websocket_connect("/api/v1/admin/overview/ws", headers={"origin": "http://testserver"}) as websocket:
        websocket.send_json({"token": lab_login["access_token"]})
        assert websocket.receive_json()["counts"]["registered"] == 1
        changed = client.patch(f"/api/v1/admin/users/{lab_login['admin_id']}", headers=super_headers, json={"role": "FACULTY"})
        assert changed.status_code == 200, changed.text
        assert client.get("/api/v1/auth/admin/session", headers=lab_headers).status_code == 401
        with pytest.raises(WebSocketDisconnect) as expired:
            websocket.receive_json()
        assert expired.value.code == 4401


def test_socket_expiry_and_origin_rejection(setup):
    client, _, lab_user, *_ = setup
    _, lab_login = login(client, lab_user)
    with pytest.raises(WebSocketDisconnect) as foreign:
        with client.websocket_connect("/api/v1/admin/overview/ws", headers={"origin": "https://foreign.invalid"}):
            pass
    assert foreign.value.code == 4403
    with client.websocket_connect("/api/v1/admin/overview/ws") as websocket:
        websocket.send_json({"token": lab_login["access_token"]})
        assert websocket.receive_json()["counts"]["registered"] == 1
        with SessionLocal.begin() as db:
            session = db.get(AdminSession, lab_login["admin_session_id"])
            session.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        with pytest.raises(WebSocketDisconnect) as expired:
            websocket.receive_json()
        assert expired.value.code == 4401


def test_shutdown_scope_and_notification_acknowledgement(setup):
    client, super_user, lab_user, _, _, pc1, pc2 = setup
    super_headers, _ = login(client, super_user)
    lab_headers, _ = login(client, lab_user)
    event1, event2 = str(uuid4()), str(uuid4())
    with SessionLocal.begin() as db:
        db.add_all([
            ShutdownEvent(event_id=event1, device_id=pc1, candidate_at=datetime.now(timezone.utc), reason="Test eligible", status="COUNTDOWN"),
            ShutdownEvent(event_id=event2, device_id=pc2, candidate_at=datetime.now(timezone.utc), reason="Test executing", status="EXECUTING"),
        ])
    response = client.get("/api/v1/admin/shutdown-events", headers=lab_headers)
    assert response.status_code == 200, response.text
    assert [event["event_id"] for event in response.json()] == [event1]
    assert client.post(f"/api/v1/devices/{pc2}/shutdown/cancel", headers=super_headers, json={"reason": "test"}).status_code == 409
    assert client.post(f"/api/v1/devices/{pc1}/shutdown/cancel", headers=lab_headers, json={"reason": "test"}).status_code == 200
    ack_path = f"/api/v1/admin/notifications/shutdown:{event1}/acknowledgement"
    assert client.put(ack_path, headers=lab_headers).status_code == 204
    assert client.put(ack_path, headers=lab_headers).status_code == 204
    notifications = client.get("/api/v1/admin/notifications", headers=lab_headers).json()
    notification = next(item for item in notifications if item["id"] == f"shutdown:{event1}")
    assert notification["acknowledged"] is True
    assert f"shutdown:{event2}" not in {item["id"] for item in notifications}
    assert client.put(f"/api/v1/admin/notifications/shutdown:{event2}/acknowledgement", headers=lab_headers).status_code == 404
