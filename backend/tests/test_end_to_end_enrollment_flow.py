from __future__ import annotations

import logging
from pathlib import Path
from uuid import uuid4

import httpx
from starlette.testclient import TestClient

from agent.app.communication.buffer import EventBuffer
from agent.app.communication.client import AgentAuthState, BackendClient
from agent.app.core.agent_core import AgentCore
from agent.app.core.config import AgentConfig
import agent.app.ipc.server as srv_mod
from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import (
    AdminAccount,
    AdminLabAssignment,
    Device,
    Lab,
    WorkstationEnrollment,
)
from backend.app.services.auth import AuthService

_AUTH = AuthService()


def _make_asgi_transport(test_client: TestClient) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        headers = [
            (key, value)
            for key, value in request.headers.items()
            if key.lower() not in {"host", "content-length"}
        ]
        response = test_client.request(
            method=request.method,
            url=str(request.url),
            headers=headers,
            content=request.content,
        )
        return httpx.Response(
            status_code=response.status_code,
            headers=response.headers,
            content=response.content,
        )

    return httpx.MockTransport(handler)


def _setup_admin_and_legacy_device(device_id: str, lab_id: str, lab_name: str) -> dict[str, str]:
    with SessionLocal() as db:
        if db.get(Lab, lab_id) is None:
            db.add(Lab(lab_id=lab_id, name=lab_name, active=True))
            db.flush()
        if db.get(Lab, "E2E-WRONG-LAB") is None:
            db.add(Lab(lab_id="E2E-WRONG-LAB", name="Wrong Laboratory", active=True))
            db.flush()

        account = db.query(AdminAccount).filter_by(username="e2e-enroll-admin").first()
        if account is None:
            account = _AUTH.create_account(db, "e2e-enroll-admin", "secure admin password 123", "SUPER_ADMIN")
        if not db.query(AdminLabAssignment).filter_by(admin_id=account.admin_id, lab_id=lab_id).first():
            db.add(
                AdminLabAssignment(
                    assignment_id=str(uuid4()),
                    admin_id=account.admin_id,
                    lab_id=lab_id,
                    active=True,
                )
            )
        if db.get(Device, device_id) is None:
            db.add(
                Device(
                    device_id=device_id,
                    pc_number=device_id,
                    device_name=f"Workstation {device_id}",
                    lab_name=lab_name,
                    lab_id=lab_id,
                    device_token_hash=None,
                    device_token_created_at=None,
                )
            )
        _, raw_token = _AUTH.create_session(db, account, "WEB_DASHBOARD")
        db.commit()
        return {"Authorization": f"Bearer {raw_token}"}


def _agent_cfg(tmp_path: Path, device_id: str, lab_name: str) -> AgentConfig:
    return AgentConfig(
        device_id=device_id,
        pc_number=device_id,
        device_name=f"Workstation {device_id}",
        lab_name=lab_name,
        backend_url="https://testserver",
        telemetry_interval=0.5,
        mode_selection_timeout=15.0,
        buffer_max_events=100,
        log_level="INFO",
        buffer_path=tmp_path / "events.jsonl",
        device_token_path=tmp_path / "device.token",
        enrollment_code_path=tmp_path / "enrollment.code",
    )


def _run_cycles(core: AgentCore, max_cycles: int) -> None:
    cycles = {"count": 0}

    def stop_after_n(_timeout=None):
        cycles["count"] += 1
        if cycles["count"] >= max_cycles:
            core.stop_event.set()
        return True

    core.stop_event.wait = stop_after_n  # type: ignore[method-assign]
    core.run()


def test_end_to_end_legacy_workstation_recovery_wrong_lab_and_revocation(tmp_path: Path, caplog, monkeypatch):
    monkeypatch.delenv("SMARTLAB_DEVICE_ENROLLMENT_KEY", raising=False)
    original_win32 = srv_mod._HAS_WIN32
    srv_mod._HAS_WIN32 = False
    caplog.set_level(logging.INFO)
    device_id = f"PC-E2E-{uuid4().hex[:6]}"
    lab_id = f"LAB-E2E-{uuid4().hex[:4]}"
    lab_name = "Main E2E Laboratory"

    try:
        admin_headers = _setup_admin_and_legacy_device(device_id, lab_id, lab_name)
        backend_client = TestClient(app, base_url="https://testserver")

        # 1. Pre-existing buffered event must remain preserved across 401 failure and recovery.
        buffer_path = tmp_path / "events.jsonl"
        buffer = EventBuffer(buffer_path)
        buffer.append(
            "telemetry",
            {
                "event_id": "legacy-buf-1",
                "device_id": device_id,
                "collected_at": 1700000000.0,
                "cpu_percent": 11.0,
                "memory_percent": 45.0,
                "disk_percent": 30.0,
                "bytes_sent": 100,
                "bytes_received": 200,
                "uptime_seconds": 600,
            },
        )

        # Unenrolled PC-01 equivalent halts cleanly without storming backend or losing events.
        unenrolled_client = BackendClient(
            "https://testserver",
            buffer,
            transport=_make_asgi_transport(backend_client),
            device_token_path=tmp_path / "device.token",
            enrollment_code_path=tmp_path / "enrollment.code",
        )
        unenrolled_core = AgentCore(_agent_cfg(tmp_path, device_id, lab_name), client=unenrolled_client)
        _run_cycles(unenrolled_core, max_cycles=3)

        assert unenrolled_client.auth_state == AgentAuthState.UNENROLLED
        assert unenrolled_client.is_auth_blocked is True
        assert [ev["payload"]["event_id"] for ev in buffer.pending()] == ["legacy-buf-1"]

        # 2. Admin triggers Enroll/Retry for legacy unclaimed device -> receives one-time code.
        retry_resp = backend_client.post(f"/api/v1/workstation-enrollments/{device_id}/retry", headers=admin_headers)
        assert retry_resp.status_code == 200, retry_resp.text
        enrollment_code = retry_resp.json()["enrollment_code"]

        # 3. Wrong-lab workstation fails 403 without burning the backend code.
        wrong_tmp = tmp_path / "wrong_lab"
        wrong_tmp.mkdir()
        (wrong_tmp / "enrollment.code").write_text(enrollment_code, encoding="utf-8")
        wrong_client = BackendClient(
            "https://testserver",
            EventBuffer(wrong_tmp / "events.jsonl"),
            transport=_make_asgi_transport(backend_client),
            device_token_path=wrong_tmp / "device.token",
            enrollment_code_path=wrong_tmp / "enrollment.code",
        )
        wrong_core = AgentCore(_agent_cfg(wrong_tmp, device_id, "Wrong Laboratory"), client=wrong_client)
        _run_cycles(wrong_core, max_cycles=2)

        assert wrong_client.auth_state == AgentAuthState.AUTH_FAILED
        assert wrong_client.has_device_token is False
        with SessionLocal() as db:
            row = db.get(WorkstationEnrollment, device_id)
            assert row is not None and row.status == "PENDING"

        # 4. Right-lab workstation writes enrollment.code -> auto-enrolls, confirms ACTIVE, flushes buffer.
        (tmp_path / "enrollment.code").write_text(enrollment_code, encoding="utf-8")
        enrolled_client = BackendClient(
            "https://testserver",
            EventBuffer(buffer_path),
            transport=_make_asgi_transport(backend_client),
            device_token_path=tmp_path / "device.token",
            enrollment_code_path=tmp_path / "enrollment.code",
        )
        enrolled_core = AgentCore(_agent_cfg(tmp_path, device_id, lab_name), client=enrolled_client)
        _run_cycles(enrolled_core, max_cycles=1)

        assert enrolled_client.auth_state == AgentAuthState.AUTHENTICATED
        assert enrolled_client.has_device_token is True
        assert (tmp_path / "device.token").exists()
        assert not (tmp_path / "enrollment.code").exists()
        persisted_token = (tmp_path / "device.token").read_text(encoding="utf-8")
        assert EventBuffer(buffer_path).pending() == []

        with SessionLocal() as db:
            row = db.get(WorkstationEnrollment, device_id)
            assert row is not None and row.status == "ACTIVE"

        # 5. Restarting Agent with persisted device.token reuses existing credential without re-enrollment.
        restarted_client = BackendClient(
            "https://testserver",
            EventBuffer(buffer_path),
            transport=_make_asgi_transport(backend_client),
            device_token_path=tmp_path / "device.token",
            enrollment_code_path=tmp_path / "enrollment.code",
        )
        restarted_core = AgentCore(_agent_cfg(tmp_path, device_id, lab_name), client=restarted_client)
        _run_cycles(restarted_core, max_cycles=1)
        assert restarted_client.auth_state == AgentAuthState.AUTHENTICATED
        assert (tmp_path / "device.token").read_text(encoding="utf-8") == persisted_token

        # 6. Admin revokes token -> running Agent stops cleanly on 401 without flooding.
        revoke_resp = backend_client.post(f"/api/v1/devices/{device_id}/token/revoke", headers=admin_headers)
        assert revoke_resp.status_code == 200
        assert revoke_resp.json()["status"] == "REVOKED"

        post_revoke_client = BackendClient(
            "https://testserver",
            EventBuffer(buffer_path),
            transport=_make_asgi_transport(backend_client),
            device_token_path=tmp_path / "device.token",
            enrollment_code_path=tmp_path / "enrollment.code",
        )
        post_revoke_core = AgentCore(_agent_cfg(tmp_path, device_id, lab_name), client=post_revoke_client)
        _run_cycles(post_revoke_core, max_cycles=3)
        assert post_revoke_client.auth_state == AgentAuthState.AUTH_FAILED
        assert post_revoke_client.is_auth_blocked is True

        assert enrollment_code not in caplog.text
        assert persisted_token not in caplog.text
    finally:
        srv_mod._HAS_WIN32 = original_win32
