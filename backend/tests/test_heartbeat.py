"""Test Workstation Heartbeat and Status Reporting.

Validates:
1. Dedicated heartbeat endpoint accepts valid heartbeat from canonical PC-01.
2. Valid heartbeat marks PC-01 Active with server receipt timestamp.
3. Repeated heartbeats keep PC-01 Active.
4. Stale heartbeat (past timeout) transitions PC-01 to Inactive/OFFLINE.
5. Missing activity records do not make a freshly communicating workstation appear offline.
6. Backend restart / fresh query does not falsely mark PC-01 Active without fresh evidence.
7. Fresh heartbeat restores Active status after previous staleness.
8. Initial status snapshot is provided over WebSocket connection.
"""

from datetime import datetime, timedelta, timezone
import pytest
from starlette.testclient import TestClient

from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import Device, Lab, AdminAccount
from backend.app.services.auth import AuthService


@pytest.fixture
def test_db():
    with SessionLocal() as session:
        # Ensure canonical lab
        if not session.get(Lab, "LAB-01"):
            session.add(Lab(lab_id="LAB-01", name="Computer Lab 1", active=True))
        
        # Ensure canonical PC-01 and clean any extraneous test devices
        session.query(Device).filter(Device.device_id != "PC-01").delete()
        pc01 = session.get(Device, "PC-01")
        if not pc01:
            pc01 = Device(
                device_id="PC-01",
                pc_number="PC-01",
                device_name="Workstation PC-01",
                lab_id="LAB-01",
                lab_name="Computer Lab 1",
                last_seen_at=None,
            )
            session.add(pc01)
        else:
            pc01.last_seen_at = None

        # Ensure admin account
        auth = AuthService()
        admin = session.query(AdminAccount).filter_by(username="hb-admin").first()
        if not admin:
            auth.create_account(session, "hb-admin", "adminpass123", "SUPER_ADMIN")
        session.commit()
        with TestClient(app) as registration_client:
            registration = registration_client.post(
                "/api/v1/devices/register",
                json={
                    "device_id": "PC-01",
                    "pc_number": "PC-01",
                    "device_name": "Workstation PC-01",
                    "lab_name": "Computer Lab 1",
                },
            )
            assert registration.status_code == 200
        with SessionLocal() as reset_session:
            pc01 = reset_session.get(Device, "PC-01")
            pc01.last_seen_at = None
            reset_session.commit()
        yield session


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def auth_headers(test_db):
    auth = AuthService()
    admin = test_db.query(AdminAccount).filter_by(username="hb-admin").one()
    sess, raw_token = auth.create_session(test_db, admin, "PC-01")
    test_db.commit()
    return {"Authorization": f"Bearer {raw_token}"}


def test_heartbeat_activates_pc01(client, test_db, auth_headers):
    # Initially, PC-01 has never been seen -> OFFLINE
    res = client.get("/api/v1/devices", headers=auth_headers)
    assert res.status_code == 200
    devices = res.json()
    pc01 = next(d for d in devices if d["device_id"] == "PC-01")
    assert pc01["state"] == "OFFLINE"
    assert pc01["last_seen_at"] is None

    # Send valid heartbeat from PC-01
    hb_payload = {
        "device_id": "PC-01",
        "pc_number": "PC-01",
        "status": "active",
        "timestamp": datetime.now(timezone.utc).timestamp(),
    }
    hb_res = client.post("/api/v1/devices/PC-01/heartbeat", json=hb_payload)
    assert hb_res.status_code == 200
    hb_data = hb_res.json()
    assert hb_data["device_id"] == "PC-01"
    assert hb_data["status"] == "active"
    assert hb_data["state"] == "ACTIVE"
    assert hb_data["last_seen_at"] is not None

    # Query device list -> PC-01 is now ACTIVE
    res_after = client.get("/api/v1/devices", headers=auth_headers)
    assert res_after.status_code == 200
    devices_after = res_after.json()
    pc01_after = next(d for d in devices_after if d["device_id"] == "PC-01")
    assert pc01_after["state"] == "ACTIVE"
    assert pc01_after["last_seen_at"] is not None


def test_repeated_heartbeats_maintain_active(client, test_db, auth_headers):
    for _ in range(3):
        hb_payload = {
            "device_id": "PC-01",
            "pc_number": "PC-01",
            "status": "active",
        }
        res = client.post("/api/v1/devices/PC-01/heartbeat", json=hb_payload)
        assert res.status_code == 200
        assert res.json()["state"] == "ACTIVE"

    stats_res = client.get("/api/v1/dashboard/stats", headers=auth_headers)
    assert stats_res.status_code == 200
    stats = stats_res.json()
    assert stats["online_workstations"] == 1
    assert stats["active_workstations"] == 1
    assert stats["offline_workstations"] == 0


def test_stale_heartbeat_transitions_to_offline(client, test_db, auth_headers):
    # Set PC-01's last_seen_at to 40 seconds ago (exceeding 30s timeout)
    stale_time = datetime.now(timezone.utc) - timedelta(seconds=40)
    device = test_db.get(Device, "PC-01")
    device.last_seen_at = stale_time
    test_db.commit()

    res = client.get("/api/v1/devices", headers=auth_headers)
    assert res.status_code == 200
    pc01 = next(d for d in res.json() if d["device_id"] == "PC-01")
    assert pc01["state"] == "OFFLINE"

    stats_res = client.get("/api/v1/dashboard/stats", headers=auth_headers)
    stats = stats_res.json()
    assert stats["online_workstations"] == 0
    assert stats["offline_workstations"] == 1


def test_missing_activity_does_not_make_communicating_pc01_offline(client, test_db, auth_headers):
    # Valid heartbeat received, but zero activity records exist
    client.post("/api/v1/devices/PC-01/heartbeat", json={"device_id": "PC-01"})
    res = client.get("/api/v1/devices", headers=auth_headers)
    pc01 = next(d for d in res.json() if d["device_id"] == "PC-01")
    # Must be ACTIVE, not OFFLINE or UNKNOWN
    assert pc01["state"] == "ACTIVE"
    assert pc01["activity"] is None


def test_fresh_heartbeat_restores_active_after_offline(client, test_db, auth_headers):
    # Make device stale first
    device = test_db.get(Device, "PC-01")
    device.last_seen_at = datetime.now(timezone.utc) - timedelta(seconds=60)
    test_db.commit()

    res = client.get("/api/v1/devices", headers=auth_headers)
    assert next(d for d in res.json() if d["device_id"] == "PC-01")["state"] == "OFFLINE"

    # Agent reconnects and sends fresh heartbeat
    client.post("/api/v1/devices/PC-01/heartbeat", json={"device_id": "PC-01"})

    res_after = client.get("/api/v1/devices", headers=auth_headers)
    assert next(d for d in res_after.json() if d["device_id"] == "PC-01")["state"] == "ACTIVE"


def test_backend_restart_does_not_falsely_mark_active(client, test_db, auth_headers):
    # If a database record exists with stale or null timestamp, it must NEVER be ACTIVE
    device = test_db.get(Device, "PC-01")
    device.last_seen_at = None
    test_db.commit()

    res = client.get("/api/v1/devices", headers=auth_headers)
    assert next(d for d in res.json() if d["device_id"] == "PC-01")["state"] == "OFFLINE"


def test_websocket_status_snapshot_on_connect(client, test_db):
    auth = AuthService()
    admin = test_db.query(AdminAccount).filter_by(username="hb-admin").one()
    sess, raw_token = auth.create_session(test_db, admin, "PC-01")
    test_db.commit()

    # Reset PC-01 to offline
    device = test_db.get(Device, "PC-01")
    device.last_seen_at = None
    test_db.commit()

    # Connect to WebSocket with snapshot=true -> snapshot shows initial state OFFLINE
    with client.websocket_connect("/api/v1/ws?snapshot=true", subprotocols=[f"bearer.{raw_token}"]) as ws:
        snapshot = ws.receive_json()
        assert snapshot["type"] == "status.snapshot"
        assert snapshot["device_id"] == "PC-01"
        assert snapshot["data"]["state"] == "OFFLINE"

    # Send heartbeat
    client.post("/api/v1/devices/PC-01/heartbeat", json={"device_id": "PC-01"})

    # Reconnect to WebSocket with snapshot=true -> snapshot immediately shows ACTIVE
    with client.websocket_connect("/api/v1/ws?snapshot=true", subprotocols=[f"bearer.{raw_token}"]) as ws:
        snapshot2 = ws.receive_json()
        assert snapshot2["type"] == "status.snapshot"
        assert snapshot2["device_id"] == "PC-01"
        assert snapshot2["data"]["state"] == "ACTIVE"


def test_only_pc01_in_inventory_and_totals(client, test_db, auth_headers):
    # Ensure any non-PC-01 devices are excluded/absent
    devices_res = client.get("/api/v1/devices", headers=auth_headers)
    assert devices_res.status_code == 200
    devices = devices_res.json()
    assert len(devices) == 1
    assert devices[0]["device_id"] == "PC-01"

    stats_res = client.get("/api/v1/dashboard/stats", headers=auth_headers)
    assert stats_res.status_code == 200
    stats = stats_res.json()
    assert stats["total_workstations"] == 1
    assert stats["total_pcs"] == 1
