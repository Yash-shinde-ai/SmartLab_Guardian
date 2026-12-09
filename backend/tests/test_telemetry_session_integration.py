"""Integration and regression tests for:
1. >2 GB network counter persistence (BigInteger / BIGINT) and Alembic migration integrity.
2. Device session FK integrity, missing/expired/invalid session handling, and rollback safety.
3. Stale/out-of-order telemetry, activity, and decision protection without overwriting live status.
4. Heartbeat independence from telemetry failures.
"""

from __future__ import annotations

import asyncio
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import BigInteger, create_engine, event, inspect, text
from sqlalchemy.exc import IntegrityError

from backend.app.core.database import SessionLocal, commit_with_rollback
from backend.app.main import app
from backend.app.models.models import (
    AdminAccount,
    DecisionEvent,
    Device,
    DeviceSession,
    Lab,
    PCTelemetry,
    WorkstationStateHistory,
)
from backend.app.services.auth import AuthService


def request(method: str, url: str, **kwargs) -> httpx.Response:
    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.request(method, url, **kwargs)

    return asyncio.run(send())


def _register_device(device_id: str, lab_name: str = "INTEGRATION-LAB") -> str:
    resp = request(
        "POST",
        "/api/v1/devices/register",
        json={
            "device_id": device_id,
            "pc_number": device_id,
            "device_name": device_id,
            "lab_name": lab_name,
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["device_token"]


def _super_headers(device_id: str) -> dict[str, str]:
    auth = AuthService()
    with SessionLocal() as db:
        if db.query(AdminAccount).filter_by(username="phase3-super").first() is None:
            auth.create_account(db, "phase3-super", "correct horse battery staple super", "SUPER_ADMIN")
            db.commit()
    event_id = str(uuid4())
    assert request("POST", "/api/v1/admin/access-attempt", json={"event_id": event_id, "device_id": device_id}).status_code == 200
    login = request(
        "POST",
        "/api/v1/auth/admin/login",
        json={
            "event_id": event_id,
            "device_id": device_id,
            "username": "phase3-super",
            "password": "correct horse battery staple super",
        },
    )
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def test_telemetry_above_2gb_persists_complete_network_counters():
    """Verify >2GB (signed 32-bit INT overflow) counters persist with exact 64-bit values."""
    device_id = f"PC-BIGINT-{uuid4().hex[:6]}"
    device_token = _register_device(device_id)
    headers = _super_headers(device_id)

    bytes_sent = 2_011_591_028
    bytes_received = 6_653_425_693  # > 6 GiB, exceeds 2,147,483,647
    event_id = str(uuid4())
    resp = request(
        "POST",
        "/api/v1/telemetry",
        json={
            "event_id": event_id,
            "device_id": device_id,
            "collected_at": datetime.now(timezone.utc).timestamp(),
            "cpu_percent": 35.2,
            "memory_percent": 50.2,
            "disk_percent": 36.3,
            "bytes_sent": bytes_sent,
            "bytes_received": bytes_received,
            "uptime_seconds": 57718.2,
        },
    )
    assert resp.status_code == 202, resp.text

    with SessionLocal() as db:
        row = db.query(PCTelemetry).filter_by(event_id=event_id).one()
        assert row.bytes_sent == bytes_sent
        assert row.bytes_received == bytes_received

    devices_resp = request("GET", "/api/v1/devices", headers=headers)
    assert devices_resp.status_code == 200
    dev = next(d for d in devices_resp.json() if d["device_id"] == device_id)
    assert dev["telemetry"]["bytes_sent"] == bytes_sent
    assert dev["telemetry"]["bytes_received"] == bytes_received


def test_telemetry_rejects_counters_above_signed_bigint_max():
    """Verify values exceeding 64-bit signed BIGINT max fail cleanly with 422."""
    device_id = f"PC-OVERFLOW-{uuid4().hex[:6]}"
    _register_device(device_id)

    resp = request(
        "POST",
        "/api/v1/telemetry",
        json={
            "event_id": str(uuid4()),
            "device_id": device_id,
            "collected_at": datetime.now(timezone.utc).timestamp(),
            "cpu_percent": 10.0,
            "memory_percent": 20.0,
            "disk_percent": 30.0,
            "bytes_sent": 100,
            "bytes_received": 9_223_372_036_854_775_808,  # 2^63
            "uptime_seconds": 100.0,
        },
    )
    assert resp.status_code == 422


def test_valid_device_session_allows_telemetry_and_decision_recording():
    """Valid active device session links cleanly to DecisionEvent."""
    device_id = f"PC-VALID-SESS-{uuid4().hex[:6]}"
    _register_device(device_id)

    session_id = str(uuid4())
    sess_resp = request(
        "POST",
        "/api/v1/device-sessions",
        json={
            "event_id": str(uuid4()),
            "session_id": session_id,
            "device_id": device_id,
            "mode": "USER / STUDENT MODE",
        },
    )
    assert sess_resp.status_code == 200
    assert sess_resp.json()["session_id"] == session_id

    tel_resp = request(
        "POST",
        "/api/v1/telemetry",
        json={
            "event_id": str(uuid4()),
            "device_id": device_id,
            "collected_at": datetime.now(timezone.utc).timestamp(),
            "cpu_percent": 12.0,
            "memory_percent": 30.0,
            "disk_percent": 25.0,
            "bytes_sent": 2_200_000_000,
            "bytes_received": 3_400_000_000,
            "uptime_seconds": 500.0,
        },
    )
    assert tel_resp.status_code == 202

    dec_event_id = str(uuid4())
    dec_resp = request(
        "POST",
        "/api/v1/decisions",
        json={
            "event_id": dec_event_id,
            "device_id": device_id,
            "device_session_id": session_id,
            "state": "ACTIVE",
            "decision": "KEEP_ON",
            "reason": "USER_INPUT",
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    assert dec_resp.status_code == 202

    with SessionLocal() as db:
        row = db.get(DecisionEvent, dec_event_id)
        assert row is not None
        assert row.device_session_id == session_id


def test_missing_and_expired_device_sessions_handled_safely():
    """Missing or stopped device_session_id does not trigger FK violation on nullable DecisionEvent."""
    device_id = f"PC-MISS-SESS-{uuid4().hex[:6]}"
    _register_device(device_id)

    # 1. Missing session UUID
    missing_dec_id = str(uuid4())
    missing_resp = request(
        "POST",
        "/api/v1/decisions",
        json={
            "event_id": missing_dec_id,
            "device_id": device_id,
            "device_session_id": str(uuid4()),
            "state": "UNKNOWN",
            "decision": "KEEP_ON",
            "reason": "WORKLOAD_UNKNOWN",
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    assert missing_resp.status_code == 202, missing_resp.text

    with SessionLocal() as db:
        row = db.get(DecisionEvent, missing_dec_id)
        assert row is not None
        assert row.device_session_id is None

    # 2. Expired / stopped session UUID
    stopped_session_id = str(uuid4())
    assert request(
        "POST",
        "/api/v1/device-sessions",
        json={
            "event_id": str(uuid4()),
            "session_id": stopped_session_id,
            "device_id": device_id,
            "mode": "USER / STUDENT MODE",
        },
    ).status_code == 200
    assert request(
        "POST",
        f"/api/v1/device-sessions/{stopped_session_id}/end",
        json={"event_id": str(uuid4()), "ended_at": datetime.now(timezone.utc).timestamp(), "status": "stopped"},
    ).status_code == 200

    expired_dec_id = str(uuid4())
    expired_resp = request(
        "POST",
        "/api/v1/decisions",
        json={
            "event_id": expired_dec_id,
            "device_id": device_id,
            "device_session_id": stopped_session_id,
            "state": "IDLE",
            "decision": "KEEP_ON",
            "reason": "STOPPED_SESSION_REPLAY",
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    assert expired_resp.status_code == 202

    with SessionLocal() as db:
        row = db.get(DecisionEvent, expired_dec_id)
        assert row is not None
        assert row.device_session_id is None


def test_invalid_session_references_rejected_and_fk_enforced(tmp_path: Path):
    """Malformed or cross-device session references are rejected; DB FK remains enforced."""
    dev_a = f"PC-FKA-{uuid4().hex[:6]}"
    dev_b = f"PC-FKB-{uuid4().hex[:6]}"
    _register_device(dev_a)
    _register_device(dev_b)

    sess_a = str(uuid4())
    assert request(
        "POST",
        "/api/v1/device-sessions",
        json={"event_id": str(uuid4()), "session_id": sess_a, "device_id": dev_a, "mode": "USER / STUDENT MODE"},
    ).status_code == 200

    # Malformed session ID -> 422
    bad_fmt = request(
        "POST",
        "/api/v1/decisions",
        json={
            "event_id": str(uuid4()),
            "device_id": dev_a,
            "device_session_id": "not-a-uuid",
            "state": "ACTIVE",
            "decision": "KEEP_ON",
            "reason": "TEST",
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    assert bad_fmt.status_code == 422

    # Cross-device session ID -> 400
    cross_dev = request(
        "POST",
        "/api/v1/decisions",
        json={
            "event_id": str(uuid4()),
            "device_id": dev_b,
            "device_session_id": sess_a,
            "state": "ACTIVE",
            "decision": "KEEP_ON",
            "reason": "CROSS_DEVICE",
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    assert cross_dev.status_code == 400

    # Verify foreign key constraint is physically enforced at the database layer
    fk_db_path = tmp_path / "fk_check.sqlite"
    fk_engine = create_engine(f"sqlite:///{fk_db_path.as_posix()}")

    @event.listens_for(fk_engine, "connect")
    def _enable_fk(dbapi_conn, _rec):
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    try:
        from backend.app.models.models import Base

        Base.metadata.create_all(fk_engine)
        with fk_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO devices (device_id, pc_number, device_name, lab_name) "
                    "VALUES ('PC-FK', 'PC-FK', 'PC-FK', 'LAB-FK')"
                )
            )
        with pytest.raises(IntegrityError):
            with fk_engine.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO decision_events "
                        "(event_id, device_id, device_session_id, state, decision, reason, recorded_at) "
                        "VALUES (:eid, 'PC-FK', :sid, 'ACTIVE', 'KEEP_ON', 'TEST', CURRENT_TIMESTAMP)"
                    ),
                    {"eid": str(uuid4()), "sid": str(uuid4())},
                )
    finally:
        fk_engine.dispose()


def test_failed_database_commit_rolls_back_cleanly(tmp_path: Path):
    """Failed commits roll back cleanly and leave the SQLAlchemy Session usable."""
    db_path = tmp_path / "rollback_check.sqlite"
    test_engine = create_engine(f"sqlite:///{db_path.as_posix()}")

    @event.listens_for(test_engine, "connect")
    def _enable_fk(dbapi_conn, _rec):
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    try:
        from backend.app.models.models import Base
        from sqlalchemy.orm import sessionmaker

        Base.metadata.create_all(test_engine)
        LocalSession = sessionmaker(bind=test_engine, expire_on_commit=False)

        with LocalSession() as db:
            db.add(Device(device_id="PC-RB", pc_number="PC-RB", device_name="PC-RB", lab_name="LAB-RB"))
            commit_with_rollback(db)

            # Attempt an invalid FK insert and confirm commit_with_rollback cleans up the session
            db.add(
                DecisionEvent(
                    event_id=str(uuid4()),
                    device_id="PC-RB",
                    device_session_id=str(uuid4()),
                    state="UNKNOWN",
                    decision="KEEP_ON",
                    reason="BAD_FK",
                    recorded_at=datetime.now(timezone.utc),
                )
            )
            with pytest.raises(IntegrityError):
                commit_with_rollback(db)

            # Session must still be usable without PendingRollbackError
            valid_event_id = str(uuid4())
            db.add(
                DecisionEvent(
                    event_id=valid_event_id,
                    device_id="PC-RB",
                    device_session_id=None,
                    state="ACTIVE",
                    decision="KEEP_ON",
                    reason="RECOVERED_AFTER_ROLLBACK",
                    recorded_at=datetime.now(timezone.utc),
                )
            )
            commit_with_rollback(db)
            assert db.get(DecisionEvent, valid_event_id) is not None
    finally:
        test_engine.dispose()


def test_old_telemetry_does_not_overwrite_newer_live_status():
    """Out-of-order / month-old telemetry is preserved historically without overwriting live status."""
    device_id = f"PC-STALE-{uuid4().hex[:6]}"
    _register_device(device_id)
    headers = _super_headers(device_id)

    now_utc = datetime.now(timezone.utc)

    # Send fresh Dec-2 live telemetry and activity
    fresh_tel_id = str(uuid4())
    assert request(
        "POST",
        "/api/v1/telemetry",
        json={
            "event_id": fresh_tel_id,
            "device_id": device_id,
            "collected_at": now_utc.timestamp(),
            "cpu_percent": 14.0,
            "memory_percent": 32.0,
            "disk_percent": 20.0,
            "bytes_sent": 1000,
            "bytes_received": 2000,
            "uptime_seconds": 3600.0,
        },
    ).status_code == 202

    fresh_act_id = str(uuid4())
    assert request(
        "POST",
        "/api/v1/activity",
        json={
            "event_id": fresh_act_id,
            "device_id": device_id,
            "recorded_at": now_utc.timestamp(),
            "idle_seconds": 1.0,
        },
    ).status_code == 202

    # Verify live state is ACTIVE with fresh CPU 14.0
    dev_before = next(d for d in request("GET", "/api/v1/devices", headers=headers).json() if d["device_id"] == device_id)
    assert dev_before["state"] == "ACTIVE"
    assert dev_before["telemetry"]["cpu_percent"] == 14.0
    assert dev_before["telemetry"]["is_stale"] is False

    # Replay stale Nov-3 telemetry (29 days earlier, 98% CPU) and stale activity (1200s idle)
    nov3_time = now_utc - timedelta(days=29)
    stale_tel_id = str(uuid4())
    stale_resp = request(
        "POST",
        "/api/v1/telemetry",
        json={
            "event_id": stale_tel_id,
            "device_id": device_id,
            "collected_at": nov3_time.timestamp(),
            "cpu_percent": 98.0,
            "memory_percent": 95.0,
            "disk_percent": 80.0,
            "bytes_sent": 2_011_591_028,
            "bytes_received": 2_158_882_903,
            "uptime_seconds": 57718.0,
        },
    )
    assert stale_resp.status_code == 202

    stale_act_id = str(uuid4())
    assert request(
        "POST",
        "/api/v1/activity",
        json={
            "event_id": stale_act_id,
            "device_id": device_id,
            "recorded_at": nov3_time.timestamp(),
            "idle_seconds": 1200.0,
        },
    ).status_code == 202

    stale_dec_id = str(uuid4())
    assert request(
        "POST",
        "/api/v1/decisions",
        json={
            "event_id": stale_dec_id,
            "device_id": device_id,
            "state": "UNKNOWN",
            "decision": "KEEP_ON",
            "reason": "STALE_NOV3_DECISION",
            "recorded_at": nov3_time.isoformat(),
        },
    ).status_code == 202

    # Historical rows must be preserved in DB
    with SessionLocal() as db:
        assert db.query(PCTelemetry).filter_by(event_id=stale_tel_id).one().cpu_percent == 98.0
        stale_act_row = db.query(WorkstationStateHistory).filter_by(event_id=stale_act_id).one()
        assert stale_act_row.idle_seconds == 1200.0
        assert stale_act_row.is_fresh is False
        assert db.get(DecisionEvent, stale_dec_id) is not None

    # Live dashboard state and metrics MUST remain the newer Dec-2 values
    dev_after = next(d for d in request("GET", "/api/v1/devices", headers=headers).json() if d["device_id"] == device_id)
    assert dev_after["state"] == "ACTIVE"
    assert dev_after["telemetry"]["event_id"] == fresh_tel_id
    assert dev_after["telemetry"]["cpu_percent"] == 14.0
    assert dev_after["activity"]["event_id"] == fresh_act_id
    assert dev_after["activity"]["idle_seconds"] == 1.0

    state_resp = request("GET", f"/api/v1/devices/{device_id}/state", headers=headers)
    assert state_resp.status_code == 200
    assert state_resp.json()["state"] == "ACTIVE"


def test_stale_telemetry_does_not_bring_offline_device_online():
    """Replaying historical telemetry for an offline device must not spoof a live heartbeat."""
    device_id = f"PC-OFFLINE-STALE-{uuid4().hex[:6]}"
    _register_device(device_id)
    headers = _super_headers(device_id)

    with SessionLocal() as db:
        dev = db.get(Device, device_id)
        assert dev is not None
        dev.last_seen_at = datetime.now(timezone.utc) - timedelta(seconds=300)
        db.commit()

    stale_time = datetime.now(timezone.utc) - timedelta(days=29)
    resp = request(
        "POST",
        "/api/v1/telemetry",
        json={
            "event_id": str(uuid4()),
            "device_id": device_id,
            "collected_at": stale_time.timestamp(),
            "cpu_percent": 25.0,
            "memory_percent": 40.0,
            "disk_percent": 30.0,
            "bytes_sent": 2_500_000_000,
            "bytes_received": 3_500_000_000,
            "uptime_seconds": 100.0,
        },
    )
    assert resp.status_code == 202

    dev_after = next(d for d in request("GET", "/api/v1/devices", headers=headers).json() if d["device_id"] == device_id)
    assert dev_after["state"] == "OFFLINE"


def test_heartbeat_independent_of_telemetry_failures():
    """Heartbeat activates device and succeeds even when telemetry payloads fail validation (422)."""
    device_id = f"PC-HB-IND-{uuid4().hex[:6]}"
    _register_device(device_id)

    # Telemetry fails validation
    bad_tel = request(
        "POST",
        "/api/v1/telemetry",
        json={
            "event_id": str(uuid4()),
            "device_id": device_id,
            "collected_at": datetime.now(timezone.utc).timestamp(),
            "cpu_percent": 150.0,  # invalid > 100
            "memory_percent": 30.0,
            "disk_percent": 30.0,
            "bytes_sent": 100,
            "bytes_received": 200,
            "uptime_seconds": 10.0,
        },
    )
    assert bad_tel.status_code == 422

    # Heartbeat still succeeds cleanly
    hb = request(
        "POST",
        f"/api/v1/devices/{device_id}/heartbeat",
        json={"device_id": device_id, "pc_number": device_id, "status": "active"},
    )
    assert hb.status_code == 200
    assert hb.json()["state"] == "ACTIVE"


def test_alembic_migration_preserves_existing_telemetry_and_alters_to_bigint(tmp_path: Path):
    """Upgrade from pre-fix revision to head preserves existing telemetry rows and upgrades column type."""
    db_path = tmp_path / "alembic_bigint.sqlite"
    db_url = f"sqlite:///{db_path.resolve().as_posix()}"
    prev_url = os.environ.get("SMARTLAB_DATABASE_URL")
    os.environ["SMARTLAB_DATABASE_URL"] = db_url

    project_root = Path(__file__).resolve().parents[2]
    alembic_cfg = Config(str(project_root / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))

    try:
        # Upgrade to the revision just before our BigInteger migration
        command.upgrade(alembic_cfg, "9c2d1e4f5a6b")

        engine = create_engine(db_url)
        try:
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO devices (device_id, pc_number, device_name, lab_name) "
                        "VALUES ('PC-MIG', 'PC-MIG', 'PC-MIG', 'LAB-MIG')"
                    )
                )
                conn.execute(
                    text(
                        "INSERT INTO pc_telemetry "
                        "(event_id, device_id, collected_at, cpu_percent, memory_percent, disk_percent, bytes_sent, bytes_received, uptime_seconds) "
                        "VALUES ('ev-existing-1', 'PC-MIG', CURRENT_TIMESTAMP, 12.5, 45.0, 30.0, 123456, 654321, 900.0)"
                    )
                )
        finally:
            engine.dispose()

        # Upgrade to head (b4e2c8a1f3d7)
        command.upgrade(alembic_cfg, "head")

        engine2 = create_engine(db_url)
        try:
            insp = inspect(engine2)
            cols = {c["name"]: c for c in insp.get_columns("pc_telemetry")}
            assert isinstance(cols["bytes_sent"]["type"], BigInteger) or "BIGINT" in str(cols["bytes_sent"]["type"]).upper()
            assert isinstance(cols["bytes_received"]["type"], BigInteger) or "BIGINT" in str(cols["bytes_received"]["type"]).upper()

            with engine2.begin() as conn:
                existing_row = conn.execute(
                    text("SELECT event_id, bytes_sent, bytes_received FROM pc_telemetry WHERE event_id = 'ev-existing-1'")
                ).one()
                assert existing_row == ("ev-existing-1", 123456, 654321)

                # Insert >2GB row post-migration
                conn.execute(
                    text(
                        "INSERT INTO pc_telemetry "
                        "(event_id, device_id, collected_at, cpu_percent, memory_percent, disk_percent, bytes_sent, bytes_received, uptime_seconds) "
                        "VALUES ('ev-bigint-1', 'PC-MIG', CURRENT_TIMESTAMP, 22.0, 50.0, 35.0, 2011591028, 2158882903, 1000.0)"
                    )
                )
                big_row = conn.execute(
                    text("SELECT bytes_sent, bytes_received FROM pc_telemetry WHERE event_id = 'ev-bigint-1'")
                ).one()
                assert big_row == (2_011_591_028, 2_158_882_903)
        finally:
            engine2.dispose()
    finally:
        if prev_url is None:
            os.environ.pop("SMARTLAB_DATABASE_URL", None)
        else:
            os.environ["SMARTLAB_DATABASE_URL"] = prev_url



def test_legacy_activity_missing_recorded_at_with_interaction_preserves_history_without_touching_live_state():
    """Legacy buffered activity lacking recorded_at but carrying last_user_interaction:
    - Does NOT assign current server time.
    - Preserves historical WorkstationStateHistory with derived timestamp.
    - Cannot mark an OFFLINE device online or overwrite newer live status/decisions.
    """
    device_id = f"PC-LEGACY-ACT-{uuid4().hex[:6]}"
    _register_device(device_id)
    headers = _super_headers(device_id)

    # Set device OFFLINE (last_seen_at 5 minutes ago)
    offline_seen = datetime.now(timezone.utc) - timedelta(seconds=300)
    with SessionLocal() as db:
        dev = db.get(Device, device_id)
        assert dev is not None
        dev.last_seen_at = offline_seen
        db.commit()
        decisions_before = db.query(DecisionEvent).filter_by(device_id=device_id).count()

    # Exact legacy payload structure observed in agent/data/events.jsonl (no recorded_at)
    legacy_interaction_ts = (datetime.now(timezone.utc) - timedelta(days=29)).timestamp()
    legacy_idle = 0.015
    legacy_event_id = str(uuid4())
    resp = request(
        "POST",
        "/api/v1/activity",
        json={
            "event_id": legacy_event_id,
            "device_id": device_id,
            "device_session_id": str(uuid4()),
            "last_user_interaction": legacy_interaction_ts,
            "last_interaction": legacy_interaction_ts,
            "idle_seconds": legacy_idle,
        },
    )
    assert resp.status_code == 202, resp.text

    with SessionLocal() as db:
        stored = db.query(WorkstationStateHistory).filter_by(event_id=legacy_event_id).one()
        stored_ts = stored.recorded_at
        if stored_ts.tzinfo is None:
            stored_ts = stored_ts.replace(tzinfo=timezone.utc)
        # Must NOT have assigned current server time; must match derived interaction + idle
        assert abs(stored_ts.timestamp() - (legacy_interaction_ts + legacy_idle)) < 1.0
        assert (datetime.now(timezone.utc) - stored_ts).total_seconds() > 86400

        dev_after = db.get(Device, device_id)
        assert dev_after is not None
        last_seen_after = dev_after.last_seen_at
        if last_seen_after.tzinfo is None:
            last_seen_after = last_seen_after.replace(tzinfo=timezone.utc)
        assert abs((last_seen_after - offline_seen).total_seconds()) < 1.0
        assert db.query(DecisionEvent).filter_by(device_id=device_id).count() == decisions_before

    # Device must remain OFFLINE
    dev_dto = next(d for d in request("GET", "/api/v1/devices", headers=headers).json() if d["device_id"] == device_id)
    assert dev_dto["state"] == "OFFLINE"


def test_legacy_activity_missing_recorded_at_cannot_overwrite_newer_live_activity():
    """Replaying a legacy activity event (no recorded_at) after a newer live activity event keeps live state intact."""
    device_id = f"PC-LEGACY-LIVE-{uuid4().hex[:6]}"
    _register_device(device_id)
    headers = _super_headers(device_id)

    now_utc = datetime.now(timezone.utc)
    live_act_id = str(uuid4())
    assert request(
        "POST",
        "/api/v1/activity",
        json={
            "event_id": live_act_id,
            "device_id": device_id,
            "recorded_at": now_utc.timestamp(),
            "idle_seconds": 2.0,
        },
    ).status_code == 202

    # Replay legacy Nov-3 payload (missing recorded_at, 900s idle) after newer Dec-2 live activity
    legacy_interaction_ts = (now_utc - timedelta(days=29)).timestamp() - 900.0
    legacy_event_id = str(uuid4())
    assert request(
        "POST",
        "/api/v1/activity",
        json={
            "event_id": legacy_event_id,
            "device_id": device_id,
            "last_user_interaction": legacy_interaction_ts,
            "last_interaction": legacy_interaction_ts,
            "idle_seconds": 900.0,
        },
    ).status_code == 202

    # Physically impossible future-derived legacy payload must also be rejected (422)
    future_bad_resp = request(
        "POST",
        "/api/v1/activity",
        json={
            "event_id": str(uuid4()),
            "device_id": device_id,
            "last_user_interaction": now_utc.timestamp() - 5.0,
            "last_interaction": now_utc.timestamp() - 5.0,
            "idle_seconds": 900.0,
        },
    )
    assert future_bad_resp.status_code == 422

    # Live state and latest activity MUST remain the Dec-2 values
    dev_dto = next(d for d in request("GET", "/api/v1/devices", headers=headers).json() if d["device_id"] == device_id)
    assert dev_dto["state"] == "ACTIVE"
    assert dev_dto["activity"]["event_id"] == live_act_id
    assert dev_dto["activity"]["idle_seconds"] == 2.0


def test_legacy_activity_without_any_timestamp_is_rejected_and_does_not_affect_state():
    """Activity event with neither recorded_at nor interaction timestamp is rejected (422) without touching state."""
    device_id = f"PC-NO-TS-{uuid4().hex[:6]}"
    _register_device(device_id)
    headers = _super_headers(device_id)

    offline_seen = datetime.now(timezone.utc) - timedelta(seconds=300)
    with SessionLocal() as db:
        dev = db.get(Device, device_id)
        assert dev is not None
        dev.last_seen_at = offline_seen
        db.commit()

    bad_event_id = str(uuid4())
    resp = request(
        "POST",
        "/api/v1/activity",
        json={
            "event_id": bad_event_id,
            "device_id": device_id,
            "idle_seconds": 1.0,
        },
    )
    assert resp.status_code == 422

    with SessionLocal() as db:
        assert db.query(WorkstationStateHistory).filter_by(event_id=bad_event_id).first() is None
        dev_after = db.get(Device, device_id)
        assert dev_after is not None
        last_seen_after = dev_after.last_seen_at
        if last_seen_after.tzinfo is None:
            last_seen_after = last_seen_after.replace(tzinfo=timezone.utc)
        assert abs((last_seen_after - offline_seen).total_seconds()) < 1.0

    dev_dto = next(d for d in request("GET", "/api/v1/devices", headers=headers).json() if d["device_id"] == device_id)
    assert dev_dto["state"] == "OFFLINE"


def test_alembic_upgrade_from_prod_revision_and_downgrade_roundtrip(tmp_path: Path):
    """Verify isolated upgrade 7a4f3b2c1d90 -> head (9c2d1e4f5a6b -> b4e2c8a1f3d7 -> c8f1a4d9e2b3) and clean downgrade back to 7a4f3b2c1d90."""
    db_path = tmp_path / "alembic_roundtrip.sqlite"
    db_url = f"sqlite:///{db_path.resolve().as_posix()}"
    prev_url = os.environ.get("SMARTLAB_DATABASE_URL")
    os.environ["SMARTLAB_DATABASE_URL"] = db_url

    project_root = Path(__file__).resolve().parents[2]
    alembic_cfg = Config(str(project_root / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))

    try:
        # Start at current production revision
        command.upgrade(alembic_cfg, "7a4f3b2c1d90")
        engine = create_engine(db_url)
        try:
            assert "alerts" not in inspect(engine).get_table_names()
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO devices (device_id, pc_number, device_name, lab_name) "
                        "VALUES ('PC-RT', 'PC-RT', 'PC-RT', 'LAB-RT')"
                    )
                )
                conn.execute(
                    text(
                        "INSERT INTO pc_telemetry "
                        "(event_id, device_id, collected_at, cpu_percent, memory_percent, disk_percent, bytes_sent, bytes_received, uptime_seconds) "
                        "VALUES ('ev-rt-1', 'PC-RT', CURRENT_TIMESTAMP, 10.0, 20.0, 30.0, 1000, 2000, 50.0)"
                    )
                )
                conn.execute(
                    text(
                        "INSERT INTO workstation_state_history "
                        "(event_id, device_id, recorded_at, idle_seconds) "
                        "VALUES ('act-rt-1', 'PC-RT', CURRENT_TIMESTAMP, 12.0)"
                    )
                )
        finally:
            engine.dispose()

        # Upgrade from 7a4f3b2c1d90 -> head (applies 9c2d1e4f5a6b, b4e2c8a1f3d7, c8f1a4d9e2b3)
        command.upgrade(alembic_cfg, "head")
        engine_up = create_engine(db_url)
        try:
            insp_up = inspect(engine_up)
            assert "alerts" in insp_up.get_table_names()
            cols = {c["name"]: c for c in insp_up.get_columns("pc_telemetry")}
            assert "BIGINT" in str(cols["bytes_sent"]["type"]).upper()
            assert "BIGINT" in str(cols["bytes_received"]["type"]).upper()
            act_cols = {c["name"]: c for c in insp_up.get_columns("workstation_state_history")}
            assert "is_fresh" in act_cols
            assert act_cols["is_fresh"]["nullable"] is False
            with engine_up.begin() as conn:
                act_row = conn.execute(
                    text("SELECT idle_seconds, is_fresh FROM workstation_state_history WHERE event_id = 'act-rt-1'")
                ).one()
                assert act_row[0] == 12.0
                assert bool(act_row[1]) is False

                # Newly inserted row omitting is_fresh uses column server_default=TRUE
                conn.execute(
                    text(
                        "INSERT INTO workstation_state_history "
                        "(event_id, device_id, recorded_at, idle_seconds) "
                        "VALUES ('act-rt-new-default', 'PC-RT', CURRENT_TIMESTAMP, 4.0)"
                    )
                )
                new_row = conn.execute(
                    text("SELECT idle_seconds, is_fresh FROM workstation_state_history WHERE event_id = 'act-rt-new-default'")
                ).one()
                assert new_row[0] == 4.0
                assert bool(new_row[1]) is True
        finally:
            engine_up.dispose()

        # Downgrade cleanly back to 7a4f3b2c1d90
        command.downgrade(alembic_cfg, "7a4f3b2c1d90")
        engine_down = create_engine(db_url)
        try:
            insp_down = inspect(engine_down)
            assert "alerts" not in insp_down.get_table_names()
            assert "is_fresh" not in {c["name"] for c in insp_down.get_columns("workstation_state_history")}
            cols_down = {c["name"]: c for c in insp_down.get_columns("pc_telemetry")}
            assert "INT" in str(cols_down["bytes_sent"]["type"]).upper()
            with engine_down.begin() as conn:
                row = conn.execute(
                    text("SELECT bytes_sent, bytes_received FROM pc_telemetry WHERE event_id = 'ev-rt-1'")
                ).one()
                assert row == (1000, 2000)
                act_down = conn.execute(
                    text("SELECT idle_seconds FROM workstation_state_history WHERE event_id = 'act-rt-1'")
                ).one()
                assert act_down == (12.0,)
        finally:
            engine_down.dispose()
    finally:
        if prev_url is None:
            os.environ.pop("SMARTLAB_DATABASE_URL", None)
        else:
            os.environ["SMARTLAB_DATABASE_URL"] = prev_url



def test_get_devices_prefers_latest_valid_fresh_activity_over_newer_historical():
    """When a recent (<120s) legacy/historical activity (is_fresh=False) has a newer timestamp
    than a valid fresh activity record, GET /api/v1/devices and intelligence must prefer the fresh record."""
    device_id = f"PC-PREF-FRESH-{uuid4().hex[:6]}"
    _register_device(device_id)
    headers = _super_headers(device_id)

    now_utc = datetime.now(timezone.utc)
    # 1. Valid fresh activity from 20s ago showing active user (idle 1.0s)
    fresh_act_id = str(uuid4())
    assert request(
        "POST",
        "/api/v1/activity",
        json={
            "event_id": fresh_act_id,
            "device_id": device_id,
            "recorded_at": (now_utc - timedelta(seconds=20)).timestamp(),
            "idle_seconds": 1.0,
        },
    ).status_code == 202

    # 2. Recent (<120s) legacy activity WITHOUT recorded_at whose derived time is 5s ago (newer!)
    #    with idle_seconds=900.0 -> marked is_fresh=False.
    legacy_act_id = str(uuid4())
    legacy_derived_ts = (now_utc - timedelta(seconds=5)).timestamp()
    legacy_interaction_ts = legacy_derived_ts - 900.0
    assert request(
        "POST",
        "/api/v1/activity",
        json={
            "event_id": legacy_act_id,
            "device_id": device_id,
            "last_user_interaction": legacy_interaction_ts,
            "last_interaction": legacy_interaction_ts,
            "idle_seconds": 900.0,
        },
    ).status_code == 202

    # Historical row is preserved in DB for audit/analytics
    with SessionLocal() as db:
        hist_row = db.query(WorkstationStateHistory).filter_by(event_id=legacy_act_id).one()
        assert hist_row.idle_seconds == 900.0
        assert hist_row.is_fresh is False

    # GET /api/v1/devices must prefer the valid fresh record, not the historical 900s idle row
    dev_dto = next(d for d in request("GET", "/api/v1/devices", headers=headers).json() if d["device_id"] == device_id)
    assert dev_dto["state"] == "ACTIVE"
    assert dev_dto["intelligence"]["reason"] == "RECENT_USER_INPUT"
    assert dev_dto["activity"]["event_id"] == fresh_act_id
    assert dev_dto["activity"]["idle_seconds"] == 1.0
    assert dev_dto["activity"]["is_stale"] is False


def test_recent_historical_activity_with_missing_fresh_activity_cannot_determine_live_state():
    """With NO fresh activity record, a recent (<120s) historical activity record (is_fresh=False,
    idle_seconds=900.0) must NOT classify an online workstation as IDLE in intelligence or stats."""
    device_id = f"PC-NO-FRESH-{uuid4().hex[:6]}"
    _register_device(device_id)
    headers = _super_headers(device_id)

    # Keep device online via heartbeat
    assert request(
        "POST",
        f"/api/v1/devices/{device_id}/heartbeat",
        json={"device_id": device_id, "pc_number": device_id, "status": "active"},
    ).status_code == 200

    stats_before = request("GET", "/api/v1/dashboard/stats", headers=headers).json()

    # Post a recent (<120s) legacy activity event lacking recorded_at with idle_seconds=900.0
    now_utc = datetime.now(timezone.utc)
    legacy_act_id = str(uuid4())
    legacy_interaction_ts = (now_utc - timedelta(seconds=10)).timestamp() - 900.0
    assert request(
        "POST",
        "/api/v1/activity",
        json={
            "event_id": legacy_act_id,
            "device_id": device_id,
            "last_user_interaction": legacy_interaction_ts,
            "last_interaction": legacy_interaction_ts,
            "idle_seconds": 900.0,
        },
    ).status_code == 202

    dev_dto = next(d for d in request("GET", "/api/v1/devices", headers=headers).json() if d["device_id"] == device_id)
    # Effective state comes from live heartbeat (ACTIVE), NEVER IDLE from historical activity;
    # and is_fresh=False records are excluded from live activity display & evaluation.
    assert dev_dto["state"] == "ACTIVE"
    assert dev_dto["intelligence"]["state"] == "UNKNOWN"
    assert dev_dto["intelligence"]["reason"] == "ACTIVITY_MISSING"
    assert dev_dto["activity"] is None

    # Historical row remains preserved in DB with is_fresh=False
    with SessionLocal() as db:
        preserved = db.query(WorkstationStateHistory).filter_by(event_id=legacy_act_id).one()
        assert preserved.is_fresh is False
        assert preserved.idle_seconds == 900.0

    stats_after = request("GET", "/api/v1/dashboard/stats", headers=headers).json()
    assert stats_after["idle_workstations"] == stats_before["idle_workstations"]

    # Also verify direct WorkstationStateHistory(..., is_fresh=False) cannot drive intelligence
    from backend.app.services.intelligence import WorkstationIntelligenceEngine

    with SessionLocal() as db:
        dev = db.get(Device, device_id)
        assert dev is not None
        explicit_hist = WorkstationStateHistory(
            event_id=str(uuid4()),
            device_id=device_id,
            recorded_at=now_utc - timedelta(seconds=5),
            idle_seconds=900.0,
            is_fresh=False,
        )
        intel = WorkstationIntelligenceEngine().evaluate(device=dev, activity=explicit_hist, now=now_utc)
        assert intel.state == "UNKNOWN"
        assert intel.reason == "ACTIVITY_STALE"


def test_offline_device_consistent_across_rest_and_websocket_despite_recent_historical_activity():
    """An offline device with a recent (<120s) historical activity record and old DecisionEvent
    must consistently report OFFLINE across /devices, /devices/{id}/state, /labs, and WebSocket snapshot."""
    from starlette.testclient import TestClient

    device_id = "PC-01"
    with SessionLocal() as db:
        existing_device = db.get(Device, device_id)
        if existing_device is not None:
            lab_id = existing_device.lab_id
            if lab_id is None:
                existing_lab = db.query(Lab).filter_by(name=existing_device.lab_name).first()
                lab_id = existing_lab.lab_id if existing_lab is not None else existing_device.lab_name
        else:
            lab_id = "LAB-CONSISTENCY"
    _register_device(device_id, lab_name=lab_id)
    headers = _super_headers(device_id)
    token = headers["Authorization"].split(" ", 1)[1]

    # Record an older active DecisionEvent, then mark device OFFLINE (>30s heartbeat timeout)
    now_utc = datetime.now(timezone.utc)
    assert request(
        "POST",
        "/api/v1/decisions",
        json={
            "event_id": str(uuid4()),
            "device_id": device_id,
            "state": "ACTIVE",
            "decision": "KEEP_ON",
            "reason": "PREVIOUS_ACTIVE",
            "recorded_at": (now_utc - timedelta(seconds=10)).isoformat(),
        },
    ).status_code == 202

    with SessionLocal() as db:
        dev = db.get(Device, device_id)
        assert dev is not None
        dev.last_seen_at = now_utc - timedelta(seconds=120)
        db.commit()

    # Post a recent (<120s) legacy activity event lacking recorded_at
    legacy_interaction_ts = (now_utc - timedelta(seconds=5)).timestamp() - 900.0
    assert request(
        "POST",
        "/api/v1/activity",
        json={
            "event_id": str(uuid4()),
            "device_id": device_id,
            "last_user_interaction": legacy_interaction_ts,
            "last_interaction": legacy_interaction_ts,
            "idle_seconds": 900.0,
        },
    ).status_code == 202

    # 1. GET /api/v1/devices -> OFFLINE, is_fresh=False activity excluded
    dev_dto = next(d for d in request("GET", "/api/v1/devices", headers=headers).json() if d["device_id"] == device_id)
    assert dev_dto["state"] == "OFFLINE"
    assert dev_dto["activity"] is None

    # 2. GET /api/v1/devices/{id}/state -> OFFLINE (consistent with /devices)
    state_dto = request("GET", f"/api/v1/devices/{device_id}/state", headers=headers).json()
    assert state_dto["state"] == "OFFLINE"
    assert state_dto["decision"] == "NO_ACTION"

    # 3. GET /api/v1/labs -> online_devices == 0 for this lab
    lab_dto = next(l for l in request("GET", "/api/v1/labs", headers=headers).json() if l["lab_id"] == lab_id)
    assert lab_dto["online_devices"] == 0

    # 4. WebSocket status.snapshot -> OFFLINE (consistent with REST)
    with TestClient(app) as ws_client:
        with ws_client.websocket_connect("/api/v1/ws?snapshot=true", subprotocols=[f"bearer.{token}"]) as ws:
            snap = ws.receive_json()
            assert snap["type"] == "status.snapshot"
            assert snap["device_id"] == device_id
            assert snap["data"]["state"] == "OFFLINE"


def test_workstation_state_history_is_fresh_false_protected_across_reload_and_restart():
    """Verify durable DB-backed WorkstationStateHistory.is_fresh=False protection:
    1. Legacy event only 5s old (missing recorded_at via API and direct is_fresh=False ORM insert) persists is_fresh=False.
    2. Reloaded in a brand-new SQLAlchemy session with zero in-memory registries, is_fresh remains False.
    3. Excluded from select_latest_fresh_activity, get_latest_activity, WorkstationIntelligenceEngine, REST endpoints, and stats.
    4. Normal event with explicit recorded_at persists is_fresh=True and is processed normally.
    """
    from starlette.testclient import TestClient
    from backend.app.services import intelligence as intel_mod

    assert not hasattr(intel_mod, "_NON_FRESH_ACTIVITY_IDS")
    now_utc = datetime.now(timezone.utc)

    # Part A: Direct ORM insert (5s old, is_fresh=False) -> commit -> close -> reload in new session
    dev_reload = f"PC-RELOAD-{uuid4().hex[:6]}"
    _register_device(dev_reload)
    headers = _super_headers(dev_reload)
    token = headers["Authorization"].split(" ", 1)[1]
    recent_hist_id = str(uuid4())

    db1 = SessionLocal()
    try:
        hist_recent = WorkstationStateHistory(
            event_id=recent_hist_id,
            device_id=dev_reload,
            recorded_at=now_utc - timedelta(seconds=5),
            idle_seconds=900.0,
            is_fresh=False,
        )
        db1.add(hist_recent)
        db1.commit()
    finally:
        db1.close()

    # Part B: API ingestion without explicit recorded_at (5s old derived timestamp)
    dev_api = f"PC-LEGACY-API-{uuid4().hex[:6]}"
    _register_device(dev_api)
    api_legacy_id = str(uuid4())
    legacy_interaction = (now_utc - timedelta(seconds=5)).timestamp() - 900.0
    assert request(
        "POST",
        "/api/v1/activity",
        json={
            "event_id": api_legacy_id,
            "device_id": dev_api,
            "last_user_interaction": legacy_interaction,
            "last_interaction": legacy_interaction,
            "idle_seconds": 900.0,
        },
    ).status_code == 202

    # Simulate backend restart: fresh SQLAlchemy sessions (no shared identity map, no in-memory registries)
    for dev_id, eid in ((dev_reload, recent_hist_id), (dev_api, api_legacy_id)):
        db2 = SessionLocal()
        try:
            db2.expire_all()
            reloaded = db2.query(WorkstationStateHistory).filter_by(event_id=eid).one()
            assert reloaded.is_fresh is False
            assert intel_mod.is_activity_fresh(reloaded, now_utc) is False
            assert intel_mod.select_latest_fresh_activity(db2, dev_id, now_utc) is None
            assert intel_mod.get_latest_activity(db2, dev_id) is None

            dev_obj = db2.get(Device, dev_id)
            assert dev_obj is not None
            eval_res = intel_mod.WorkstationIntelligenceEngine().evaluate(
                device=dev_obj,
                activity=reloaded,
                now=now_utc,
            )
            assert eval_res.state == "UNKNOWN"
            assert eval_res.reason == "ACTIVITY_STALE"
        finally:
            db2.close()

        dev_dto = next(d for d in request("GET", "/api/v1/devices", headers=headers).json() if d["device_id"] == dev_id)
        assert dev_dto["state"] == "ACTIVE"
        assert dev_dto["intelligence"]["state"] == "UNKNOWN"
        assert dev_dto["intelligence"]["reason"] == "ACTIVITY_MISSING"
        assert dev_dto["activity"] is None

    # Part C: Verify normal event with explicit recorded_at persists is_fresh=True and drives live state
    normal_act_id = str(uuid4())
    assert request(
        "POST",
        "/api/v1/activity",
        json={
            "event_id": normal_act_id,
            "device_id": dev_reload,
            "recorded_at": now_utc.timestamp(),
            "idle_seconds": 1.5,
        },
    ).status_code == 202

    with SessionLocal() as db3:
        normal_row = db3.query(WorkstationStateHistory).filter_by(event_id=normal_act_id).one()
        assert normal_row.is_fresh is True
        assert intel_mod.select_latest_fresh_activity(db3, dev_reload, now_utc).event_id == normal_act_id
        assert intel_mod.get_latest_activity(db3, dev_reload).event_id == normal_act_id

    dev_dto_after = next(d for d in request("GET", "/api/v1/devices", headers=headers).json() if d["device_id"] == dev_reload)
    assert dev_dto_after["state"] == "ACTIVE"
    assert dev_dto_after["intelligence"]["reason"] == "RECENT_USER_INPUT"
    assert dev_dto_after["activity"]["event_id"] == normal_act_id
    assert dev_dto_after["activity"]["idle_seconds"] == 1.5
    assert dev_dto_after["activity"]["is_stale"] is False

    # WebSocket snapshot stays consistent with REST
    with TestClient(app) as ws_client:
        with ws_client.websocket_connect("/api/v1/ws?snapshot=true", subprotocols=[f"bearer.{token}"]) as ws:
            snap = ws.receive_json()
            assert snap["type"] == "status.snapshot"
            assert snap["data"]["state"] in {"ACTIVE", "OFFLINE"}


def test_disposable_postgresql_migration_upgrade_downgrade_and_runtime_schema():
    """Verify full Alembic upgrade (7a4f3b2c1d90 -> head d4a9c2e6f713), idempotency, >2GB BIGINT inserts,
    durable is_fresh=False persistence, historical row preservation, and downgrade on a disposable PostgreSQL DB.
    Never modifies the production database.
    """
    from dotenv import dotenv_values
    from sqlalchemy.engine import make_url
    from sqlalchemy.orm import sessionmaker
    from backend.app.services import intelligence as intel_mod

    project_root = Path(__file__).resolve().parents[2]
    env_vals = dotenv_values(project_root / ".env")
    raw_pg_url = env_vals.get("SMARTLAB_DATABASE_URL") or ""
    if not raw_pg_url.startswith("postgresql+psycopg"):
        pytest.skip("PostgreSQL SMARTLAB_DATABASE_URL not configured in .env")

    base_url = make_url(raw_pg_url)
    disposable_db = f"smartlab_disposable_test_{uuid4().hex[:10]}"
    assert disposable_db != base_url.database  # Never touch production DB

    admin_url = base_url.set(database="postgres")
    disp_url = base_url.set(database=disposable_db)
    admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")

    try:
        with admin_engine.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{disposable_db}"'))
    except Exception as exc:
        admin_engine.dispose()
        pytest.skip(f"PostgreSQL server unavailable for disposable migration test: {exc}")

    prev_url = os.environ.get("SMARTLAB_DATABASE_URL")
    os.environ["SMARTLAB_DATABASE_URL"] = disp_url.render_as_string(hide_password=False)
    disp_engine = None

    try:
        alembic_cfg = Config(str(project_root / "alembic.ini"))
        alembic_cfg.set_main_option(
            "sqlalchemy.url",
            os.environ["SMARTLAB_DATABASE_URL"].replace("%", "%%"),
        )

        # 1. Upgrade disposable PostgreSQL DB to current production revision 7a4f3b2c1d90
        command.upgrade(alembic_cfg, "7a4f3b2c1d90")
        disp_engine = create_engine(os.environ["SMARTLAB_DATABASE_URL"])

        with disp_engine.begin() as conn:
            insp_pre = inspect(conn)
            assert "alerts" not in insp_pre.get_table_names()
            wsh_pre = {c["name"] for c in insp_pre.get_columns("workstation_state_history")}
            assert "is_fresh" not in wsh_pre
            tel_pre = {c["name"]: str(c["type"]).upper() for c in insp_pre.get_columns("pc_telemetry")}
            assert "INTEGER" in tel_pre["bytes_sent"] and "BIGINT" not in tel_pre["bytes_sent"]
            assert "INTEGER" in tel_pre["bytes_received"] and "BIGINT" not in tel_pre["bytes_received"]

            # Seed existing PC-01 historical data prior to migration
            sess_id = str(uuid4())
            conn.execute(text("INSERT INTO labs (lab_id, name, active) VALUES ('LAB-01', 'LAB-01', true)"))
            conn.execute(
                text(
                    "INSERT INTO devices (device_id, pc_number, device_name, lab_name, lab_id) "
                    "VALUES ('PC-01', 'PC-01', 'PC-01', 'LAB-01', 'LAB-01')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO device_sessions (session_id, device_id, mode, status) "
                    "VALUES (:sid, 'PC-01', 'USER / STUDENT MODE', 'active')"
                ),
                {"sid": sess_id},
            )
            conn.execute(
                text(
                    "INSERT INTO pc_telemetry "
                    "(event_id, device_id, collected_at, cpu_percent, memory_percent, disk_percent, bytes_sent, bytes_received, uptime_seconds) "
                    "VALUES ('pg-pre-tel', 'PC-01', NOW(), 11.5, 30.0, 25.0, 50000, 90000, 1200.0)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO workstation_state_history "
                    "(event_id, device_id, recorded_at, idle_seconds) "
                    "VALUES ('pg-pre-act', 'PC-01', NOW() - INTERVAL '15 seconds', 3.0)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO workstation_state_history "
                    "(event_id, device_id, recorded_at, idle_seconds) "
                    "VALUES ('pg-pre-act-idle', 'PC-01', NOW() - INTERVAL '1 hour', 900.0)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO decision_events "
                    "(event_id, device_id, device_session_id, state, decision, reason, recorded_at) "
                    "VALUES ('pg-pre-dec', 'PC-01', :sid, 'ACTIVE', 'KEEP_ON', 'RECENT_USER_INPUT', NOW())"
                ),
                {"sid": sess_id},
            )
            pre_counts = {
                "pc_telemetry": conn.execute(text("SELECT COUNT(*) FROM pc_telemetry WHERE device_id = 'PC-01'")).scalar_one(),
                "workstation_state_history": conn.execute(text("SELECT COUNT(*) FROM workstation_state_history WHERE device_id = 'PC-01'")).scalar_one(),
                "decision_events": conn.execute(text("SELECT COUNT(*) FROM decision_events WHERE device_id = 'PC-01'")).scalar_one(),
            }
            assert pre_counts == {"pc_telemetry": 1, "workstation_state_history": 2, "decision_events": 1}

        # 2. Apply the three pending migrations sequentially:
        #    7a4f3b2c1d90 -> 9c2d1e4f5a6b -> b4e2c8a1f3d7 -> c8f1a4d9e2b3
        command.upgrade(alembic_cfg, "9c2d1e4f5a6b")
        with disp_engine.begin() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "9c2d1e4f5a6b"
            insp_alerts = inspect(conn)
            assert "alerts" in insp_alerts.get_table_names()
            alert_fks = {fk["referred_table"] for fk in insp_alerts.get_foreign_keys("alerts")}
            assert {"devices", "labs"}.issubset(alert_fks)
            alert_indexes = {idx["name"] for idx in insp_alerts.get_indexes("alerts")}
            assert {"ix_alerts_device_id", "ix_alerts_lab_id", "ix_alerts_created_at"}.issubset(alert_indexes)

        command.upgrade(alembic_cfg, "b4e2c8a1f3d7")
        with disp_engine.begin() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "b4e2c8a1f3d7"
            tel_mid = {c["name"]: c for c in inspect(conn).get_columns("pc_telemetry")}
            assert "BIGINT" in str(tel_mid["bytes_sent"]["type"]).upper()
            assert "BIGINT" in str(tel_mid["bytes_received"]["type"]).upper()
            assert conn.execute(
                text("SELECT bytes_sent, bytes_received FROM pc_telemetry WHERE event_id = 'pg-pre-tel'")
            ).one() == (50000, 90000)

        command.upgrade(alembic_cfg, "c8f1a4d9e2b3")

        with disp_engine.begin() as conn:
            ver = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            assert ver == "c8f1a4d9e2b3"

            insp_post = inspect(conn)
            tel_post = {c["name"]: c for c in insp_post.get_columns("pc_telemetry")}
            assert "BIGINT" in str(tel_post["bytes_sent"]["type"]).upper()
            assert "BIGINT" in str(tel_post["bytes_received"]["type"]).upper()
            assert set(tel_post.keys()) == {
                "id",
                "event_id",
                "device_id",
                "collected_at",
                "cpu_percent",
                "memory_percent",
                "disk_percent",
                "bytes_sent",
                "bytes_received",
                "uptime_seconds",
            }
            assert "DOUBLE" in str(tel_post["cpu_percent"]["type"]).upper() or "FLOAT" in str(tel_post["cpu_percent"]["type"]).upper()
            assert "DOUBLE" in str(tel_post["uptime_seconds"]["type"]).upper() or "FLOAT" in str(tel_post["uptime_seconds"]["type"]).upper()

            wsh_post = {c["name"]: c for c in insp_post.get_columns("workstation_state_history")}
            assert "is_fresh" in wsh_post
            assert wsh_post["is_fresh"]["nullable"] is False
            assert "BOOL" in str(wsh_post["is_fresh"]["type"]).upper()
            assert "true" in str(wsh_post["is_fresh"].get("default") or "").lower()

            # Existing rows preserved intact and conservatively backfilled to is_fresh=False
            post_counts = {
                "pc_telemetry": conn.execute(text("SELECT COUNT(*) FROM pc_telemetry WHERE device_id = 'PC-01'")).scalar_one(),
                "workstation_state_history": conn.execute(text("SELECT COUNT(*) FROM workstation_state_history WHERE device_id = 'PC-01'")).scalar_one(),
                "decision_events": conn.execute(text("SELECT COUNT(*) FROM decision_events WHERE device_id = 'PC-01'")).scalar_one(),
            }
            assert post_counts == pre_counts
            pre_tel = conn.execute(
                text("SELECT bytes_sent, bytes_received FROM pc_telemetry WHERE event_id = 'pg-pre-tel'")
            ).one()
            assert pre_tel == (50000, 90000)
            pre_act = conn.execute(
                text("SELECT idle_seconds, is_fresh FROM workstation_state_history WHERE event_id = 'pg-pre-act'")
            ).one()
            assert pre_act == (3.0, False)
            pre_act_idle = conn.execute(
                text("SELECT idle_seconds, is_fresh FROM workstation_state_history WHERE event_id = 'pg-pre-act-idle'")
            ).one()
            assert pre_act_idle == (900.0, False)
            pre_dec = conn.execute(
                text("SELECT state FROM decision_events WHERE event_id = 'pg-pre-dec'")
            ).scalar_one()
            assert pre_dec == "ACTIVE"

        command.upgrade(alembic_cfg, "f3a7c2d9e801")
        with disp_engine.begin() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "f3a7c2d9e801"
            device_cols = {col["name"] for col in inspect(conn).get_columns("devices")}
            assert "device_token_hash" in device_cols
            assert "device_token_created_at" in device_cols

        command.upgrade(alembic_cfg, "head")
        with disp_engine.begin() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "b9e5c2d1f4a0"
            insp_head = inspect(conn)
            assert "workstation_enrollments" in insp_head.get_table_names()
            assert {
                "restricted_applications",
                "security_events",
                "lab_schedule_contexts",
                "activity_attributions",
                "copilot_conversations",
                "copilot_messages",
            }.issubset(insp_head.get_table_names())
            head_device_cols = {col["name"] for col in insp_head.get_columns("devices")}
            assert {"hostname", "details", "decommissioned_at"}.issubset(head_device_cols)

        # 3. Verify idempotency ONLY on c8f1a4d9e2b3 (which explicitly supports it)
        import importlib
        mig_mod = importlib.import_module("backend.alembic.versions.c8f1a4d9e2b3_add_workstation_state_history_is_fresh")
        from alembic.migration import MigrationContext
        from alembic.operations import Operations

        with disp_engine.begin() as conn:
            ctx = MigrationContext.configure(conn)
            with Operations.context(ctx):
                mig_mod.upgrade()  # Should be a clean no-op without DuplicateColumn

        # 4. Verify live queries exclude migrated pre-existing rows even if recent,
        #    genuine events get TRUE, replayed/stale/historical explicitly get FALSE (never DB default TRUE),
        #    and >2GB BIGINT counters persist across closed/reopened SQLAlchemy sessions.
        from backend.app.main import receive_activity
        from backend.app.schemas.schemas import ActivityCreate

        DispSession = sessionmaker(bind=disp_engine, expire_on_commit=False)
        now_utc = datetime.now(timezone.utc)

        with DispSession() as s_migrated:
            assert intel_mod.select_latest_fresh_activity(s_migrated, "PC-01", now_utc) is None
            assert intel_mod.get_latest_activity(s_migrated, "PC-01") is None

        # Raw SQL insert omitting is_fresh uses PostgreSQL server_default=TRUE
        with disp_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO workstation_state_history "
                    "(event_id, device_id, recorded_at, idle_seconds) "
                    "VALUES ('pg-post-sql-default', 'PC-01', NOW() - INTERVAL '20 seconds', 2.0)"
                )
            )
            sql_default_row = conn.execute(
                text("SELECT idle_seconds, is_fresh FROM workstation_state_history WHERE event_id = 'pg-post-sql-default'")
            ).one()
            assert sql_default_row == (2.0, True)

        big_tel_id = str(uuid4())
        hist_act_id = str(uuid4())
        orm_fresh_id = str(uuid4())
        api_genuine_id = str(uuid4())
        api_replayed_legacy_id = str(uuid4())
        api_stale_id = str(uuid4())

        s1 = DispSession()
        try:
            s1.add(
                PCTelemetry(
                    event_id=big_tel_id,
                    device_id="PC-01",
                    collected_at=now_utc,
                    cpu_percent=47.5,
                    memory_percent=50.2,
                    disk_percent=36.3,
                    bytes_sent=2_011_591_028,
                    bytes_received=6_653_425_693,
                    uptime_seconds=57718.2,
                )
            )
            s1.add(
                WorkstationStateHistory(
                    event_id=orm_fresh_id,
                    device_id="PC-01",
                    recorded_at=now_utc - timedelta(seconds=10),
                    idle_seconds=1.5,
                )
            )
            s1.add(
                WorkstationStateHistory(
                    event_id=hist_act_id,
                    device_id="PC-01",
                    recorded_at=now_utc - timedelta(seconds=2),
                    idle_seconds=900.0,
                    is_fresh=False,
                )
            )
            s1.commit()

            # Verify ingestion handler explicitly sets TRUE for genuine fresh and FALSE for replayed/stale (never DB default)
            asyncio.run(
                receive_activity(
                    ActivityCreate(
                        event_id=api_genuine_id,
                        device_id="PC-01",
                        recorded_at=(now_utc - timedelta(seconds=1)).timestamp(),
                        idle_seconds=1.0,
                    ),
                    authenticated_device=s1.get(Device, "PC-01"),
                    db=s1,
                )
            )
            replayed_derived = (now_utc - timedelta(seconds=0.5)).timestamp()
            asyncio.run(
                receive_activity(
                    ActivityCreate(
                        event_id=api_replayed_legacy_id,
                        device_id="PC-01",
                        last_user_interaction=replayed_derived - 900.0,
                        last_interaction=replayed_derived - 900.0,
                        idle_seconds=900.0,
                    ),
                    authenticated_device=s1.get(Device, "PC-01"),
                    db=s1,
                )
            )
            asyncio.run(
                receive_activity(
                    ActivityCreate(
                        event_id=api_stale_id,
                        device_id="PC-01",
                        recorded_at=(now_utc - timedelta(seconds=3600)).timestamp(),
                        idle_seconds=900.0,
                    ),
                    authenticated_device=s1.get(Device, "PC-01"),
                    db=s1,
                )
            )
        finally:
            s1.close()

        s2 = DispSession()
        try:
            big_row = s2.query(PCTelemetry).filter_by(event_id=big_tel_id).one()
            assert big_row.bytes_sent == 2_011_591_028
            assert big_row.bytes_received == 6_653_425_693

            assert s2.query(WorkstationStateHistory).filter_by(event_id="pg-pre-act").one().is_fresh is False
            assert s2.query(WorkstationStateHistory).filter_by(event_id=orm_fresh_id).one().is_fresh is True
            assert s2.query(WorkstationStateHistory).filter_by(event_id=hist_act_id).one().is_fresh is False
            assert s2.query(WorkstationStateHistory).filter_by(event_id=api_genuine_id).one().is_fresh is True
            assert s2.query(WorkstationStateHistory).filter_by(event_id=api_replayed_legacy_id).one().is_fresh is False
            assert s2.query(WorkstationStateHistory).filter_by(event_id=api_stale_id).one().is_fresh is False

            latest_fresh = intel_mod.select_latest_fresh_activity(s2, "PC-01", now_utc)
            assert latest_fresh is not None and latest_fresh.event_id == api_genuine_id
            latest_any_verified = intel_mod.get_latest_activity(s2, "PC-01")
            assert latest_any_verified is not None and latest_any_verified.event_id == api_genuine_id
        finally:
            s2.close()

        # 5. Verify full downgrade from head -> b4e2c8a1f3d7, verify BIGINT downgrade rejects >2GB values cleanly,
        #    then succeed back to 7a4f3b2c1d90 once >2GB row removed.
        #    Note: downgrading the merged graph (d4a9c2e6f713 + 011_vision) leaves 011_vision as the second active head.
        command.downgrade(alembic_cfg, "b4e2c8a1f3d7")
        with pytest.raises(Exception):
            command.downgrade(alembic_cfg, "9c2d1e4f5a6b")
        with disp_engine.begin() as conn:
            versions = set(conn.execute(text("SELECT version_num FROM alembic_version")).scalars())
            assert versions == {"b4e2c8a1f3d7", "011_vision"}
            conn.execute(text("DELETE FROM pc_telemetry WHERE event_id = :eid"), {"eid": big_tel_id})
        command.downgrade(alembic_cfg, "7a4f3b2c1d90")

        with disp_engine.begin() as conn:
            ver_down = set(conn.execute(text("SELECT version_num FROM alembic_version")).scalars())
            assert ver_down == {"7a4f3b2c1d90", "011_vision"}
            insp_down = inspect(conn)
            assert "alerts" not in insp_down.get_table_names()
            assert "is_fresh" not in {c["name"] for c in insp_down.get_columns("workstation_state_history")}
            tel_down = {c["name"]: str(c["type"]).upper() for c in insp_down.get_columns("pc_telemetry")}
            assert "INTEGER" in tel_down["bytes_sent"] and "BIGINT" not in tel_down["bytes_sent"]
            assert conn.execute(text("SELECT bytes_sent FROM pc_telemetry WHERE event_id = 'pg-pre-tel'")).scalar_one() == 50000
    finally:
        if disp_engine is not None:
            disp_engine.dispose()
        if prev_url is None:
            os.environ.pop("SMARTLAB_DATABASE_URL", None)
        else:
            os.environ["SMARTLAB_DATABASE_URL"] = prev_url
        try:
            with admin_engine.connect() as conn:
                conn.execute(text(f'DROP DATABASE IF EXISTS "{disposable_db}" WITH (FORCE)'))
        finally:
            admin_engine.dispose()


def test_migration_rejects_inconsistent_partial_schema(tmp_path: Path):
    """Ensure revision c8f1a4d9e2b3 fails loudly rather than advancing alembic_version
    if prerequisite migrations were stamped without applying alerts or BIGINT changes."""
    db_path = tmp_path / "inconsistent_schema.sqlite"
    db_url = f"sqlite:///{db_path.resolve().as_posix()}"
    prev_url = os.environ.get("SMARTLAB_DATABASE_URL")
    os.environ["SMARTLAB_DATABASE_URL"] = db_url

    project_root = Path(__file__).resolve().parents[2]
    alembic_cfg = Config(str(project_root / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))

    try:
        command.upgrade(alembic_cfg, "7a4f3b2c1d90")
        # Deliberately stamp b4e2c8a1f3d7 without running 9c2d1e4f5a6b or b4e2c8a1f3d7
        command.stamp(alembic_cfg, "b4e2c8a1f3d7")

        with pytest.raises(RuntimeError, match="Inconsistent schema"):
            command.upgrade(alembic_cfg, "d4a9c2e6f713")

        eng = create_engine(db_url)
        try:
            with eng.begin() as conn:
                ver = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                assert ver == "b4e2c8a1f3d7"
        finally:
            eng.dispose()
    finally:
        if prev_url is None:
            os.environ.pop("SMARTLAB_DATABASE_URL", None)
        else:
            os.environ["SMARTLAB_DATABASE_URL"] = prev_url


def test_process_restart_persists_is_fresh_false_and_excludes_from_live_queries(tmp_path: Path):
    """Verify durable is_fresh=False and >2GB BIGINT persistence across a real OS process restart
    (zero shared Python memory, fresh SQLAlchemy engine, fresh FastAPI app)."""
    import subprocess
    import sys

    from dotenv import dotenv_values
    from sqlalchemy.engine import make_url

    project_root = Path(__file__).resolve().parents[2]
    env_vals = dotenv_values(project_root / ".env")
    raw_pg_url = env_vals.get("SMARTLAB_DATABASE_URL") or ""

    disposable_db: str | None = None
    admin_engine = None
    db_url = ""

    if raw_pg_url.startswith("postgresql+psycopg"):
        base_url = make_url(raw_pg_url)
        candidate_db = f"smartlab_disposable_restart_{uuid4().hex[:10]}"
        assert candidate_db != base_url.database
        admin_engine = create_engine(base_url.set(database="postgres"), isolation_level="AUTOCOMMIT")
        try:
            with admin_engine.connect() as conn:
                conn.execute(text(f'CREATE DATABASE "{candidate_db}"'))
            disposable_db = candidate_db
            db_url = base_url.set(database=candidate_db).render_as_string(hide_password=False)
        except Exception:
            admin_engine.dispose()
            admin_engine = None

    if not db_url:
        db_url = f"sqlite:///{(tmp_path / 'restart_persistence.sqlite').resolve().as_posix()}"

    alembic_cfg = Config(str(project_root / "alembic.ini"))
    alembic_cfg.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))

    sub_env = os.environ.copy()
    sub_env["SMARTLAB_DATABASE_URL"] = db_url
    sub_env["SMARTLAB_SHUTDOWN_ENABLED"] = "false"
    sub_env["SMARTLAB_SHUTDOWN_EXECUTION_ENABLED"] = "false"
    sub_env["PYTHONPATH"] = str(project_root)
    sub_env["SMARTLAB_RESTART_TOKEN_FILE"] = str(tmp_path / "restart.token")

    prev_url = os.environ.get("SMARTLAB_DATABASE_URL")
    os.environ["SMARTLAB_DATABASE_URL"] = db_url
    try:
        command.upgrade(alembic_cfg, "7a4f3b2c1d90")
        seed_engine = create_engine(db_url)
        try:
            with seed_engine.begin() as conn:
                conn.execute(text("INSERT INTO labs (lab_id, name, active) VALUES ('RESTART-LAB', 'RESTART-LAB', true)"))
                conn.execute(
                    text(
                        "INSERT INTO devices (device_id, pc_number, device_name, lab_name, lab_id, last_seen_at) "
                        "VALUES ('PC-01', 'PC-01', 'PC-01', 'RESTART-LAB', 'RESTART-LAB', :offline_ts)"
                    ),
                    {"offline_ts": datetime.now(timezone.utc) - timedelta(minutes=5)},
                )
                conn.execute(
                    text(
                        "INSERT INTO workstation_state_history "
                        "(event_id, device_id, recorded_at, idle_seconds) "
                        "VALUES ('pc01-premig-act', 'PC-01', CURRENT_TIMESTAMP, 900.0)"
                    )
                )
                conn.execute(
                    text(
                        "INSERT INTO devices (device_id, pc_number, device_name, lab_name, lab_id) "
                        "VALUES ('PC-RESTART', 'PC-RESTART', 'PC-RESTART', 'RESTART-LAB', 'RESTART-LAB')"
                    )
                )
                conn.execute(
                    text(
                        "INSERT INTO workstation_state_history "
                        "(event_id, device_id, recorded_at, idle_seconds) "
                        "VALUES ('act-pre-migration', 'PC-RESTART', :recorded_at, 666.0)"
                    ),
                    {"recorded_at": datetime.now(timezone.utc) - timedelta(days=1)},
                )
        finally:
            seed_engine.dispose()

        command.upgrade(alembic_cfg, "head")
    finally:
        if prev_url is None:
            os.environ.pop("SMARTLAB_DATABASE_URL", None)
        else:
            os.environ["SMARTLAB_DATABASE_URL"] = prev_url

    proc1_script = """
import os
import time
from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import Device, WorkstationStateHistory

now_ts = time.time()
now_utc = datetime.now(timezone.utc)
with TestClient(app) as client:
    restart_registration = client.post(
        "/api/v1/devices/register",
        json={"device_id": "PC-RESTART", "pc_number": "PC-RESTART", "device_name": "PC-RESTART", "lab_name": "RESTART-LAB"},
        headers={"X-Enrollment-Key": os.environ["SMARTLAB_DEVICE_ENROLLMENT_KEY"]},
    )
    assert restart_registration.status_code == 200
    restart_token = restart_registration.json()["device_token"]
    with open(os.environ["SMARTLAB_RESTART_TOKEN_FILE"], "w", encoding="utf-8") as fh:
        fh.write(restart_token)

    offline_registration = client.post(
        "/api/v1/devices/register",
        json={"device_id": "PC-OFFLINE-APP", "pc_number": "PC-OFFLINE-APP", "device_name": "PC-OFFLINE-APP", "lab_name": "RESTART-LAB"},
        headers={"X-Enrollment-Key": os.environ["SMARTLAB_DEVICE_ENROLLMENT_KEY"]},
    )
    assert offline_registration.status_code == 200
    offline_token = offline_registration.json()["device_token"]

    with SessionLocal() as db:
        off_dev = db.get(Device, "PC-OFFLINE-APP")
        assert off_dev is not None
        off_dev.last_seen_at = now_utc - timedelta(seconds=300)
        db.commit()

    # Stale application-session and stale high-CPU telemetry on an offline device must NOT update last_seen_at or trigger alerts
    assert client.post(
        "/api/v1/application-sessions",
        json={
            "event_id": "app-restart-stale",
            "device_id": "PC-OFFLINE-APP",
            "process_name": "legacy_proc.exe",
            "started_at": now_ts - 3700.0,
            "ended_at": now_ts - 3600.0,
            "duration_seconds": 100.0,
        },
        headers={"X-Device-Token": offline_token},
    ).status_code == 202

    assert client.post(
        "/api/v1/telemetry",
        json={
            "event_id": "tel-offline-stale-high-cpu",
            "device_id": "PC-OFFLINE-APP",
            "collected_at": now_ts - 3600.0,
            "cpu_percent": 99.0,
            "memory_percent": 95.0,
            "disk_percent": 50.0,
            "bytes_sent": 1024,
            "bytes_received": 2048,
            "uptime_seconds": 600.0,
        },
        headers={"X-Device-Token": offline_token},
    ).status_code == 202

    assert client.post(
        "/api/v1/telemetry",
        json={
            "event_id": "tel-restart-big",
            "device_id": "PC-RESTART",
            "collected_at": now_ts - 5.0,
            "cpu_percent": 22.0,
            "memory_percent": 44.0,
            "disk_percent": 33.0,
            "bytes_sent": 2_011_591_028,
            "bytes_received": 6_653_425_693,
            "uptime_seconds": 3600.0,
        },
        headers={"X-Device-Token": restart_token},
    ).status_code == 202

    assert client.post(
        "/api/v1/activity",
        json={
            "event_id": "act-restart-fresh",
            "device_id": "PC-RESTART",
            "recorded_at": now_ts - 10.0,
            "idle_seconds": 5.0,
            "last_user_interaction": now_ts - 15.0,
        },
        headers={"X-Device-Token": restart_token},
    ).status_code == 202

    # Legacy buffered payload without recorded_at whose derived timestamp (now_ts - 1s)
    # falls inside the 120s window and is newer than act-restart-fresh.
    legacy_derived = now_ts - 1.0
    assert client.post(
        "/api/v1/activity",
        json={
            "event_id": "act-restart-legacy",
            "device_id": "PC-RESTART",
            "last_user_interaction": legacy_derived - 777.0,
            "last_interaction": legacy_derived - 777.0,
            "idle_seconds": 777.0,
        },
        headers={"X-Device-Token": restart_token},
    ).status_code == 202

    # Legacy payload without any timestamp at all must be rejected
    assert client.post(
        "/api/v1/activity",
        json={
            "event_id": "act-restart-notime",
            "device_id": "PC-RESTART",
            "idle_seconds": 999.0,
        },
        headers={"X-Device-Token": restart_token},
    ).status_code == 422

    # Stale explicit-recorded_at payload (> 120s old)
    assert client.post(
        "/api/v1/activity",
        json={
            "event_id": "act-restart-stale",
            "device_id": "PC-RESTART",
            "recorded_at": now_ts - 3600.0,
            "idle_seconds": 888.0,
        },
        headers={"X-Device-Token": restart_token},
    ).status_code == 202

with SessionLocal() as db:
    assert db.query(WorkstationStateHistory).filter_by(event_id="act-pre-migration").one().is_fresh is False
    assert db.query(WorkstationStateHistory).filter_by(event_id="act-restart-fresh").one().is_fresh is True
    assert db.query(WorkstationStateHistory).filter_by(event_id="act-restart-legacy").one().is_fresh is False
    assert db.query(WorkstationStateHistory).filter_by(event_id="act-restart-stale").one().is_fresh is False
print("PROC1_OK")
"""

    proc2_script = """
from datetime import datetime, timezone
from uuid import uuid4
from fastapi.testclient import TestClient
from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import Alert, Device, PCTelemetry, WorkstationStateHistory
from backend.app.services.auth import AuthService
from backend.app.services.intelligence import (
    WorkstationIntelligenceEngine,
    get_latest_activity,
    select_latest_fresh_activity,
)

now_utc = datetime.now(timezone.utc)
with SessionLocal() as db:
    device = db.get(Device, "PC-RESTART")
    assert device is not None
    premig_row = db.query(WorkstationStateHistory).filter_by(event_id="act-pre-migration").one()
    fresh_row = db.query(WorkstationStateHistory).filter_by(event_id="act-restart-fresh").one()
    legacy_row = db.query(WorkstationStateHistory).filter_by(event_id="act-restart-legacy").one()
    stale_row = db.query(WorkstationStateHistory).filter_by(event_id="act-restart-stale").one()
    assert premig_row.is_fresh is False
    assert fresh_row.is_fresh is True
    assert legacy_row.is_fresh is False
    assert stale_row.is_fresh is False

    # Stale high-CPU telemetry on PC-OFFLINE-APP must have generated zero alerts
    assert db.query(Alert).count() == 0

    big_tel = db.query(PCTelemetry).filter_by(event_id="tel-restart-big").one()
    assert big_tel.bytes_sent == 2_011_591_028
    assert big_tel.bytes_received == 6_653_425_693

    latest_fresh = select_latest_fresh_activity(db, "PC-RESTART", now_utc)
    assert latest_fresh is not None and latest_fresh.event_id == "act-restart-fresh"
    latest_any = get_latest_activity(db, "PC-RESTART")
    assert latest_any is not None and latest_any.event_id == "act-restart-fresh"

    decision = WorkstationIntelligenceEngine().evaluate(device=device, telemetry=big_tel, activity=latest_fresh, now=now_utc)
    assert decision.state == "ACTIVE"
    assert decision.reason == "RECENT_USER_INPUT"

    for hist_candidate in (premig_row, legacy_row, stale_row):
        hist_eval = WorkstationIntelligenceEngine().evaluate(device=device, telemetry=big_tel, activity=hist_candidate, now=now_utc)
        assert hist_eval.state == "UNKNOWN"
        assert hist_eval.decision == "KEEP_ON"
        assert hist_eval.reason == "ACTIVITY_STALE"

    AuthService().create_account(db, "restart-super", "correct horse battery staple super", "SUPER_ADMIN")
    db.commit()

with TestClient(app) as client:
    ev_id = str(uuid4())
    with open(__import__("os").environ["SMARTLAB_RESTART_TOKEN_FILE"], "r", encoding="utf-8") as fh:
        restart_token = fh.read().strip()
    assert client.post(
        "/api/v1/admin/access-attempt",
        json={"event_id": ev_id, "device_id": "PC-RESTART"},
        headers={"X-Device-Token": restart_token},
    ).status_code == 200
    login = client.post(
        "/api/v1/auth/admin/login",
        json={"event_id": ev_id, "device_id": "PC-RESTART", "username": "restart-super", "password": "correct horse battery staple super"},
    )
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    devices_resp = client.get("/api/v1/devices", headers=headers)
    assert devices_resp.status_code == 200, devices_resp.text
    rows = {row["device_id"]: row for row in devices_resp.json()}
    pc = rows["PC-RESTART"]
    assert pc["activity"]["event_id"] == "act-restart-fresh"
    assert pc["activity"]["idle_seconds"] == 5.0
    assert pc["activity"]["is_stale"] is False
    assert pc["telemetry"]["bytes_sent"] == 2_011_591_028
    assert pc["telemetry"]["bytes_received"] == 6_653_425_693

    off_pc = rows["PC-OFFLINE-APP"]
    assert off_pc["state"] == "OFFLINE"
    off_state = client.get("/api/v1/devices/PC-OFFLINE-APP/state", headers=headers).json()
    assert off_state["state"] == "OFFLINE"

    stats_resp = client.get("/api/v1/dashboard/stats", headers=headers)
    assert stats_resp.status_code == 200, stats_resp.text
    stats = stats_resp.json()
    assert stats["offline"] >= 1

    with client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{token}"]) as ws:
        ws.send_text("snapshot")
        snap = ws.receive_json()
        assert snap["type"] == "status.snapshot"
        assert snap["device_id"] == "PC-01"
        assert snap["data"]["state"] == "OFFLINE"
    assert rows["PC-01"]["state"] == "OFFLINE"
    assert rows["PC-01"]["activity"] is None
print("PROC2_OK")
"""

    try:
        res1 = subprocess.run(
            [sys.executable, "-c", proc1_script],
            cwd=str(project_root),
            env=sub_env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert res1.returncode == 0, f"Process 1 failed:\nSTDOUT:\n{res1.stdout}\nSTDERR:\n{res1.stderr}"
        assert "PROC1_OK" in res1.stdout

        res2 = subprocess.run(
            [sys.executable, "-c", proc2_script],
            cwd=str(project_root),
            env=sub_env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert res2.returncode == 0, f"Process 2 failed:\nSTDOUT:\n{res2.stdout}\nSTDERR:\n{res2.stderr}"
        assert "PROC2_OK" in res2.stdout
    finally:
        if admin_engine is not None and disposable_db is not None:
            try:
                with admin_engine.connect() as conn:
                    conn.execute(text(f'DROP DATABASE IF EXISTS "{disposable_db}" WITH (FORCE)'))
            finally:
                admin_engine.dispose()


def test_activity_timestamp_validation_dedup_and_decision_transition():
    """Verify invalid/future timestamp rejection, duplicate event_id idempotency, stale classification,
    and transition from ACTIVITY_MISSING (historical-only) to RECENT_USER_INPUT when fresh activity arrives."""
    import json
    from backend.app.services.intelligence import WorkstationIntelligenceEngine, select_latest_fresh_activity

    device_id = f"PC-ACT-VAL-{uuid4().hex[:6]}"
    device_token = _register_device(device_id)
    headers = _super_headers(device_id)
    now_ts = datetime.now(timezone.utc).timestamp()

    # Seed historical row (is_fresh=False) and fresh telemetry -> intelligence reports ACTIVITY_MISSING
    hist_ev = str(uuid4())
    with SessionLocal() as db:
        db.add(
            WorkstationStateHistory(
                event_id=hist_ev,
                device_id=device_id,
                recorded_at=datetime.now(timezone.utc) - timedelta(seconds=5),
                idle_seconds=900.0,
                is_fresh=False,
            )
        )
        db.commit()

    assert request(
        "POST",
        "/api/v1/telemetry",
        json={
            "event_id": str(uuid4()),
            "device_id": device_id,
            "collected_at": now_ts - 2.0,
            "cpu_percent": 15.0,
            "memory_percent": 40.0,
            "disk_percent": 30.0,
            "bytes_sent": 2_011_591_028,
            "bytes_received": 6_653_425_693,
            "uptime_seconds": 1200.0,
        },
    ).status_code == 202

    dev_before = next(d for d in request("GET", "/api/v1/devices", headers=headers).json() if d["device_id"] == device_id)
    assert dev_before["intelligence"]["reason"] == "ACTIVITY_MISSING"

    # Invalid timestamps (negative, non-finite JSON, out-of-range epoch, non-numeric, excessive future > 300s) -> 422
    invalid_payloads = [
        {"event_id": str(uuid4()), "device_id": device_id, "recorded_at": -5.0, "idle_seconds": 1.0},
        {"event_id": str(uuid4()), "device_id": device_id, "recorded_at": 1e20, "idle_seconds": 1.0},
        {"event_id": str(uuid4()), "device_id": device_id, "recorded_at": "bad-timestamp", "idle_seconds": 1.0},
        {"event_id": str(uuid4()), "device_id": device_id, "recorded_at": now_ts + 3600.0, "idle_seconds": 1.0},
        {"event_id": str(uuid4()), "device_id": device_id, "last_user_interaction": -10.0, "idle_seconds": 1.0},
    ]
    for bad in invalid_payloads:
        r_bad = request("POST", "/api/v1/activity", json=bad)
        assert r_bad.status_code == 422, f"Expected 422 for {bad}, got {r_bad.status_code}: {r_bad.text}"

    nan_id = str(uuid4())
    nan_raw = json.dumps({"event_id": nan_id, "device_id": device_id, "idle_seconds": 1.0})[:-1] + ', "recorded_at": NaN}'
    assert request(
        "POST",
        "/api/v1/activity",
        content=nan_raw.encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Device-Token": device_token},
    ).status_code == 422

    # Stale explicit timestamp (> 120s old) -> 202 with is_fresh=False
    stale_ev = str(uuid4())
    assert request(
        "POST",
        "/api/v1/activity",
        json={"event_id": stale_ev, "device_id": device_id, "recorded_at": now_ts - 600.0, "idle_seconds": 100.0},
    ).status_code == 202

    # Fresh event with minor clock drift (+30s, within +300s tolerance) + duplicate event_id check
    fresh_ev = str(uuid4())
    fresh_payload = {
        "event_id": fresh_ev,
        "device_id": device_id,
        "recorded_at": now_ts + 30.0,
        "last_user_interaction": now_ts - 2.0,
        "last_interaction": now_ts - 2.0,
        "idle_seconds": 2.0,
    }
    first_res = request("POST", "/api/v1/activity", json=fresh_payload)
    assert first_res.status_code == 202
    assert first_res.json() == {"status": "accepted"}

    dup_res = request("POST", "/api/v1/activity", json=fresh_payload)
    assert dup_res.status_code == 202
    assert dup_res.json() == {"status": "already_accepted"}

    with SessionLocal() as db:
        assert db.query(WorkstationStateHistory).filter_by(device_id=device_id).count() == 3
        assert db.query(WorkstationStateHistory).filter_by(event_id=hist_ev).one().is_fresh is False
        assert db.query(WorkstationStateHistory).filter_by(event_id=stale_ev).one().is_fresh is False
        assert db.query(WorkstationStateHistory).filter_by(event_id=fresh_ev).one().is_fresh is True

        selected = select_latest_fresh_activity(db, device_id, datetime.now(timezone.utc))
        assert selected is not None and selected.event_id == fresh_ev
        dev_obj = db.get(Device, device_id)
        intel = WorkstationIntelligenceEngine().evaluate(device=dev_obj, activity=selected)
        assert intel.state == "ACTIVE"
        assert intel.reason == "RECENT_USER_INPUT"
        decisions_before_replay = db.query(DecisionEvent).filter_by(device_id=device_id).count()
        last_seen_before_replay = dev_obj.last_seen_at

    replayed_ev = str(uuid4())
    replayed_payload = {
        "event_id": replayed_ev,
        "device_id": device_id,
        "recorded_at": now_ts + 60.0,
        "idle_seconds": 900.0,
        "replayed": True,
    }
    replayed_response = request("POST", "/api/v1/activity", json=replayed_payload)
    assert replayed_response.status_code == 202
    assert replayed_response.json() == {"status": "accepted"}

    older_ev = str(uuid4())
    older_response = request(
        "POST",
        "/api/v1/activity",
        json={
            "event_id": older_ev,
            "device_id": device_id,
            "recorded_at": now_ts + 45.0,
            "idle_seconds": 900.0,
        },
    )
    assert older_response.status_code == 202

    with SessionLocal() as db:
        assert db.query(WorkstationStateHistory).filter_by(device_id=device_id).count() == 5
        assert db.query(WorkstationStateHistory).filter_by(event_id=replayed_ev).one().is_fresh is False
        assert db.query(WorkstationStateHistory).filter_by(event_id=older_ev).one().is_fresh is False
        assert db.query(DecisionEvent).filter_by(device_id=device_id).count() == decisions_before_replay
        dev_obj = db.get(Device, device_id)
        assert dev_obj is not None
        assert dev_obj.last_seen_at == last_seen_before_replay
        selected = select_latest_fresh_activity(db, device_id, datetime.now(timezone.utc))
        assert selected is not None and selected.event_id == fresh_ev

    dev_after = next(d for d in request("GET", "/api/v1/devices", headers=headers).json() if d["device_id"] == device_id)
    assert dev_after["state"] == "ACTIVE"
    assert dev_after["intelligence"]["reason"] == "RECENT_USER_INPUT"
    assert dev_after["activity"]["event_id"] == fresh_ev
