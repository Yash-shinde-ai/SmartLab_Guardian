"""Backend API, security, lifecycle, and decision-engine tests for Monitoring Policies."""

import uuid
from datetime import datetime, time, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from backend.app.core.database import SessionLocal
from backend.app.main import app, evaluate_device_intelligence
from backend.app.models.models import (
    AdminLabAssignment,
    AuthorizationAuditEvent,
    DecisionEvent,
    Device,
    Lab,
    MonitoringPolicy,
    PCTelemetry,
    ShutdownEvent,
    WorkstationOverride,
    WorkstationStateHistory,
)
from backend.app.services.auth import AuthService
from backend.app.services.intelligence import (
    WorkstationIntelligenceEngine,
    select_active_monitoring_policy,
)

client = TestClient(app)
auth_service = AuthService()


@pytest.fixture
def pol_env():
    db = SessionLocal()
    suffix = uuid.uuid4().hex[:8]
    lab_a_id = f"POL-LAB-A-{suffix}"
    lab_b_id = f"POL-LAB-B-{suffix}"
    dev_a_id = f"POL-DEV-A-{suffix}"
    dev_b_id = f"POL-DEV-B-{suffix}"

    lab_a = Lab(lab_id=lab_a_id, name=f"Policy Lab A {suffix}", active=True)
    lab_b = Lab(lab_id=lab_b_id, name=f"Policy Lab B {suffix}", active=True)
    db.add_all([lab_a, lab_b])

    dev_a = Device(
        device_id=dev_a_id,
        pc_number=f"PA-{suffix[:4]}",
        device_name="Policy PC A",
        lab_name=lab_a.name,
        lab_id=lab_a_id,
        last_seen_at=datetime.now(timezone.utc),
    )
    dev_b = Device(
        device_id=dev_b_id,
        pc_number=f"PB-{suffix[:4]}",
        device_name="Policy PC B",
        lab_name=lab_b.name,
        lab_id=lab_b_id,
        last_seen_at=datetime.now(timezone.utc),
    )
    db.add_all([dev_a, dev_b])

    super_acc = auth_service.create_account(
        db, f"pol_super_{suffix}", "SuperPolicyPass123!", "SUPER_ADMIN"
    )
    lab_acc = auth_service.create_account(
        db, f"pol_lab_{suffix}", "LabPolicyPass123!", "LAB_ADMIN"
    )
    fac_acc = auth_service.create_account(
        db, f"pol_fac_{suffix}", "FacPolicyPass123!", "FACULTY"
    )
    stu_acc = auth_service.create_account(
        db, f"pol_stu_{suffix}", "StuPolicyPass123!", "STUDENT"
    )
    db.flush()

    db.add_all([
        AdminLabAssignment(
            assignment_id=str(uuid.uuid4()),
            admin_id=lab_acc.admin_id,
            lab_id=lab_a_id,
            active=True,
        ),
        AdminLabAssignment(
            assignment_id=str(uuid.uuid4()),
            admin_id=fac_acc.admin_id,
            lab_id=lab_a_id,
            active=True,
        ),
    ])

    super_sess, super_token = auth_service.create_session(db, super_acc, dev_a_id)
    _, lab_token = auth_service.create_session(db, lab_acc, dev_a_id)
    _, fac_token = auth_service.create_session(db, fac_acc, dev_a_id)
    _, stu_token = auth_service.create_session(db, stu_acc, dev_a_id)
    db.commit()

    yield {
        "db": db,
        "lab_a_id": lab_a_id,
        "lab_b_id": lab_b_id,
        "dev_a_id": dev_a_id,
        "dev_b_id": dev_b_id,
        "super_headers": {"Authorization": f"Bearer {super_token}"},
        "lab_headers": {"Authorization": f"Bearer {lab_token}"},
        "faculty_headers": {"Authorization": f"Bearer {fac_token}"},
        "student_headers": {"Authorization": f"Bearer {stu_token}"},
        "super_acc": super_acc,
        "super_session_id": super_sess.admin_session_id,
    }
    db.close()


def _base_payload(lab_id: str, name: str = "Energy Guard Policy", **overrides) -> dict:
    payload = {
        "lab_id": lab_id,
        "policy_name": name,
        "effective_from": (datetime.now(timezone.utc) - timedelta(seconds=2)).isoformat(),
        "idle_threshold_seconds": 1800,
        "minimum_confidence": 0.75,
        "warning_duration_seconds": 120,
        "allowed_shutdown_start": "20:00:00",
        "allowed_shutdown_end": "07:00:00",
        "protected_workloads": ["matlab.exe", "python.exe", "  python.exe  "],
        "presence_required": True,
        "enabled": True,
    }
    payload.update(overrides)
    return payload


def test_policy_crud_versioning_status_archive_and_audit(pol_env):
    headers = pol_env["lab_headers"]
    lab_a = pol_env["lab_a_id"]

    # Create v1
    create_res = client.post("/api/v1/policies", headers=headers, json=_base_payload(lab_a))
    assert create_res.status_code == 200, create_res.text
    v1_id = create_res.json()["policy_id"]
    assert create_res.json()["version"] == 1

    # Retrieve policy detail & effective policy
    detail_res = client.get(f"/api/v1/policies/{v1_id}", headers=headers)
    assert detail_res.status_code == 200
    detail = detail_res.json()
    assert detail["policy_name"] == "Energy Guard Policy"
    assert detail["protected_workloads"] == "matlab.exe,python.exe"
    assert detail["minimum_confidence"] == pytest.approx(0.75)
    assert detail["warning_duration_seconds"] == 120

    eff_res = client.get(f"/api/v1/labs/{lab_a}/effective-policy", headers=headers)
    assert eff_res.status_code == 200
    assert eff_res.json()["policy_id"] == v1_id

    # Revise v1 -> v2
    revise_payload = _base_payload(
        lab_a,
        effective_from=(datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),
        idle_threshold_seconds=900,
        warning_duration_seconds=90,
        protected_workloads=["blender.exe"],
    )
    revise_res = client.put(f"/api/v1/policies/{v1_id}", headers=headers, json=revise_payload)
    assert revise_res.status_code == 200, revise_res.text
    v2_id = revise_res.json()["policy_id"]
    assert revise_res.json()["version"] == 2

    # Attempting to revise superseded v1 -> 409; renaming -> 400; cross-lab -> 403
    assert client.put(f"/api/v1/policies/{v1_id}", headers=headers, json=revise_payload).status_code == 409
    assert (
        client.put(
            f"/api/v1/policies/{v2_id}",
            headers=headers,
            json=_base_payload(lab_a, name="Renamed Policy"),
        ).status_code
        == 400
    )

    # Toggle disable v2 -> creates v3 with enabled=False and stops effective policy
    disable_res = client.patch(
        f"/api/v1/policies/{v2_id}/status",
        headers=headers,
        json={"enabled": False},
    )
    assert disable_res.status_code == 200, disable_res.text
    v3_id = disable_res.json()["policy_id"]
    assert disable_res.json()["version"] == 3
    assert disable_res.json()["enabled"] is False

    # Effective policy must now be None (must NOT fall back to v1 or v2!)
    eff_after_disable = client.get(f"/api/v1/labs/{lab_a}/effective-policy", headers=headers)
    assert eff_after_disable.status_code == 200
    assert eff_after_disable.json() is None

    # Idempotent disable returns same version without creating v4
    idem_disable = client.patch(
        f"/api/v1/policies/{v3_id}/status",
        headers=headers,
        json={"enabled": False},
    )
    assert idem_disable.status_code == 200
    assert idem_disable.json()["policy_id"] == v3_id
    assert idem_disable.json()["version"] == 3

    # Re-enable v3 -> creates v4 with enabled=True
    enable_res = client.patch(
        f"/api/v1/policies/{v3_id}/status",
        headers=headers,
        json={"enabled": True},
    )
    assert enable_res.status_code == 200
    v4_id = enable_res.json()["policy_id"]
    assert enable_res.json()["version"] == 4
    assert enable_res.json()["enabled"] is True

    # Attach a DecisionEvent FK to v4 and verify safe archive succeeds (no FK crash!)
    db = pol_env["db"]
    db.add(
        DecisionEvent(
            event_id=str(uuid.uuid4()),
            device_id=pol_env["dev_a_id"],
            state="IDLE",
            decision="KEEP_ON",
            reason="IDLE_SESSION",
            policy_id=v4_id,
            policy_version=4,
            recorded_at=datetime.now(timezone.utc),
        )
    )
    db.commit()

    arch_res = client.delete(f"/api/v1/policies/{v4_id}", headers=headers)
    assert arch_res.status_code == 200
    assert arch_res.json()["status"] == "archived"

    # Archived policy cannot be re-enabled or revised via PUT (cannot reactivate lineage)
    assert (
        client.patch(
            f"/api/v1/policies/{v4_id}/status",
            headers=headers,
            json={"enabled": True},
        ).status_code
        == 409
    )
    reactivate_via_put = client.put(
        f"/api/v1/policies/{v4_id}",
        headers=headers,
        json=_base_payload(lab_a, idle_threshold_seconds=600, enabled=True),
    )
    assert reactivate_via_put.status_code == 409
    assert "archived" in reactivate_via_put.json()["detail"].lower()

    # Earlier superseded version in archived lineage also stays rejected on PUT
    assert (
        client.put(
            f"/api/v1/policies/{v1_id}",
            headers=headers,
            json=_base_payload(lab_a, idle_threshold_seconds=600, enabled=True),
        ).status_code
        == 409
    )

    # Confirm no extra versions were created after archive
    db.expire_all()
    lineage_versions = (
        db.query(MonitoringPolicy)
        .filter_by(lab_id=lab_a, policy_name="Energy Guard Policy")
        .all()
    )
    assert len(lineage_versions) == 4
    assert all(not row.enabled or row.effective_until is not None for row in lineage_versions)

    # Active latest policy in another name can still be revised normally
    active_pol = client.post(
        "/api/v1/policies",
        headers=headers,
        json=_base_payload(lab_a, name="Normal Active Policy"),
    )
    assert active_pol.status_code == 200
    active_v1_id = active_pol.json()["policy_id"]
    active_rev = client.put(
        f"/api/v1/policies/{active_v1_id}",
        headers=headers,
        json=_base_payload(lab_a, name="Normal Active Policy", idle_threshold_seconds=1500),
    )
    assert active_rev.status_code == 200
    assert active_rev.json()["version"] == 2

    # Verify full audit trail
    db.expire_all()
    policy_audits = (
        db.query(AuthorizationAuditEvent)
        .filter(
            AuthorizationAuditEvent.resource_lab_id == lab_a,
            AuthorizationAuditEvent.resource_type.in_(
                ["POLICY", "POLICY_ENABLE", "POLICY_DISABLE", "POLICY_ARCHIVE"]
            ),
            AuthorizationAuditEvent.result == "ALLOWED",
        )
        .all()
    )
    audit_types = [ev.resource_type for ev in policy_audits]
    assert audit_types.count("POLICY") == 4
    assert "POLICY_DISABLE" in audit_types
    assert "POLICY_ENABLE" in audit_types
    assert "POLICY_ARCHIVE" in audit_types


def test_policy_validation_and_role_lab_isolation(pol_env):
    lab_a = pol_env["lab_a_id"]
    lab_b = pol_env["lab_b_id"]

    # Unauthenticated -> 401
    assert client.get("/api/v1/policies").status_code == 401
    assert client.post("/api/v1/policies", json=_base_payload(lab_a)).status_code == 401

    # Validation edge cases -> 422
    bad_payloads = [
        _base_payload(lab_a, policy_name="   "),
        _base_payload(lab_a, idle_threshold_seconds=0),
        _base_payload(lab_a, warning_duration_seconds=-1),
        _base_payload(lab_a, minimum_confidence=1.25),
        _base_payload(lab_a, allowed_shutdown_start="20:00:00", allowed_shutdown_end=None),
        _base_payload(lab_a, allowed_shutdown_start="20:00:00", allowed_shutdown_end="20:00:00"),
        _base_payload(
            lab_a,
            effective_from="2026-12-06T12:00:00Z",
            effective_until="2026-12-06T11:00:00Z",
        ),
    ]
    for bad in bad_payloads:
        assert client.post("/api/v1/policies", headers=pol_env["super_headers"], json=bad).status_code == 422

    # Create policies in Lab A and Lab B as SUPER_ADMIN
    res_a = client.post("/api/v1/policies", headers=pol_env["super_headers"], json=_base_payload(lab_a, "Lab A Rule"))
    res_b = client.post("/api/v1/policies", headers=pol_env["super_headers"], json=_base_payload(lab_b, "Lab B Rule"))
    assert res_a.status_code == 200 and res_b.status_code == 200
    pol_a_id = res_a.json()["policy_id"]
    pol_b_id = res_b.json()["policy_id"]

    # STUDENT denied everywhere -> 403
    assert client.get("/api/v1/policies", headers=pol_env["student_headers"]).status_code == 403
    assert client.get(f"/api/v1/policies/{pol_a_id}", headers=pol_env["student_headers"]).status_code == 403

    # FACULTY read-only on assigned lab, denied on Lab B & mutations
    fac_list = client.get("/api/v1/policies", headers=pol_env["faculty_headers"])
    assert fac_list.status_code == 200
    assert {p["policy_id"] for p in fac_list.json()} == {pol_a_id}
    assert client.get(f"/api/v1/policies/{pol_a_id}", headers=pol_env["faculty_headers"]).status_code == 200
    assert client.get(f"/api/v1/policies/{pol_b_id}", headers=pol_env["faculty_headers"]).status_code == 403
    assert client.post("/api/v1/policies", headers=pol_env["faculty_headers"], json=_base_payload(lab_a)).status_code == 403
    assert client.patch(f"/api/v1/policies/{pol_a_id}/status", headers=pol_env["faculty_headers"], json={"enabled": False}).status_code == 403
    assert client.delete(f"/api/v1/policies/{pol_a_id}", headers=pol_env["faculty_headers"]).status_code == 403

    # LAB_ADMIN cannot access or mutate Lab B -> 403 + DENIED audit
    assert client.get(f"/api/v1/policies?lab_id={lab_b}", headers=pol_env["lab_headers"]).status_code == 403
    assert client.get(f"/api/v1/policies/{pol_b_id}", headers=pol_env["lab_headers"]).status_code == 403
    assert client.put(f"/api/v1/policies/{pol_b_id}", headers=pol_env["lab_headers"], json=_base_payload(lab_b, "Lab B Rule")).status_code == 403
    assert client.patch(f"/api/v1/policies/{pol_b_id}/status", headers=pol_env["lab_headers"], json={"enabled": False}).status_code == 403
    assert client.delete(f"/api/v1/policies/{pol_b_id}", headers=pol_env["lab_headers"]).status_code == 403

    db = pol_env["db"]
    denied_b = db.query(AuthorizationAuditEvent).filter_by(resource_lab_id=lab_b, result="DENIED").count()
    assert denied_b >= 4


def test_decision_engine_enforces_saved_policy_rules_and_safety_boundaries(pol_env):
    db = pol_env["db"]
    lab_a = pol_env["lab_a_id"]
    dev_a_id = pol_env["dev_a_id"]
    dev_a = db.get(Device, dev_a_id)
    now_utc = datetime(2026, 12, 6, 14, 0, 0, tzinfo=timezone.utc)
    dev_a.last_seen_at = now_utc - timedelta(seconds=5)

    telemetry = PCTelemetry(
        event_id=str(uuid.uuid4()),
        device_id=dev_a_id,
        collected_at=now_utc - timedelta(seconds=5),
        cpu_percent=4.0,
        memory_percent=25.0,
        disk_percent=3.0,
        bytes_sent=100,
        bytes_received=100,
        uptime_seconds=3600.0,
    )
    activity = WorkstationStateHistory(
        event_id=str(uuid.uuid4()),
        device_id=dev_a_id,
        recorded_at=now_utc - timedelta(seconds=5),
        idle_seconds=2400.0,
    )
    db.add_all([telemetry, activity])

    # Global higher-version policy vs Lab A specific policy -> Lab A policy must win
    global_policy = MonitoringPolicy(
        policy_id=str(uuid.uuid4()),
        lab_id=None,
        policy_name="Global Fallback",
        version=9,
        effective_from=now_utc - timedelta(hours=1),
        idle_threshold_seconds=3600,
        warning_duration_seconds=60,
        protected_workloads="",
        presence_required=True,
        enabled=True,
        created_by=pol_env["super_acc"].admin_id,
    )
    # Daytime shutdown window 13:00-16:00 includes 14:00 UTC; presence_required=False
    lab_policy_day = MonitoringPolicy(
        policy_id=str(uuid.uuid4()),
        lab_id=lab_a,
        policy_name="Day Policy",
        version=1,
        effective_from=now_utc - timedelta(minutes=10),
        idle_threshold_seconds=1200,
        warning_duration_seconds=75,
        allowed_shutdown_start=time(13, 0),
        allowed_shutdown_end=time(16, 0),
        protected_workloads="custom_solver.exe",
        presence_required=False,
        enabled=True,
        created_by=pol_env["super_acc"].admin_id,
    )
    db.add_all([global_policy, lab_policy_day])
    db.commit()

    selected = select_active_monitoring_policy(db, dev_a, now_utc)
    assert selected is not None
    assert selected.policy_id == lab_policy_day.policy_id

    engine = WorkstationIntelligenceEngine()

    # 1. With presence UNKNOWN + presence_required=False + multiple fresh low signals + inside window -> SHUTDOWN_CANDIDATE
    intel_unused = engine.evaluate(
        device=dev_a,
        telemetry=telemetry,
        activity=activity,
        policy=selected,
        presence_state="UNKNOWN",
        now=now_utc,
    )
    assert intel_unused.state == "LIKELY_UNUSED"
    assert intel_unused.decision == "SHUTDOWN_CANDIDATE"
    assert intel_unused.policy_id == lab_policy_day.policy_id
    assert intel_unused.evidence["warning_duration_seconds"] == 75

    # 2. High CPU (single low signal prevented) STILL keeps workstation ON even when presence_required=False
    high_cpu_tel = PCTelemetry(
        event_id=str(uuid.uuid4()),
        device_id=dev_a_id,
        collected_at=now_utc - timedelta(seconds=5),
        cpu_percent=55.0,
        memory_percent=30.0,
        disk_percent=3.0,
        bytes_sent=100,
        bytes_received=100,
        uptime_seconds=3600.0,
    )
    intel_high_cpu = engine.evaluate(
        device=dev_a,
        telemetry=high_cpu_tel,
        activity=activity,
        policy=selected,
        presence_state="UNKNOWN",
        now=now_utc,
    )
    assert intel_high_cpu.decision == "KEEP_ON"

    # 3. Outside overnight shutdown window (20:00..07:00 evaluated at 14:00 UTC) -> KEEP_ON
    night_policy = MonitoringPolicy(
        policy_id=str(uuid.uuid4()),
        lab_id=lab_a,
        policy_name="Night Policy",
        version=2,
        effective_from=now_utc - timedelta(minutes=5),
        idle_threshold_seconds=1200,
        warning_duration_seconds=90,
        allowed_shutdown_start=time(20, 0),
        allowed_shutdown_end=time(7, 0),
        protected_workloads="custom_solver.exe",
        presence_required=False,
        enabled=True,
        created_by=pol_env["super_acc"].admin_id,
    )
    intel_outside_window = engine.evaluate(
        device=dev_a,
        telemetry=telemetry,
        activity=activity,
        policy=night_policy,
        presence_state="ABSENT",
        now=now_utc,
    )
    assert intel_outside_window.state == "IDLE"
    assert intel_outside_window.decision == "KEEP_ON"
    assert intel_outside_window.reason == "OUTSIDE_SHUTDOWN_WINDOW"

    # Inside overnight window (02:30 UTC) -> SHUTDOWN_CANDIDATE
    night_time = datetime(2026, 12, 7, 2, 30, 0, tzinfo=timezone.utc)
    dev_a.last_seen_at = night_time - timedelta(seconds=5)
    telemetry_night = PCTelemetry(
        event_id=str(uuid.uuid4()),
        device_id=dev_a_id,
        collected_at=night_time - timedelta(seconds=5),
        cpu_percent=4.0,
        memory_percent=25.0,
        disk_percent=3.0,
        bytes_sent=100,
        bytes_received=100,
        uptime_seconds=3600.0,
    )
    activity_night = WorkstationStateHistory(
        event_id=str(uuid.uuid4()),
        device_id=dev_a_id,
        recorded_at=night_time - timedelta(seconds=5),
        idle_seconds=2400.0,
    )
    intel_inside_night = engine.evaluate(
        device=dev_a,
        telemetry=telemetry_night,
        activity=activity_night,
        policy=night_policy,
        presence_state="ABSENT",
        now=night_time,
    )
    assert intel_inside_night.state == "LIKELY_UNUSED"
    assert intel_inside_night.decision == "SHUTDOWN_CANDIDATE"

    # 4. Active admin override NEVER bypassed by aggressive policy
    override = WorkstationOverride(
        override_id=str(uuid.uuid4()),
        device_id=dev_a_id,
        admin_session_id=pol_env["super_session_id"],
        reason="Overnight benchmark",
        started_at=night_time - timedelta(minutes=10),
        expires_at=night_time + timedelta(hours=2),
        status="ACTIVE",
    )
    intel_override = engine.evaluate(
        device=dev_a,
        telemetry=telemetry_night,
        activity=activity_night,
        override=override,
        policy=night_policy,
        presence_state="ABSENT",
        now=night_time,
    )
    assert intel_override.decision == "KEEP_ON"
    assert intel_override.reason == "ADMIN_OVERRIDE"

    # 5. Live backend evaluate_device_intelligence + protected_workloads + shutdown-status + disable suppression
    from agent.app.core.config import AgentConfig
    from pathlib import Path
    from backend.app.models.models import ApplicationUsage

    safe_cfg = AgentConfig(
        device_id="PC-CHK",
        pc_number="PC-CHK",
        device_name="PC-CHK",
        lab_name=lab_a,
        backend_url="http://localhost:8000",
        telemetry_interval=5.0,
        mode_selection_timeout=15.0,
        buffer_max_events=100,
        log_level="INFO",
        buffer_path=Path("events.jsonl"),
        shutdown_enabled=False,
        shutdown_execution_enabled=False,
    )
    assert safe_cfg.shutdown_enabled is False
    assert safe_cfg.shutdown_execution_enabled is False

    # Mark older policies disabled so live API-created policy is the active authority
    db.query(MonitoringPolicy).update({"enabled": False})
    db.commit()

    res_pol = client.post(
        "/api/v1/policies",
        headers=pol_env["super_headers"],
        json=_base_payload(
            lab_a,
            "Live Guard Policy",
            idle_threshold_seconds=300,
            warning_duration_seconds=45,
            allowed_shutdown_start=None,
            allowed_shutdown_end=None,
            protected_workloads=["custom_solver.exe"],
            presence_required=True,
        ),
    )
    assert res_pol.status_code == 200
    live_pol_id = res_pol.json()["policy_id"]

    dev_a.last_seen_at = datetime.now(timezone.utc)
    db.add(
        PCTelemetry(
            event_id=str(uuid.uuid4()),
            device_id=dev_a_id,
            collected_at=datetime.now(timezone.utc),
            cpu_percent=12.0,
            memory_percent=30.0,
            disk_percent=8.0,
            bytes_sent=100,
            bytes_received=100,
            uptime_seconds=1000.0,
        )
    )
    db.add(
        WorkstationStateHistory(
            event_id=str(uuid.uuid4()),
            device_id=dev_a_id,
            recorded_at=datetime.now(timezone.utc),
            idle_seconds=400.0,
        )
    )
    db.add(
        ApplicationUsage(
            event_id=str(uuid.uuid4()),
            device_id=dev_a_id,
            process_name="custom_solver.exe",
            started_at=datetime.now(timezone.utc) - timedelta(minutes=3),
            ended_at=None,
        )
    )
    db.add(
        ShutdownEvent(
            event_id=str(uuid.uuid4()),
            device_id=dev_a_id,
            candidate_at=datetime.now(timezone.utc) - timedelta(seconds=15),
            warning_started_at=datetime.now(timezone.utc) - timedelta(seconds=10),
            countdown_started_at=datetime.now(timezone.utc) - timedelta(seconds=10),
            status="COUNTDOWN",
            reason="MULTIPLE_SIGNALS_UNUSED",
            policy_id=live_pol_id,
            policy_version=1,
        )
    )
    db.commit()

    shutdown_res = client.get(f"/api/v1/devices/{dev_a_id}/shutdown-status", headers=pol_env["super_headers"])
    assert shutdown_res.status_code == 200
    assert 0 <= shutdown_res.json()["remaining_seconds"] <= 45

    intel_live = evaluate_device_intelligence(db, dev_a)
    assert intel_live.policy_id == live_pol_id
    assert intel_live.state == "BACKGROUND_WORK"
    assert intel_live.decision == "KEEP_ON"

    # Disable Live Guard Policy -> decision engine must immediately drop policy_id
    disable_live = client.patch(
        f"/api/v1/policies/{live_pol_id}/status",
        headers=pol_env["super_headers"],
        json={"enabled": False},
    )
    assert disable_live.status_code == 200
    db.expire_all()
    intel_after_disable = evaluate_device_intelligence(db, dev_a)
    assert intel_after_disable.policy_id is None
