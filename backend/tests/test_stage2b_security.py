"""Stage 2B Security Regression Tests: WebSocket Security, Admin Session Lifecycle & Brute-Force Protection."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import time
from uuid import uuid4

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import create_engine, inspect, text
from starlette.testclient import TestClient

from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import (
    AdminAccessEvent,
    AdminAccount,
    AdminLabAssignment,
    AdminSession,
    AuthFailureRecord,
    Device,
    Lab,
)
from backend.app.services.auth import AuthService
from backend.app.services.connection_manager import ClientConnection, manager


@pytest.fixture
def s2b_env():
    """Creates isolated labs, workstations (including canonical PC-01 only when requested), and multi-role accounts."""
    suffix = uuid4().hex[:8]
    auth = AuthService()
    with SessionLocal() as db:
        lab_a_id = f"S2B-LAB-A-{suffix}"
        lab_b_id = f"S2B-LAB-B-{suffix}"
        lab_c_id = f"S2B-LAB-C-{suffix}"
        dev_a_id = f"S2B-PC-A-{suffix}"
        dev_b_id = f"S2B-PC-B-{suffix}"

        lab_a = Lab(lab_id=lab_a_id, name=f"Stage2B Lab A {suffix}", active=True)
        lab_b = Lab(lab_id=lab_b_id, name=f"Stage2B Lab B {suffix}", active=True)
        lab_c = Lab(lab_id=lab_c_id, name=f"Stage2B Lab C {suffix}", active=True)
        db.add_all([lab_a, lab_b, lab_c])

        dev_a = Device(
            device_id=dev_a_id,
            pc_number=f"PC-A-{suffix}",
            device_name="Workstation A",
            lab_name=lab_a.name,
            lab_id=lab_a_id,
            last_seen_at=datetime.now(timezone.utc),
        )
        dev_b = Device(
            device_id=dev_b_id,
            pc_number=f"PC-B-{suffix}",
            device_name="Workstation B",
            lab_name=lab_b.name,
            lab_id=lab_b_id,
            last_seen_at=datetime.now(timezone.utc),
        )
        # Ensure PC-01 exists in LAB-A for cross-lab snapshot tests (if not already present)
        if db.get(Device, "PC-01") is None:
            db.add(Device(
                device_id="PC-01",
                pc_number="PC-01",
                device_name="Canonical PC-01",
                lab_name=lab_a.name,
                lab_id=lab_a_id,
                last_seen_at=datetime.now(timezone.utc),
            ))
        db.add_all([dev_a, dev_b])

        super_acc = auth.create_account(db, f"s2b_super_{suffix}", "SuperSecretPass123!", "SUPER_ADMIN")
        lab_a_acc = auth.create_account(db, f"s2b_laba_{suffix}", "LabASecretPass123!", "LAB_ADMIN")
        lab_b_acc = auth.create_account(db, f"s2b_labb_{suffix}", "LabBSecretPass123!", "LAB_ADMIN")
        lab_c_acc = auth.create_account(db, f"s2b_labc_{suffix}", "LabCSecretPass123!", "LAB_ADMIN")
        faculty_acc = auth.create_account(db, f"s2b_fac_{suffix}", "FacultySecretPass123!", "FACULTY")
        student_acc = auth.create_account(db, f"s2b_stud_{suffix}", "StudentSecretPass123!", "STUDENT")
        db.flush()

        db.add_all([
            AdminLabAssignment(assignment_id=str(uuid4()), admin_id=lab_a_acc.admin_id, lab_id=lab_a_id, active=True),
            AdminLabAssignment(assignment_id=str(uuid4()), admin_id=lab_b_acc.admin_id, lab_id=lab_b_id, active=True),
            AdminLabAssignment(assignment_id=str(uuid4()), admin_id=lab_c_acc.admin_id, lab_id=lab_c_id, active=True),
            AdminLabAssignment(assignment_id=str(uuid4()), admin_id=faculty_acc.admin_id, lab_id=lab_a_id, active=True),
        ])

        sess_super, tok_super = auth.create_session(db, super_acc, "WEB_DASHBOARD")
        sess_a, tok_a = auth.create_session(db, lab_a_acc, dev_a_id)
        sess_b, tok_b = auth.create_session(db, lab_b_acc, dev_b_id)
        sess_c, tok_c = auth.create_session(db, lab_c_acc, "WEB_DASHBOARD")
        sess_fac, tok_fac = auth.create_session(db, faculty_acc, dev_a_id)
        sess_stud, tok_stud = auth.create_session(db, student_acc, dev_a_id)
        db.commit()

        return {
            "client": TestClient(app),
            "suffix": suffix,
            "lab_a_id": lab_a_id,
            "lab_b_id": lab_b_id,
            "lab_c_id": lab_c_id,
            "dev_a_id": dev_a_id,
            "dev_b_id": dev_b_id,
            "super_id": super_acc.admin_id,
            "super_user": super_acc.username,
            "lab_a_admin_id": lab_a_acc.admin_id,
            "lab_a_user": lab_a_acc.username,
            "lab_b_admin_id": lab_b_acc.admin_id,
            "lab_b_user": lab_b_acc.username,
            "faculty_id": faculty_acc.admin_id,
            "tok_super": tok_super,
            "tok_a": tok_a,
            "tok_b": tok_b,
            "tok_c": tok_c,
            "tok_fac": tok_fac,
            "tok_stud": tok_stud,
            "sess_super_id": sess_super.admin_session_id,
            "sess_a_id": sess_a.admin_session_id,
            "sess_b_id": sess_b.admin_session_id,
            "sess_c_id": sess_c.admin_session_id,
        }


# ---------------------------------------------------------------------------
# 1 & 2. WebSocket Token Security & Cross-Lab Snapshot/Broadcast Isolation
# ---------------------------------------------------------------------------

def test_ws_rejects_query_token_and_invalid_tokens_before_accept(s2b_env):
    client = s2b_env["client"]

    # Query-string token must be rejected even when token itself is valid!
    with pytest.raises(Exception):
        with client.websocket_connect(f"/api/v1/ws?token={s2b_env['tok_super']}") as ws:
            ws.receive_text()

    # Empty, malformed bearer prefix, raw token without bearer., forged, student, logged-out, expired, disabled tokens all rejected
    for bad_subproto in (None, "bearer.", "bearer.nonexistent", "invalid_token", s2b_env["tok_super"]):
        with pytest.raises(Exception):
            kwargs = {"subprotocols": [bad_subproto]} if bad_subproto is not None else {}
            with client.websocket_connect("/api/v1/ws", **kwargs) as ws:
                ws.receive_text()

    with pytest.raises(Exception):
        with client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{s2b_env['tok_stud']}"]) as ws:
            ws.receive_text()

    # Revoked / expired token rejected before handshake accept
    with SessionLocal() as db:
        s_rev = db.get(AdminSession, s2b_env["sess_c_id"])
        s_rev.expires_at = datetime.now(timezone.utc) - timedelta(seconds=10)
        db.commit()
    with pytest.raises(Exception):
        with client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{s2b_env['tok_c']}"]) as ws:
            ws.receive_text()


def test_ws_is_authorized_for_lab_none_only_for_super_admin():
    class _DummyWS:
        pass

    c_super = ClientConnection(_DummyWS(), "a1", "SUPER_ADMIN", set())
    c_lab = ClientConnection(_DummyWS(), "a2", "LAB_ADMIN", {"LAB-1"})
    c_fac = ClientConnection(_DummyWS(), "a3", "FACULTY", {"LAB-1"})
    c_stud = ClientConnection(_DummyWS(), "a4", "STUDENT", {"LAB-1"})

    assert c_super.is_authorized_for_lab(None) is True
    assert c_lab.is_authorized_for_lab(None) is False
    assert c_fac.is_authorized_for_lab(None) is False
    assert c_stud.is_authorized_for_lab(None) is False
    assert c_lab.is_authorized_for_lab("LAB-1") is True
    assert c_lab.is_authorized_for_lab("LAB-2") is False


def test_ws_cross_lab_snapshot_and_unscoped_broadcast_isolation(s2b_env):
    client = s2b_env["client"]

    # Ensure PC-01 belongs to LAB-A for this check
    with SessionLocal() as db:
        pc01 = db.get(Device, "PC-01")
        pc01_prev_lab = (pc01.lab_id, pc01.lab_name)
        pc01.lab_id = s2b_env["lab_a_id"]
        pc01.lab_name = f"Stage2B Lab A {s2b_env['suffix']}"
        db.commit()

    try:
        # 1. LAB-B admin requesting default snapshot receives its OWN Lab B device (never PC-01 in LAB-A!)
        with client.websocket_connect("/api/v1/ws?snapshot=true", subprotocols=[f"bearer.{s2b_env['tok_b']}"]) as ws_b:
            snap = ws_b.receive_json()
            assert snap["type"] == "status.snapshot"
            assert snap["lab_id"] == s2b_env["lab_b_id"]
            assert snap["device_id"] != "PC-01"

            # Explicitly requesting foreign device (PC-01 or dev_a_id) must return FORBIDDEN error, never snapshot data
            ws_b.send_json({"type": "snapshot", "device_id": s2b_env["dev_a_id"]})
            err = ws_b.receive_json()
            assert err["type"] == "error"
            assert err["code"] == "FORBIDDEN"

        # 2. LAB-C admin with ZERO physical devices in LAB-C requesting ?snapshot=true gets NO PC-01 leak
        with client.websocket_connect("/api/v1/ws?snapshot=true", subprotocols=[f"bearer.{s2b_env['tok_c']}"]) as ws_c:
            ws_c.send_text("ping")
            assert ws_c.receive_text() == "pong"

        # 3. Failed login on WEB_DASHBOARD (lab_id=None security alert) broadcasts ONLY to SUPER_ADMIN, not LAB-B
        with client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{s2b_env['tok_super']}"]) as ws_sup:
            with client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{s2b_env['tok_b']}"]) as ws_b2:
                ev_id = str(uuid4())
                assert client.post("/api/v1/admin/access-attempt", json={"event_id": ev_id, "device_id": "WEB_DASHBOARD"}).status_code == 200
                assert client.post("/api/v1/auth/admin/login", json={
                    "event_id": ev_id,
                    "device_id": "WEB_DASHBOARD",
                    "username": s2b_env["super_user"],
                    "password": "WrongPassword999!",
                }).status_code == 401

                # Super admin receives the lab_id=None alert
                msg = ws_sup.receive_json()
                assert msg["type"] == "alert.created"
                assert msg["lab_id"] is None

                # Lab B admin must NOT receive lab_id=None alert (next ping succeeds cleanly with no queued alert)
                ws_b2.send_text("ping")
                assert ws_b2.receive_text() == "pong"
    finally:
        with SessionLocal() as db:
            pc01 = db.get(Device, "PC-01")
            if pc01 is not None:
                pc01.lab_id, pc01.lab_name = pc01_prev_lab
                db.commit()


# ---------------------------------------------------------------------------
# 3. Active WebSocket Session Expiry, Logout Invalidation & Unassignment
# ---------------------------------------------------------------------------

def test_ws_immediately_disconnects_on_server_logout_and_blocks_broadcast(s2b_env):
    client = s2b_env["client"]
    token = s2b_env["tok_a"]

    with client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{token}"]) as ws:
        ws.send_text("ping")
        assert ws.receive_text() == "pong"

        # Server-side logout revokes session and pushes 1008 close onto active socket
        logout_res = client.post("/api/v1/auth/admin/logout", headers={"Authorization": f"Bearer {token}"})
        assert logout_res.status_code == 200
        assert logout_res.json()["status"] == "LOGGED_OUT"

        # Subsequent HTTP call fails with 401
        assert client.get("/api/v1/devices", headers={"Authorization": f"Bearer {token}"}).status_code == 401

        # Socket cannot be used anymore
        with pytest.raises(Exception):
            ws.send_text("ping")
            ws.receive_text()


def test_ws_idle_expiry_during_active_connection(s2b_env, monkeypatch):
    client = s2b_env["client"]
    monkeypatch.setenv("SMARTLAB_WS_REVALIDATE_SECONDS", "0.05")

    # Mint short-lived session (expires in 0.2s)
    auth = AuthService()
    with SessionLocal() as db:
        acc = db.get(AdminAccount, s2b_env["super_id"])
        sess, short_tok = auth.create_session(db, acc, "WEB_DASHBOARD")
        sess.expires_at = datetime.now(timezone.utc) + timedelta(milliseconds=200)
        db.commit()
        short_sid = sess.admin_session_id

    with pytest.raises(Exception):
        with client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{short_tok}"]) as ws:
            # Wait without sending any client frames — background expiry loop must terminate socket cleanly
            ws.receive_text()

    with SessionLocal() as db:
        assert db.get(AdminSession, short_sid).status == "EXPIRED"


def test_ws_evicts_expired_session_on_broadcast_and_respects_lab_unassignment(s2b_env):
    client = s2b_env["client"]

    # Part A: If DB expires a session while WS is connected, next telemetry broadcast closes WS without delivering
    with client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{s2b_env['tok_b']}"]) as ws_b:
        with SessionLocal() as db:
            sess = db.get(AdminSession, s2b_env["sess_b_id"])
            sess.expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
            db.commit()

        client.post("/api/v1/telemetry", json={
            "event_id": str(uuid4()),
            "device_id": s2b_env["dev_b_id"],
            "collected_at": time.time(),
            "cpu_percent": 50.0,
            "memory_percent": 50.0,
            "disk_percent": 50.0,
            "bytes_sent": 100,
            "bytes_received": 100,
            "uptime_seconds": 60,
        })
        with pytest.raises(Exception):
            ws_b.receive_json()

    # Part B: Mid-connection lab unassignment via API drops broadcasts for revoked lab
    with client.websocket_connect("/api/v1/ws", subprotocols=[f"bearer.{s2b_env['tok_fac']}"]) as ws_fac:
        del_res = client.delete(
            f"/api/v1/admin/{s2b_env['faculty_id']}/labs/{s2b_env['lab_a_id']}",
            headers={"Authorization": f"Bearer {s2b_env['tok_super']}"},
        )
        assert del_res.status_code == 200

        # Telemetry on Lab A must NOT reach unassigned faculty socket; ping verifies socket alive & empty
        client.post("/api/v1/telemetry", json={
            "event_id": str(uuid4()),
            "device_id": s2b_env["dev_a_id"],
            "collected_at": time.time(),
            "cpu_percent": 25.0,
            "memory_percent": 40.0,
            "disk_percent": 30.0,
            "bytes_sent": 100,
            "bytes_received": 100,
            "uptime_seconds": 60,
        })
        ws_fac.send_text("ping")
        assert ws_fac.receive_text() == "pong"


# ---------------------------------------------------------------------------
# 4. WEB_DASHBOARD Login Identity (Zero Fake Workstation Rows)
# ---------------------------------------------------------------------------

def test_web_dashboard_login_without_impersonating_pc01_or_fake_device(s2b_env):
    client = s2b_env["client"]
    with SessionLocal() as db:
        device_count_before = db.query(Device).count()
        assert db.get(Device, "WEB_DASHBOARD") is None

    event_id = str(uuid4())
    assert client.post("/api/v1/admin/access-attempt", json={
        "event_id": event_id,
        "device_id": "WEB_DASHBOARD",
    }).status_code == 200

    # Cannot reuse WEB_DASHBOARD access attempt on PC-01
    assert client.post("/api/v1/auth/admin/login", json={
        "event_id": event_id,
        "device_id": "PC-01",
        "username": s2b_env["super_user"],
        "password": "SuperSecretPass123!",
    }).status_code == 400

    login_res = client.post("/api/v1/auth/admin/login", json={
        "event_id": event_id,
        "device_id": "WEB_DASHBOARD",
        "username": s2b_env["super_user"],
        "password": "SuperSecretPass123!",
    })
    assert login_res.status_code == 200
    body = login_res.json()
    assert body["device_id"] == "WEB_DASHBOARD"
    token = body["access_token"]
    session_id = body["admin_session_id"]

    with SessionLocal() as db:
        assert db.query(Device).count() == device_count_before
        assert db.get(Device, "WEB_DASHBOARD") is None
        ev = db.get(AdminAccessEvent, event_id)
        sess = db.get(AdminSession, session_id)
        assert ev.device_id is None and ev.client_identity == "WEB_DASHBOARD"
        assert sess.device_id is None and sess.client_identity == "WEB_DASHBOARD"

    # WEB_DASHBOARD session works across REST & WS and handles create_policy without lab_id cleanly (400)
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/v1/devices", headers=headers).status_code == 200
    assert client.get("/api/v1/dashboard/stats", headers=headers).status_code == 200
    assert client.post("/api/v1/policies", headers=headers, json={
        "policy_name": "Missing Lab Portal Policy",
        "effective_from": datetime.now(timezone.utc).isoformat(),
        "idle_threshold_seconds": 1800,
    }).status_code == 400
    assert client.post("/api/v1/auth/admin/logout", headers=headers).status_code == 200


# ---------------------------------------------------------------------------
# 5. Durable Cross-Restart, Multi-Device & Multi-IP Brute-Force Protection
# ---------------------------------------------------------------------------

def test_brute_force_persists_across_restarts_and_multiple_devices(s2b_env):
    from backend.app.api.auth import failures

    client = s2b_env["client"]
    target_user = f"s2b_bf_user_{s2b_env['suffix']}"
    with SessionLocal() as db:
        AuthService().create_account(db, target_user, "StrongTargetPass123!", "LAB_ADMIN")
        db.commit()

    # Spread 5 wrong guesses across multiple distinct devices (PC-A, PC-B, WEB_DASHBOARD)
    device_cycle = [s2b_env["dev_a_id"], s2b_env["dev_b_id"], "WEB_DASHBOARD", s2b_env["dev_a_id"], "WEB_DASHBOARD"]
    for dev in device_cycle:
        ev = str(uuid4())
        assert client.post("/api/v1/admin/access-attempt", json={"event_id": ev, "device_id": dev}).status_code == 200
        res = client.post("/api/v1/auth/admin/login", json={
            "event_id": ev,
            "device_id": dev,
            "username": target_user,
            "password": "WrongPassword999!",
        })
        assert res.status_code == 401

    # Simulate full process restart / worker failover by clearing in-memory failures dict!
    failures.clear()

    # Attempt 6 with the CORRECT password on yet another device must still fail due to DB persistence!
    ev6 = str(uuid4())
    assert client.post("/api/v1/admin/access-attempt", json={"event_id": ev6, "device_id": s2b_env["dev_b_id"]}).status_code == 200
    res6 = client.post("/api/v1/auth/admin/login", json={
        "event_id": ev6,
        "device_id": s2b_env["dev_b_id"],
        "username": target_user,
        "password": "StrongTargetPass123!",
    })
    assert res6.status_code == 401

    # Expire DB window manually -> subsequent valid login succeeds and clears AuthFailureRecord rows
    with SessionLocal() as db:
        db.query(AuthFailureRecord).filter_by(username=target_user).update(
            {"failed_at": datetime.now(timezone.utc) - timedelta(minutes=10)},
            synchronize_session=False,
        )
        db.commit()

    ev7 = str(uuid4())
    assert client.post("/api/v1/admin/access-attempt", json={"event_id": ev7, "device_id": "WEB_DASHBOARD"}).status_code == 200
    res7 = client.post("/api/v1/auth/admin/login", json={
        "event_id": ev7,
        "device_id": "WEB_DASHBOARD",
        "username": target_user,
        "password": "StrongTargetPass123!",
    })
    assert res7.status_code == 200
    with SessionLocal() as db:
        uncleared = db.query(AuthFailureRecord).filter(
            AuthFailureRecord.username == target_user,
            AuthFailureRecord.cleared_at.is_(None),
        ).count()
        assert uncleared == 0


def test_ip_rate_limit_blocks_multi_username_spraying(s2b_env, monkeypatch):
    monkeypatch.setenv("SMARTLAB_MAX_IP_LOGIN_FAILURES", "4")
    client = s2b_env["client"]

    # Clean active loopback IP records so threshold test is isolated and deterministic
    with SessionLocal() as db:
        db.query(AuthFailureRecord).filter(AuthFailureRecord.cleared_at.is_(None)).update(
            {"cleared_at": datetime.now(timezone.utc)},
            synchronize_session=False,
        )
        db.commit()

    for i in range(4):
        ev = str(uuid4())
        assert client.post("/api/v1/admin/access-attempt", json={"event_id": ev, "device_id": "WEB_DASHBOARD"}).status_code == 200
        assert client.post("/api/v1/auth/admin/login", json={
            "event_id": ev,
            "device_id": "WEB_DASHBOARD",
            "username": f"nonexistent_spray_{i}_{s2b_env['suffix']}",
            "password": "WrongPassword123!",
        }).status_code == 401

    # Now even a DIFFERENT legitimate account fails from the throttled IP
    ev_legit = str(uuid4())
    assert client.post("/api/v1/admin/access-attempt", json={"event_id": ev_legit, "device_id": "WEB_DASHBOARD"}).status_code == 200
    res_blocked = client.post("/api/v1/auth/admin/login", json={
        "event_id": ev_legit,
        "device_id": "WEB_DASHBOARD",
        "username": s2b_env["super_user"],
        "password": "SuperSecretPass123!",
    })
    assert res_blocked.status_code == 401

    # Clean up spray records so subsequent unrelated tests on 127.0.0.1 aren't affected
    with SessionLocal() as db:
        db.query(AuthFailureRecord).filter(AuthFailureRecord.cleared_at.is_(None)).update(
            {"cleared_at": datetime.now(timezone.utc)},
            synchronize_session=False,
        )
        db.commit()


# ---------------------------------------------------------------------------
# 6. Disposable Migration Upgrade & Downgrade Roundtrip (d2e7b1a9c401)
# ---------------------------------------------------------------------------

def test_stage2b_alembic_upgrade_and_downgrade_roundtrip_isolated(tmp_path: Path):
    """Verifies c8f1a4d9e2b3 -> d2e7b1a9c401 -> c8f1a4d9e2b3 on isolated SQLite (and disposable PG if configured)."""
    from dotenv import dotenv_values
    from sqlalchemy.engine import make_url

    project_root = Path(__file__).resolve().parents[2]
    env_vals = dotenv_values(project_root / ".env")
    raw_pg_url = env_vals.get("SMARTLAB_DATABASE_URL") or ""

    targets: list[tuple[str, str | None, object | None]] = [
        (f"sqlite:///{(tmp_path / 's2b_mig.sqlite').resolve().as_posix()}", None, None)
    ]

    if raw_pg_url.startswith("postgresql+psycopg"):
        base_url = make_url(raw_pg_url)
        disposable_db = f"smartlab_disposable_s2b_{uuid4().hex[:10]}"
        assert disposable_db != base_url.database
        admin_engine = create_engine(base_url.set(database="postgres"), isolation_level="AUTOCOMMIT")
        try:
            with admin_engine.connect() as conn:
                conn.execute(text(f'CREATE DATABASE "{disposable_db}"'))
            pg_url = base_url.set(database=disposable_db).render_as_string(hide_password=False)
            targets.append((pg_url, disposable_db, admin_engine))
        except Exception:
            admin_engine.dispose()

    for db_url, disp_db_name, pg_admin_eng in targets:
        alembic_cfg = Config(str(project_root / "alembic.ini"))
        alembic_cfg.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))
        prev_url = os.environ.get("SMARTLAB_DATABASE_URL")
        os.environ["SMARTLAB_DATABASE_URL"] = db_url
        try:
            command.upgrade(alembic_cfg, "c8f1a4d9e2b3")
            command.upgrade(alembic_cfg, "d2e7b1a9c401")

            eng = create_engine(db_url)
            try:
                insp = inspect(eng)
                assert "auth_failure_records" in insp.get_table_names()
                sess_cols = {c["name"]: c for c in insp.get_columns("admin_sessions")}
                evt_cols = {c["name"]: c for c in insp.get_columns("admin_access_events")}
                assert sess_cols["device_id"]["nullable"] is True
                assert evt_cols["device_id"]["nullable"] is True
                assert "client_identity" in sess_cols and "client_identity" in evt_cols

                # Verify WEB_DASHBOARD row with NULL device_id works on PostgreSQL/SQLite without devices row,
                # and verify downgrade safely blocks when NULL device_id rows exist!
                with eng.begin() as conn:
                    conn.execute(text(
                        "INSERT INTO admin_accounts (admin_id, username, password_hash, role, enabled) "
                        "VALUES ('adm-mig', 'mig-user', 'scrypt$dummy', 'SUPER_ADMIN', true)"
                    ))
                    conn.execute(text(
                        "INSERT INTO admin_sessions (admin_session_id, admin_id, device_id, client_identity, role, token_hash, started_at, expires_at, status) "
                        "VALUES ('sess-mig', 'adm-mig', NULL, 'WEB_DASHBOARD', 'SUPER_ADMIN', 'hash-mig', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 'ACTIVE')"
                    ))
            finally:
                eng.dispose()

            with pytest.raises(RuntimeError, match="NULL device_id"):
                command.downgrade(alembic_cfg, "c8f1a4d9e2b3")

            eng2 = create_engine(db_url)
            try:
                with eng2.begin() as conn:
                    conn.execute(text("DELETE FROM admin_sessions WHERE admin_session_id = 'sess-mig'"))
            finally:
                eng2.dispose()

            command.downgrade(alembic_cfg, "c8f1a4d9e2b3")
            eng3 = create_engine(db_url)
            try:
                insp_down = inspect(eng3)
                assert "auth_failure_records" not in insp_down.get_table_names()
                assert {c["name"]: c for c in insp_down.get_columns("admin_sessions")}["device_id"]["nullable"] is False
            finally:
                eng3.dispose()
        finally:
            if prev_url is None:
                os.environ.pop("SMARTLAB_DATABASE_URL", None)
            else:
                os.environ["SMARTLAB_DATABASE_URL"] = prev_url
            if disp_db_name and pg_admin_eng is not None:
                try:
                    with pg_admin_eng.connect() as conn:
                        conn.execute(text(
                            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                            "WHERE datname = :db AND pid <> pg_backend_pid()"
                        ), {"db": disp_db_name})
                        conn.execute(text(f'DROP DATABASE IF EXISTS "{disp_db_name}"'))
                finally:
                    pg_admin_eng.dispose()
