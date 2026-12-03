import asyncio
from datetime import datetime, timezone
import time
import uuid
import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import AdminAccount, AdminLabAssignment, Device, Lab, PCTelemetry
from backend.app.services.auth import AuthService
from backend.app.services.connection_manager import manager

auth = AuthService()


@pytest.fixture(scope="module")
def setup_ws_users():
    with SessionLocal() as db:
        for username, role in (
            ("ws-super", "SUPER_ADMIN"),
            ("ws-lab-a", "LAB_ADMIN"),
            ("ws-lab-b", "LAB_ADMIN"),
            ("ws-student", "STUDENT"),
        ):
            if not db.query(AdminAccount).filter_by(username=username).first():
                auth.create_account(db, username, f"{username} password", role)
        db.commit()

        # Labs
        for lab_id in ("WS-LAB-A", "WS-LAB-B"):
            if not db.get(Lab, lab_id):
                db.add(Lab(lab_id=lab_id, name=lab_id))
        db.commit()

        # Assign ws-lab-a to WS-LAB-A
        admin_a = db.query(AdminAccount).filter_by(username="ws-lab-a").first()
        if not db.query(AdminLabAssignment).filter_by(admin_id=admin_a.admin_id, lab_id="WS-LAB-A").first():
            db.add(AdminLabAssignment(assignment_id=str(uuid.uuid4()), admin_id=admin_a.admin_id, lab_id="WS-LAB-A", active=True))

        # Assign ws-lab-b to WS-LAB-B
        admin_b = db.query(AdminAccount).filter_by(username="ws-lab-b").first()
        if not db.query(AdminLabAssignment).filter_by(admin_id=admin_b.admin_id, lab_id="WS-LAB-B").first():
            db.add(AdminLabAssignment(assignment_id=str(uuid.uuid4()), admin_id=admin_b.admin_id, lab_id="WS-LAB-B", active=True))

        db.commit()


def get_token(client: TestClient, username: str) -> str:
    device_id = f"PC-LOGIN-{username}"
    client.post("/api/v1/devices/register", json={
        "device_id": device_id,
        "pc_number": device_id,
        "device_name": device_id,
        "lab_name": "WS-LAB-A",
    })
    event_id = str(uuid.uuid4())
    client.post("/api/v1/admin/access-attempt", json={"event_id": event_id, "device_id": device_id})
    res = client.post("/api/v1/auth/admin/login", json={
        "event_id": event_id,
        "device_id": device_id,
        "username": username,
        "password": f"{username} password",
    })
    assert res.status_code == 200
    return res.json()["access_token"]


def register_online_test_pc(client: TestClient) -> None:
    response = client.post("/api/v1/devices/register", json={
        "device_id": "WS-ONLINE-TEST-PC",
        "pc_number": "PC-ONLINE-01",
        "device_name": "Online Workstation",
        "lab_name": "WS-LAB-A",
    })
    assert response.status_code == 200, response.text


def test_ws_unauthenticated_rejected():
    client = TestClient(app)
    with pytest.raises(Exception):
        with client.websocket_connect("/api/v1/ws") as ws:
            ws.receive_json()


def test_ws_invalid_token_rejected():
    client = TestClient(app)
    with pytest.raises(Exception):
        with client.websocket_connect("/api/v1/ws", subprotocols=["bearer.invalid_token_123"]) as ws:
            ws.receive_json()


def test_ws_query_token_rejected(setup_ws_users):
    client = TestClient(app)
    token = get_token(client, "ws-super")
    with pytest.raises(Exception):
        with client.websocket_connect(f"/api/v1/ws?token={token}") as ws:
            ws.receive_json()


def test_ws_student_role_rejected(setup_ws_users):
    client = TestClient(app)
    token = get_token(client, "ws-student")
    with pytest.raises(Exception):
        with client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{token}"]) as ws:
            ws.receive_json()


def test_ws_authenticated_connect_and_ping(setup_ws_users):
    client = TestClient(app)
    token = get_token(client, "ws-super")
    with client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{token}"]) as ws:
        ws.send_text("ping")
        data = ws.receive_text()
        assert data == "pong"


def test_ws_sec_websocket_protocol_auth(setup_ws_users):
    client = TestClient(app)
    token = get_token(client, "ws-super")
    with client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{token}"]) as ws:
        ws.send_text("ping")
        data = ws.receive_text()
        assert data == "pong"


def test_ws_raw_subprotocol_token_rejected(setup_ws_users):
    client = TestClient(app)
    token = get_token(client, "ws-super")
    with pytest.raises(Exception):
        with client.websocket_connect("/api/v1/ws", subprotocols=[token]) as ws:
            ws.receive_json()


def test_ws_telemetry_broadcast_and_scoping(setup_ws_users):
    client = TestClient(app)
    super_token = get_token(client, "ws-super")
    lab_a_token = get_token(client, "ws-lab-a")

    # Register devices in WS-LAB-A and WS-LAB-B
    client.post("/api/v1/devices/register", json={
        "device_id": "WS-TEST-PC-A",
        "pc_number": "PC-A-01",
        "device_name": "Workstation A",
        "lab_name": "WS-LAB-A",
    })
    client.post("/api/v1/devices/register", json={
        "device_id": "WS-TEST-PC-B",
        "pc_number": "PC-B-01",
        "device_name": "Workstation B",
        "lab_name": "WS-LAB-B",
    })

    with client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{lab_a_token}"]) as ws_lab_a:
        # Post telemetry for Device A (WS-LAB-A)
        event_id_a = str(uuid.uuid4())
        resp = client.post("/api/v1/telemetry", json={
            "device_id": "WS-TEST-PC-A",
            "event_id": event_id_a,
            "collected_at": time.time(),
            "cpu_percent": 35.5,
            "memory_percent": 50.0,
            "disk_percent": 42.0,
            "bytes_sent": 100,
            "bytes_received": 200,
            "uptime_seconds": 3600,
        })
        assert resp.status_code == 202

        event = ws_lab_a.receive_json()
        assert event["type"] == "telemetry.updated"
        assert event["device_id"] == "WS-TEST-PC-A"
        assert event["lab_id"] == "WS-LAB-A"
        assert event["data"]["telemetry"]["cpu_percent"] == 35.5

        # Post telemetry for Device B (WS-LAB-B)
        event_id_b = str(uuid.uuid4())
        resp_b = client.post("/api/v1/telemetry", json={
            "device_id": "WS-TEST-PC-B",
            "event_id": event_id_b,
            "collected_at": time.time(),
            "cpu_percent": 88.0,
            "memory_percent": 90.0,
            "disk_percent": 10.0,
            "bytes_sent": 500,
            "bytes_received": 1000,
            "uptime_seconds": 7200,
        })
        assert resp_b.status_code == 202

        # Post another telemetry for Device A to verify ws_lab_a only gets A and never saw B
        event_id_a2 = str(uuid.uuid4())
        client.post("/api/v1/telemetry", json={
            "device_id": "WS-TEST-PC-A",
            "event_id": event_id_a2,
            "collected_at": time.time(),
            "cpu_percent": 40.0,
            "memory_percent": 55.0,
            "disk_percent": 42.0,
            "bytes_sent": 150,
            "bytes_received": 250,
            "uptime_seconds": 3660,
        })
        next_event = ws_lab_a.receive_json()
        assert next_event["type"] == "telemetry.updated"
        assert next_event["device_id"] == "WS-TEST-PC-A"
        assert next_event["data"]["telemetry"]["cpu_percent"] == 40.0


def test_ws_failed_telemetry_does_not_broadcast(setup_ws_users):
    client = TestClient(app)
    token = get_token(client, "ws-super")

    with client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{token}"]) as ws:
        # Posting to unexisting device fails with 404
        resp = client.post("/api/v1/telemetry", json={
            "device_id": "NON-EXISTENT-PC",
            "event_id": str(uuid.uuid4()),
            "collected_at": time.time(),
            "cpu_percent": 10.0,
            "memory_percent": 10.0,
            "disk_percent": 10.0,
            "bytes_sent": 0,
            "bytes_received": 0,
            "uptime_seconds": 10,
        })
        assert resp.status_code == 401

        # Test heartbeat ping works to ensure socket is clean and no stray event arrived
        ws.send_text("ping")
        assert ws.receive_text() == "pong"


def test_ws_sec_websocket_protocol_bearer_prefix(setup_ws_users):
    client = TestClient(app)
    token = get_token(client, "ws-super")
    with client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{token}"]) as ws:
        ws.send_text("ping")
        data = ws.receive_text()
        assert data == "pong"


def test_ws_device_online_broadcast(setup_ws_users):
    client = TestClient(app)
    lab_a_token = get_token(client, "ws-lab-a")

    with client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{lab_a_token}"]) as ws:
        resp = client.post("/api/v1/devices/register", json={
            "device_id": "WS-ONLINE-TEST-PC",
            "pc_number": "PC-ONLINE-01",
            "device_name": "Online Workstation",
            "lab_name": "WS-LAB-A",
        })
        assert resp.status_code == 200

        event = ws.receive_json()
        assert event["type"] == "device.online"
        assert event["device_id"] == "WS-ONLINE-TEST-PC"
        assert event["lab_id"] == "WS-LAB-A"
        assert event["data"]["pc_number"] == "PC-ONLINE-01"


def test_ws_activity_broadcast(setup_ws_users):
    client = TestClient(app)
    lab_a_token = get_token(client, "ws-lab-a")
    register_online_test_pc(client)

    with client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{lab_a_token}"]) as ws:
        event_id = str(uuid.uuid4())
        resp = client.post("/api/v1/activity", json={
            "device_id": "WS-ONLINE-TEST-PC",
            "event_id": event_id,
            "recorded_at": time.time(),
            "idle_seconds": 120.0,
        })
        assert resp.status_code == 202

        event = ws.receive_json()
        assert event["type"] == "activity.updated"
        assert event["device_id"] == "WS-ONLINE-TEST-PC"
        assert event["data"]["activity"]["idle_seconds"] == 120.0


def test_ws_state_changed_broadcast(setup_ws_users):
    client = TestClient(app)
    lab_a_token = get_token(client, "ws-lab-a")
    register_online_test_pc(client)

    with client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{lab_a_token}"]) as ws:
        event_id = str(uuid.uuid4())
        resp = client.post("/api/v1/decisions", json={
            "device_id": "WS-ONLINE-TEST-PC",
            "event_id": event_id,
            "state": "IDLE",
            "decision": "SHUTDOWN_WARNING",
            "reason": "Inactivity threshold reached",
            "policy_id": "policy-default",
            "policy_version": 1,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        })
        assert resp.status_code == 202

        event = ws.receive_json()
        assert event["type"] == "state.changed"
        assert event["device_id"] == "WS-ONLINE-TEST-PC"
        assert event["data"]["state"] == "IDLE"
        assert event["data"]["decision"] == "SHUTDOWN_WARNING"


def test_ws_arbitrary_message_does_not_crash(setup_ws_users):
    client = TestClient(app)
    token = get_token(client, "ws-super")
    with client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{token}"]) as ws:
        ws.send_text("hello-server-unrecognized-message")
        ws.send_text("ping")
        assert ws.receive_text() == "pong"


def test_ws_connection_manager_cleanup(setup_ws_users):
    client = TestClient(app)
    token = get_token(client, "ws-super")

    initial_active = len(manager.active_connections)
    with client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{token}"]):
        assert len(manager.active_connections) == initial_active + 1

    # After exiting context manager, connection should be disconnected and cleaned up
    assert len(manager.active_connections) == initial_active

