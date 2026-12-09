"""Cross-layer end-to-end verification wiring real Agent components, FastAPI backend, database persistence, and dashboard APIs."""

from datetime import datetime, time, timedelta, timezone
import json
from pathlib import Path
import uuid

import httpx
from fastapi.testclient import TestClient

from agent.app.communication.buffer import EventBuffer
from agent.app.communication.client import BackendClient
from agent.app.core.commands import CommandRelay
from agent.app.core.config import AgentConfig
from agent.app.core.decision import Decision, DecisionResult, WorkstationState
from agent.app.core.shutdown_controller import ShutdownController, ShutdownState
from agent.app.core.shutdown_provider import MockShutdownProvider
from agent.app.monitoring.presence import (
    BasePresenceProvider,
    PresenceProviderType,
    PresenceReading,
    PresenceState,
    PresenceValidator,
    SensorHealthStatus,
)
from backend.app.main import app


class _AppSyncTransport(httpx.BaseTransport):
    """Forwards real synchronous BackendClient HTTP requests directly to FastAPI TestClient."""

    def __init__(self, test_client: TestClient) -> None:
        self._client = test_client

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        target = request.url.path
        if request.url.query:
            target = f"{target}?{request.url.query.decode('ascii')}"
        headers = {k: v for k, v in request.headers.items() if k.lower() not in {"host", "content-length"}}
        res = self._client.request(
            request.method,
            target,
            headers=headers,
            content=request.content,
        )
        return httpx.Response(res.status_code, headers=dict(res.headers), content=res.content)


class _ApprovedRadarSensor(BasePresenceProvider):
    provider_type = PresenceProviderType.CUSTOM_PHYSICAL
    is_real_sensor = True

    def is_healthy(self) -> bool:
        return True

    def get_health_status(self) -> SensorHealthStatus:
        return SensorHealthStatus.HEALTHY

    def read_presence(self) -> PresenceReading:
        return PresenceReading(
            state=PresenceState.ABSENT,
            timestamp=datetime.now(timezone.utc),
            confidence=0.98,
            provider_name="CUSTOM_PHYSICAL",
            provider_type=PresenceProviderType.CUSTOM_PHYSICAL,
            health_status=SensorHealthStatus.HEALTHY,
            is_real_sensor=True,
        )


def test_cross_layer_e2e_agent_backend_database_workflows(tmp_path: Path, monkeypatch):
    from backend.app.core.database import SessionLocal
    from backend.app.models.models import AdminAccount, AdminLabAssignment, Lab
    from backend.app.services.auth import AuthService

    suffix = uuid.uuid4().hex[:8]
    lab_id = f"E2EX-LAB-{suffix}"
    dev_id = f"E2EX-PC-{suffix}"
    browser_token = f"b{suffix}" * 5
    super_user = f"e2ex-super-{suffix}"
    teacher_user = f"e2ex-teacher-{suffix}"
    password = "cross-layer e2e password 123"
    monkeypatch.setenv("SMARTLAB_BROWSER_TOKENS", json.dumps({dev_id: browser_token}))

    api_client = TestClient(app, base_url="https://testserver")
    with SessionLocal() as db:
        auth = AuthService()
        super_acc = auth.create_account(db, super_user, password, "SUPER_ADMIN")
        teacher_acc = auth.create_account(db, teacher_user, password, "SUBJECT_TEACHER")
        db.add(Lab(lab_id=lab_id, name=f"Cross Layer Lab {suffix}", active=True))
        db.add(AdminLabAssignment(assignment_id=str(uuid.uuid4()), admin_id=teacher_acc.admin_id, lab_id=lab_id, active=True))
        db.commit()
        teacher_id = teacher_acc.admin_id

    super_login = api_client.post("/api/v1/auth/browser/login", json={"username": super_user, "password": password})
    assert super_login.status_code == 200
    super_headers = {"Authorization": f"Bearer {super_login.json()['access_token']}"}

    teacher_login = api_client.post("/api/v1/auth/browser/login", json={"username": teacher_user, "password": password})
    assert teacher_login.status_code == 200
    teacher_headers = {"Authorization": f"Bearer {teacher_login.json()['access_token']}"}

    # 1. Create active monitoring policy + restricted app + practical schedule + maintenance record
    now = datetime.now(timezone.utc)
    pol_res = api_client.post("/api/v1/policies", headers=super_headers, json={
        "lab_id": lab_id,
        "policy_name": f"E2E Guard {suffix}",
        "effective_from": (now - timedelta(minutes=5)).isoformat(),
        "idle_threshold_seconds": 600,
        "warning_duration_seconds": 15,
        "allowed_shutdown_start": "00:00:00",
        "allowed_shutdown_end": "23:59:59",
        "protected_workloads": ["python.exe"],
        "restricted_applications": ["cheat.exe"],
        "restricted_domains": ["blocked-exam.example"],
        "enforce_restrictions": True,
        "enabled": True,
    })
    assert pol_res.status_code == 200, pol_res.text
    policy_id = pol_res.json()["policy_id"]

    # 2. Issue one-time workstation enrollment credential via Admin API
    enroll_res = api_client.post("/api/v1/workstation-enrollments", headers=super_headers, json={
        "device_id": dev_id,
        "pc_number": "99",
        "device_name": "E2E PC 99",
        "hostname": "e2e-pc-99",
        "lab_id": lab_id,
    })
    assert enroll_res.status_code == 201, enroll_res.text
    enrollment_code = enroll_res.json()["enrollment_code"]

    # 3. Connect real Agent BackendClient using one-time enrollment code -> exchange -> confirm
    code_file = tmp_path / "enrollment.code"
    code_file.write_text(enrollment_code, encoding="utf-8")
    token_file = tmp_path / "device.token"
    buffer = EventBuffer(tmp_path / "events.jsonl", max_events=200)
    agent_client = BackendClient(
        "https://testserver",
        buffer,
        transport=_AppSyncTransport(api_client),
        device_token_path=token_file,
        enrollment_code_path=code_file,
    )
    PresenceValidator.register_approved_provider_class(_ApprovedRadarSensor, PresenceProviderType.CUSTOM_PHYSICAL)
    try:
        assert agent_client.register_device({
            "device_id": dev_id,
            "pc_number": "99",
            "device_name": "E2E PC 99",
            "lab_name": f"Cross Layer Lab {suffix}",
            "agent_version": "2.0.0-e2e",
        }) is True
        assert token_file.exists() and not code_file.exists()

        # Schedule created by assigned SUBJECT_TEACHER for this lab + workstation
        sched_res = api_client.post(f"/api/v1/labs/{lab_id}/schedules", headers=teacher_headers, json={
            "lab_id": lab_id,
            "schedule_name": "Physics Practical",
            "schedule_date": now.astimezone().date().isoformat(),
            "start_time": "00:00:00",
            "end_time": "23:59:59",
            "subject_name": "Physics",
            "subject_code": "PHY-101",
            "batch_name": "Batch-E2E",
            "teacher_id": teacher_id,
            "workstation_ids": [dev_id],
            "enabled": True,
        })
        assert sched_res.status_code == 200, sched_res.text

        # Maintenance log recorded and readable via dashboard API
        maint_res = api_client.post(f"/api/v1/devices/{dev_id}/maintenance", headers=super_headers, json={
            "issue_description": "Fan calibration",
            "maintenance_date": now.isoformat(),
            "action_taken": "Cleaned cooling fan",
            "technician_identifier": "tech-e2e",
            "resolution_status": "RESOLVED",
        })
        assert maint_res.status_code == 201, maint_res.text

        # Agent starts session, sends heartbeat, telemetry, security event, and syncs browser policy
        session_id = str(uuid.uuid4())
        assert agent_client.start_device_session({"session_id": session_id, "device_id": dev_id, "mode": "USER"}) == session_id
        assert agent_client.send_heartbeat({"device_id": dev_id, "pc_number": "99", "status": "active", "timestamp": now.timestamp()}) is True
        assert agent_client.send_telemetry({
            "device_id": dev_id,
            "device_session_id": session_id,
            "collected_at": now.timestamp(),
            "cpu_percent": 14.5,
            "memory_percent": 32.0,
            "disk_percent": 40.0,
            "bytes_sent": 1024,
            "bytes_received": 2048,
            "uptime_seconds": 500,
        }) is True
        assert agent_client.send_security_event({
            "event_id": str(uuid.uuid4()),
            "device_id": dev_id,
            "kind": "RESTRICTED_APPLICATION",
            "process_name": "cheat.exe",
            "windows_user": "LAB\\student99",
            "recorded_at": now.isoformat(),
            "action_taken": "TERMINATED",
        }) is True

        # Browser policy endpoint reflects restricted_domains for this enrolled workstation
        bp = api_client.get("/api/v1/browser-visits/policy", params={"device_id": dev_id}, headers={"X-SmartLab-Browser-Token": browser_token})
        assert bp.status_code == 200
        assert "blocked-exam.example" in bp.json()["restricted_domains"]

        # 4. Instructor command -> Agent CommandRelay -> Backend command completion
        cmd_res = api_client.post("/api/v1/admin/commands", headers=super_headers, json={
            "kind": "MESSAGE",
            "device_ids": [dev_id],
            "message": "E2E save work notice",
        })
        assert cmd_res.status_code == 201
        snap = agent_client.control_snapshot(dev_id, None)
        assert snap is not None and len(snap["commands"]) == 1
        relay = CommandRelay(
            report=lambda cmd_id, st, txt: agent_client.command_result(dev_id, cmd_id, st, txt),
            direct=True,
            message=lambda _msg: True,
        )
        relay.receive(snap["commands"])
        batch = api_client.get("/api/v1/admin/commands", headers=super_headers).json()[0]
        assert batch["counts"].get("COMPLETED") == 1

        # 5. Shutdown lifecycle: CANDIDATE -> COUNTDOWN -> Admin Cancel -> Agent control_snapshot cancelled -> no 409 wedge
        # Temporarily disable active schedule so shutdown window is open for ShutdownController E2E test
        sched_id = sched_res.json()["schedule_id"]
        assert api_client.delete(f"/api/v1/schedules/{sched_id}", headers=super_headers).status_code == 200
        sensor = _ApprovedRadarSensor()
        clock_now = {"t": 200.0}
        controller = ShutdownController(
            AgentConfig(
                device_id=dev_id,
                pc_number="99",
                device_name="E2E PC 99",
                lab_name=lab_id,
                backend_url="http://localhost:8000",
                telemetry_interval=5.0,
                mode_selection_timeout=15.0,
                buffer_max_events=100,
                log_level="INFO",
                buffer_path=tmp_path / "events.jsonl",
                shutdown_enabled=True,
                shutdown_warning_seconds=15,
                shutdown_execution_enabled=False,
            ),
            client=agent_client,
            provider=MockShutdownProvider(),
            presence_provider=sensor,
            device_session_id=session_id,
            clock=lambda: clock_now["t"],
            interactive_session=False,
        )
        controller.set_latest_presence_reading(sensor.read_presence())
        decision = DecisionResult(
            state=WorkstationState.LIKELY_UNUSED,
            decision=Decision.SHUTDOWN_CANDIDATE,
            reasons=("ABSENT", "LONG_IDLE"),
            policy_id=policy_id,
            policy_version=1,
            timestamp=datetime.now(timezone.utc),
            signals={"presence": "ABSENT", "idle_seconds": 900, "workload": "NO_SIGNIFICANT_WORKLOAD", "schedule": "NO_SCHEDULE"},
        )
        controller.update(decision)
        assert controller.state == ShutdownState.CANDIDATE
        controller.update(decision)
        assert controller.state == ShutdownState.COUNTDOWN
        active_event_id = controller.event_id

        # Admin cancels via dashboard endpoint
        cancel_res = api_client.post(f"/api/v1/devices/{dev_id}/shutdown/cancel", headers=super_headers, json={"reason": "Instructor extending lab"})
        assert cancel_res.status_code == 200
        snap_after_cancel = agent_client.control_snapshot(dev_id, active_event_id)
        assert snap_after_cancel is not None and snap_after_cancel["cancelled"] is True
        assert controller.cancel("ADMIN_CANCELLED") is True
        assert buffer.pending() == []

        # Verify overview, energy analytics, reports, and maintenance endpoints reflect all E2E persisted data
        ovw = api_client.get("/api/v1/admin/overview", headers=super_headers)
        assert ovw.status_code == 200
        assert any(d["device_id"] == dev_id and d["online"] for d in ovw.json()["devices"])
        eng = api_client.get("/api/v1/analytics/energy", params={"lab_id": lab_id}, headers=super_headers)
        assert eng.status_code == 200 and dev_id in {d["device_id"] for d in eng.json()["devices"]}
        rep = api_client.get("/api/v1/analytics/reports", params={"category": "ALERTS_INCIDENTS", "lab_id": lab_id}, headers=super_headers)
        assert rep.status_code == 200
        maint_list = api_client.get(f"/api/v1/devices/{dev_id}/maintenance", headers=super_headers)
        assert maint_list.status_code == 200 and len(maint_list.json()) == 1
    finally:
        agent_client.close()
        PresenceValidator.unregister_approved_provider_class(_ApprovedRadarSensor)
