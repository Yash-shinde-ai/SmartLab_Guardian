import asyncio
import os
import uuid
from datetime import datetime, timedelta, timezone

import httpx

from backend.app.core.database import SessionLocal, engine
from backend.app.main import app
from backend.app.models.models import AdminAccount, AdminLabAssignment, AuthorizationAuditEvent, Lab
from backend.app.services.auth import AuthService

auth = AuthService()
with SessionLocal() as db:
    for username, role in (("scope-super", "SUPER_ADMIN"), ("scope-lab", "LAB_ADMIN"), ("scope-faculty", "FACULTY"), ("scope-student", "STUDENT")):
        auth.create_account(db, username, f"{username} password", role)
    db.commit()


def request(method: str, url: str, **kwargs) -> httpx.Response:
    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.request(method, url, **kwargs)
    return asyncio.run(send())


def token(username: str) -> str:
    device_id = "SCOPE-PC-A"
    request("POST", "/api/v1/devices/register", json={"device_id": device_id, "pc_number": device_id, "device_name": device_id, "lab_name": "LAB-A"})
    event_id = str(uuid.uuid4())
    assert request("POST", "/api/v1/admin/access-attempt", json={"event_id": event_id, "device_id": device_id}).status_code == 200
    response = request("POST", "/api/v1/auth/admin/login", json={"event_id": event_id, "device_id": device_id, "username": username, "password": f"{username} password"})
    assert response.status_code == 200
    return response.json()["access_token"]


def ensure_lab(lab_id: str):
    with SessionLocal() as db:
        lab = db.get(Lab, lab_id) or db.query(Lab).filter_by(name=lab_id).first()
        if lab is None:
            lab = Lab(lab_id=lab_id, name=lab_id)
            db.add(lab)
            db.commit()
            db.refresh(lab)
        return lab


def setup_scope():
    ensure_lab("LAB-A")
    request("POST", "/api/v1/devices/register", json={"device_id": "SCOPE-PC-B", "pc_number": "SCOPE-PC-B", "device_name": "SCOPE-PC-B", "lab_name": "LAB-B"})
    ensure_lab("LAB-B")
    with SessionLocal() as db:
        lab_admin = db.query(AdminAccount).filter_by(username="scope-lab").one()
        faculty = db.query(AdminAccount).filter_by(username="scope-faculty").one()
        lab = db.get(Lab, "LAB-A")
        for account in (lab_admin, faculty):
            existing = db.query(AdminLabAssignment).filter_by(admin_id=account.admin_id, lab_id=lab.lab_id).first()
            if existing is None:
                db.add(AdminLabAssignment(assignment_id=str(uuid.uuid4()), admin_id=account.admin_id, lab_id=lab.lab_id, active=True))
            elif not existing.active:
                existing.active = True
        db.commit()


def test_lab_admin_scope_and_denial_audit():
    setup_scope()
    headers = {"Authorization": f"Bearer {token('scope-lab')}"}
    schedule = {"lab_id": "LAB-A", "schedule_name": "A schedule", "start_time": "14:00:00", "end_time": "17:00:00"}
    assert request("POST", "/api/v1/labs/LAB-A/schedules", headers=headers, json=schedule).status_code == 200
    schedule["lab_id"] = "LAB-B"
    assert request("POST", "/api/v1/labs/LAB-B/schedules", headers=headers, json=schedule).status_code == 403
    assert request("GET", "/api/v1/devices/SCOPE-PC-B", headers=headers).status_code == 403
    policy = {"lab_id": "LAB-B", "policy_name": "B policy", "effective_from": datetime.now(timezone.utc).isoformat(), "idle_threshold_seconds": 1800}
    assert request("POST", "/api/v1/policies", headers=headers, json=policy).status_code == 403
    override = {"reason": "cross-lab attempt", "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()}
    assert request("POST", "/api/v1/devices/SCOPE-PC-B/overrides", headers=headers, json=override).status_code == 403
    with SessionLocal() as db:
        assert db.query(AuthorizationAuditEvent).filter_by(result="DENIED", resource_lab_id="LAB-B").count() >= 3


def test_super_admin_and_student_boundaries():
    setup_scope()
    super_headers = {"Authorization": f"Bearer {token('scope-super')}"}
    assert request("GET", "/api/v1/labs/LAB-B/schedules", headers=super_headers).status_code == 200
    student_headers = {"Authorization": f"Bearer {token('scope-student')}"}
    assert request("GET", "/api/v1/labs/LAB-A/schedules", headers=student_headers).status_code == 403