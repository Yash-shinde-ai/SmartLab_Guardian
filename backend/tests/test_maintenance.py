from datetime import datetime, timezone

import uuid

import pytest

from backend.app.core.database import SessionLocal
from backend.app.api.assistant import assistant_chat
from backend.app.main import app
from backend.app.models.models import AdminAccount, AdminLabAssignment, AdminSession, Device, Lab, MaintenanceAuditEvent, MaintenanceRecord
from backend.app.schemas.maintenance import MaintenanceRecordCreate
from backend.app.services.auth import AuthService
from backend.app.services.maintenance import MaintenanceService


@pytest.fixture
def db_session():
    db = SessionLocal()
    yield db
    admin_ids = [row[0] for row in db.query(AdminAccount.admin_id).filter(AdminAccount.username.like("maintenance-admin-%")).all()]
    lab_ids = [row[0] for row in db.query(Lab.lab_id).filter(Lab.name.like("Maintenance Lab %")).all()]
    device_ids = [row[0] for row in db.query(Device.device_id).filter(Device.lab_id.in_(lab_ids)).all()] if lab_ids else []
    db.query(MaintenanceAuditEvent).delete()
    db.query(MaintenanceRecord).delete()
    if admin_ids:
        db.query(AdminSession).filter(AdminSession.admin_id.in_(admin_ids)).delete(synchronize_session=False)
        db.query(AdminLabAssignment).filter(AdminLabAssignment.admin_id.in_(admin_ids)).delete(synchronize_session=False)
        db.query(AdminAccount).filter(AdminAccount.admin_id.in_(admin_ids)).delete(synchronize_session=False)
    if device_ids:
        db.query(Device).filter(Device.device_id.in_(device_ids)).delete(synchronize_session=False)
    if lab_ids:
        db.query(Lab).filter(Lab.lab_id.in_(lab_ids)).delete(synchronize_session=False)
    db.commit()
    db.close()


def _setup_device(db, device_id="PC-TEST-01"):
    suffix = uuid.uuid4().hex[:8]
    lab = Lab(lab_id=f"MAINT-LAB-{suffix}", name=f"Maintenance Lab {suffix}")
    db.add(lab)
    device = Device(device_id=device_id, pc_number=device_id, device_name=device_id, lab_name=lab.name, lab_id=lab.lab_id)
    db.add(device)
    account = AuthService().create_account(db, f"maintenance-admin-{suffix}", "correct horse battery staple maintenance", "SUPER_ADMIN")
    db.flush()
    session, _ = AuthService().create_session(db, account, device_id)
    db.commit()
    return device, session


def test_maintenance_latest_is_deterministic_and_audited(db_session):
    device, session = _setup_device(db_session)
    service = MaintenanceService()
    service.create(
        db_session,
        device.device_id,
        MaintenanceRecordCreate(
            issue_description="Overheating",
            maintenance_date=datetime(2026, 1, 10, tzinfo=timezone.utc),
            action_taken="Cooling system cleaned",
            technician_identifier="TECH-1",
            resolution_status="RESOLVED",
        ),
        session,
    )
    latest = service.create(
        db_session,
        device.device_id,
        MaintenanceRecordCreate(
            issue_description="Fan noise",
            maintenance_date=datetime(2026, 2, 10, tzinfo=timezone.utc),
            action_taken="Fan replaced",
            technician_identifier="TECH-2",
            resolution_status="RESOLVED",
        ),
        session,
    )

    assert service.latest(db_session, device.device_id, session).record_id == latest.record_id
    assert len(service.history(db_session, device.device_id, session)) == 2
    assert db_session.query(MaintenanceAuditEvent).count() >= 3


def test_maintenance_assistant_context_is_honest_for_missing_record(db_session):
    device, session = _setup_device(db_session, "PC-EMPTY-01")

    result = MaintenanceService.assistant_context(db_session, "What was the most recent maintenance issue for PC-EMPTY-01?", session)

    assert result is not None
    assert "no maintenance record exists" in result[0].lower()
    assert result[1] == []


def test_maintenance_assistant_context_contains_verified_record(db_session):
    device, session = _setup_device(db_session, "PC-TEST-01")
    MaintenanceService().create(
        db_session,
        device.device_id,
        MaintenanceRecordCreate(
            issue_description="Overheating",
            maintenance_date=datetime(2026, 2, 10, tzinfo=timezone.utc),
            action_taken="Cooling system cleaned",
            technician_identifier="TECH-1",
            resolution_status="RESOLVED",
        ),
        session,
    )

    context, sources = MaintenanceService.assistant_context(
        db_session,
        "What was the most recent maintenance issue for PC-TEST-01?",
        session,
    )

    assert "Overheating" in context
    assert "Cooling system cleaned" in context
    assert sources[0]["document"] == "maintenance_records"


def test_assistant_uses_verified_maintenance_context(db_session):
    device, session = _setup_device(db_session, "PC-TEST-01")
    MaintenanceService().create(
        db_session,
        device.device_id,
        MaintenanceRecordCreate(
            issue_description="Overheating",
            maintenance_date=datetime(2026, 2, 10, tzinfo=timezone.utc),
            action_taken="Cooling system cleaned",
            technician_identifier="TECH-1",
            resolution_status="RESOLVED",
        ),
        session,
    )
    from backend.app.services.rag.orchestrator import RAGOrchestrator

    app.state.rag_orchestrator = RAGOrchestrator(config={"RAG_LLM_PROVIDER": "local"})
    response = assistant_chat({"message": "What was the most recent maintenance issue for PC-TEST-01?"}, session=session, db=db_session)

    assert "Overheating" in response["answer"]
    assert response["sources"][0]["document"] == "maintenance_records"
