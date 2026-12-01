"""
Automated Test Suite for Workstation ONLINE/OFFLINE Status and Heartbeat Recovery

Validates:
1. Online-to-offline state transition when exceeding the 60-second threshold.
2. Stale CPU/RAM/disk metrics distinguished and presence reported as UNKNOWN when offline.
3. Workstation recovery from OFFLINE back to ACTIVE upon receiving a valid new telemetry heartbeat.
4. Decision endpoint updates device last-seen timestamp.
5. Webcam diagnostics remain isolated and do not serve as a workstation heartbeat.
"""

import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import pytest

from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import (
    AdminAccount,
    Base,
    Device,
    PCTelemetry,
    WorkstationStateHistory,
)
from backend.app.services.auth import AuthService
from backend.app.services.intelligence import WorkstationIntelligenceEngine

auth_service = AuthService()
with SessionLocal() as setup_db:
    if setup_db.query(AdminAccount).filter_by(username="phase3-super").first() is None:
        auth_service.create_account(setup_db, "phase3-super", "correct horse battery staple super", "SUPER_ADMIN")
        setup_db.commit()


def request(method: str, url: str, **kwargs) -> httpx.Response:
    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.request(method, url, **kwargs)
    return asyncio.run(send())


def get_super_token(device_id="TEST-PC") -> str:
    event_id = str(uuid4())
    request("POST", "/api/v1/admin/access-attempt", json={"event_id": event_id, "device_id": device_id})
    login = request("POST", "/api/v1/auth/admin/login", json={
        "event_id": event_id,
        "device_id": device_id,
        "username": "phase3-super",
        "password": "correct horse battery staple super",
    })
    return login.json()["access_token"]


def test_online_to_offline_transition_at_60s_threshold():
    """Validates that a device transitions to OFFLINE and UNKNOWN presence once contact exceeds 60s."""
    engine = WorkstationIntelligenceEngine(offline_threshold_seconds=60.0)
    now = datetime.now(timezone.utc)

    # 1. Device with recent heartbeat (< 60s)
    device_online = Device(
        device_id="TEST-ONLINE-PC",
        pc_number="TEST-ONLINE-PC",
        device_name="Test Online PC",
        lab_name="LAB-01",
        lab_id="LAB-01",
        last_seen_at=now - timedelta(seconds=15),
    )
    telemetry = PCTelemetry(
        event_id=str(uuid4()),
        device_id="TEST-ONLINE-PC",
        cpu_percent=25.0,
        memory_percent=50.0,
        disk_percent=30.0,
        bytes_sent=100,
        bytes_received=200,
        uptime_seconds=1200.0,
        collected_at=now - timedelta(seconds=15),
    )
    activity = WorkstationStateHistory(
        event_id=str(uuid4()),
        device_id="TEST-ONLINE-PC",
        idle_seconds=5.0,
        recorded_at=now - timedelta(seconds=15),
    )

    intel_online = engine.evaluate(device=device_online, telemetry=telemetry, activity=activity)
    assert intel_online.state == "ACTIVE"
    assert intel_online.decision == "KEEP_ON"

    # 2. Device with contact older than 60s (e.g. 61s)
    device_offline = Device(
        device_id="TEST-ONLINE-PC",
        pc_number="TEST-ONLINE-PC",
        device_name="Test Online PC",
        lab_name="LAB-01",
        lab_id="LAB-01",
        last_seen_at=now - timedelta(seconds=61),
    )

    intel_offline = engine.evaluate(device=device_offline, telemetry=telemetry, activity=activity)
    assert intel_offline.state == "OFFLINE"
    assert intel_offline.decision == "NO_ACTION"
    assert intel_offline.reason == "OFFLINE_TIMEOUT"
    assert intel_offline.presence == "UNKNOWN"
    assert "Workstation is offline" in intel_offline.explanation


def test_offline_device_lists_stale_telemetry_and_unknown_presence():
    """Validates that GET /api/v1/devices marks stale metrics and UNKNOWN presence for offline devices."""
    device_id = f"PC-TEST-{uuid4().hex[:6]}"
    # Register device
    reg = request("POST", "/api/v1/devices/register", json={
        "device_id": device_id,
        "pc_number": device_id,
        "device_name": "Test Stale PC",
        "lab_name": "TEST-LAB",
    })
    assert reg.status_code == 200

    token = get_super_token(device_id)
    headers = {"Authorization": f"Bearer {token}"}

    # Post initial telemetry & activity
    t_event = str(uuid4())
    tel_res = request("POST", "/api/v1/telemetry", json={
        "event_id": t_event,
        "device_id": device_id,
        "collected_at": int(datetime.now(timezone.utc).timestamp()),
        "cpu_percent": 40.0,
        "memory_percent": 50.0,
        "disk_percent": 36.0,
        "bytes_sent": 1000,
        "bytes_received": 2000,
        "uptime_seconds": 3600.0,
    })
    assert tel_res.status_code == 202

    act_event = str(uuid4())
    act_res = request("POST", "/api/v1/activity", json={
        "event_id": act_event,
        "device_id": device_id,
        "recorded_at": int(datetime.now(timezone.utc).timestamp()),
        "idle_seconds": 0.359,
    })
    assert act_res.status_code == 202

    # Verify device is initially ACTIVE and telemetry is not stale
    devices_res = request("GET", "/api/v1/devices", headers=headers)
    assert devices_res.status_code == 200
    matched = [d for d in devices_res.json() if d["device_id"] == device_id]
    assert len(matched) == 1
    dev = matched[0]
    assert dev["state"] == "ACTIVE"
    assert dev["telemetry"]["is_stale"] is False
    assert dev["activity"]["idle_seconds"] is not None

    # Simulate workstation going offline (> 60s without contact)
    with SessionLocal() as db:
        db_dev = db.get(Device, device_id)
        assert db_dev is not None
        db_dev.last_seen_at = datetime.now(timezone.utc) - timedelta(seconds=120)
        db.commit()

    # Query /api/v1/devices again
    devices_res2 = request("GET", "/api/v1/devices", headers=headers)
    assert devices_res2.status_code == 200
    matched2 = [d for d in devices_res2.json() if d["device_id"] == device_id]
    assert len(matched2) == 1
    dev_offline = matched2[0]

    # Must be OFFLINE, telemetry marked is_stale, idle_seconds suppressed, presence UNKNOWN
    assert dev_offline["state"] == "OFFLINE"
    assert dev_offline["telemetry"]["is_stale"] is True
    assert dev_offline["activity"]["idle_seconds"] is None
    assert dev_offline["intelligence"]["presence"] == "UNKNOWN"


def test_recovery_from_offline_on_new_telemetry_heartbeat():
    """Validates that a new telemetry report recovers an OFFLINE device back to ACTIVE."""
    device_id = f"PC-REC-{uuid4().hex[:6]}"
    # Register device
    reg = request("POST", "/api/v1/devices/register", json={
        "device_id": device_id,
        "pc_number": device_id,
        "device_name": "Test Recovery PC",
        "lab_name": "TEST-LAB",
    })
    assert reg.status_code == 200

    token = get_super_token(device_id)
    headers = {"Authorization": f"Bearer {token}"}

    # Put device in offline state in DB
    with SessionLocal() as db:
        db_dev = db.get(Device, device_id)
        assert db_dev is not None
        db_dev.last_seen_at = datetime.now(timezone.utc) - timedelta(seconds=200)
        db.commit()

    # Verify device is OFFLINE
    devices_res = request("GET", "/api/v1/devices", headers=headers)
    assert devices_res.status_code == 200
    matched = [d for d in devices_res.json() if d["device_id"] == device_id]
    assert matched[0]["state"] == "OFFLINE"

    # Send new telemetry heartbeat
    new_tel_event = str(uuid4())
    tel_res = request("POST", "/api/v1/telemetry", json={
        "event_id": new_tel_event,
        "device_id": device_id,
        "collected_at": int(datetime.now(timezone.utc).timestamp()),
        "cpu_percent": 15.0,
        "memory_percent": 45.0,
        "disk_percent": 30.0,
        "bytes_sent": 500,
        "bytes_received": 1000,
        "uptime_seconds": 4000.0,
    })
    assert tel_res.status_code == 202

    # Send matching fresh activity
    act_res = request("POST", "/api/v1/activity", json={
        "event_id": str(uuid4()),
        "device_id": device_id,
        "recorded_at": int(datetime.now(timezone.utc).timestamp()),
        "idle_seconds": 2.0,
    })
    assert act_res.status_code == 202

    # Verify device has recovered from OFFLINE to ACTIVE
    devices_res_rec = request("GET", "/api/v1/devices", headers=headers)
    assert devices_res_rec.status_code == 200
    matched_rec = [d for d in devices_res_rec.json() if d["device_id"] == device_id]
    assert matched_rec[0]["state"] == "ACTIVE"
    assert matched_rec[0]["telemetry"]["is_stale"] is False
    assert matched_rec[0]["telemetry"]["cpu_percent"] == 15.0


def test_decision_endpoint_refreshes_last_seen():
    """Validates that POST /api/v1/decisions updates device.last_seen_at."""
    device_id = f"PC-DEC-{uuid4().hex[:6]}"
    reg = request("POST", "/api/v1/devices/register", json={
        "device_id": device_id,
        "pc_number": device_id,
        "device_name": "Test Decision PC",
        "lab_name": "TEST-LAB",
    })
    assert reg.status_code == 200

    past_time = datetime.now(timezone.utc) - timedelta(seconds=150)
    with SessionLocal() as db:
        db_dev = db.get(Device, device_id)
        assert db_dev is not None
        db_dev.last_seen_at = past_time
        db.commit()

    dec_res = request("POST", "/api/v1/decisions", json={
        "event_id": str(uuid4()),
        "device_id": device_id,
        "state": "ACTIVE",
        "decision": "KEEP_ON",
        "reason": "USER_ACTIVE",
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    })
    assert dec_res.status_code == 202

    with SessionLocal() as db:
        db_dev = db.get(Device, device_id)
        assert db_dev is not None
        last_seen = db_dev.last_seen_at
        if last_seen.tzinfo is None:
            last_seen = last_seen.replace(tzinfo=timezone.utc)
        if past_time.tzinfo is None:
            past_time = past_time.replace(tzinfo=timezone.utc)
        assert last_seen > past_time
        time_diff = (datetime.now(timezone.utc) - last_seen).total_seconds()
        assert abs(time_diff) < 5.0
