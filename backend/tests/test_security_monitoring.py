import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect

from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import (
    ActivityAttribution,
    AdminLabAssignment,
    Alert,
    AuthorizationAuditEvent,
    Device,
    Lab,
    RestrictedApplication,
    SecurityEvent,
)
from backend.app.services.auth import AuthService
from backend.app.services.device_auth import issue_token_for_device
from backend.app.services.security_retention import (
    configured_retention_days,
    delete_expired_security_events,
)

client = TestClient(app)
auth_service = AuthService()


@pytest.fixture
def security_env():
    suffix = uuid.uuid4().hex[:8]
    lab_a_id, lab_b_id = f"SEC-LAB-A-{suffix}", f"SEC-LAB-B-{suffix}"
    device_a_id, device_b_id = f"SEC-PC-A-{suffix}", f"SEC-PC-B-{suffix}"
    with SessionLocal() as db:
        lab_a = Lab(lab_id=lab_a_id, name=lab_a_id)
        lab_b = Lab(lab_id=lab_b_id, name=lab_b_id)
        db.add_all([lab_a, lab_b])
        db.flush()
        device_a = Device(
            device_id=device_a_id,
            pc_number=device_a_id,
            device_name=device_a_id,
            lab_name=lab_a.name,
            lab_id=lab_a_id,
        )
        device_b = Device(
            device_id=device_b_id,
            pc_number=device_b_id,
            device_name=device_b_id,
            lab_name=lab_b.name,
            lab_id=lab_b_id,
        )
        db.add_all([device_a, device_b])
        raw_device_token, _ = issue_token_for_device(device_a)

        accounts = {
            role: auth_service.create_account(
                db,
                f"security_{role.lower()}_{suffix}",
                f"SecurityPassword-{role}-123!",
                role,
            )
            for role in ("SUPER_ADMIN", "LAB_ADMIN", "FACULTY", "STUDENT")
        }
        db.flush()
        for role in ("LAB_ADMIN", "FACULTY"):
            db.add(
                AdminLabAssignment(
                    assignment_id=str(uuid.uuid4()),
                    admin_id=accounts[role].admin_id,
                    lab_id=lab_a_id,
                    active=True,
                )
            )
        tokens = {
            role: auth_service.create_session(db, account, device_a_id)[1]
            for role, account in accounts.items()
        }
        db.commit()

    return {
        "suffix": suffix,
        "lab_a_id": lab_a_id,
        "lab_b_id": lab_b_id,
        "device_a_id": device_a_id,
        "device_b_id": device_b_id,
        "device_token": raw_device_token,
        "headers": {
            role: {"Authorization": f"Bearer {token}"}
            for role, token in tokens.items()
        },
        "device_headers": {"X-Device-Token": raw_device_token},
    }


def _policy_payload(lab_id: str | None, process_name: str = "blocked.exe") -> dict:
    return {
        "lab_id": lab_id,
        "process_name": process_name,
        "display_name": "Blocked Application",
        "category": "Games",
        "enabled": True,
    }


def _event_payload(policy_id: str, process_name: str = "blocked.exe") -> dict:
    return {
        "event_id": str(uuid.uuid4()),
        "event_type": "APP_VIOLATION",
        "severity": "WARNING",
        "subject_username": "student-account",
        "details": {"process_name": process_name, "policy_id": policy_id},
        "occurred_at": datetime.now(timezone.utc).isoformat(),
    }


def test_restricted_application_crud_scope_and_effective_policy(security_env):
    a = security_env
    lab_headers = a["headers"]["LAB_ADMIN"]
    response = client.post(
        "/api/v1/security/restricted-applications",
        headers=lab_headers,
        json=_policy_payload(a["lab_a_id"], "Blocked.EXE"),
    )
    assert response.status_code == 201, response.text
    policy = response.json()
    assert policy["process_name"] == "blocked.exe"
    with SessionLocal() as db:
        assert db.query(AuthorizationAuditEvent).filter_by(
            resource_type="RESTRICTED_APP_CREATE",
            resource_id=policy["id"],
            resource_lab_id=a["lab_a_id"],
        ).count() == 1

    assert client.post(
        "/api/v1/security/restricted-applications",
        headers=lab_headers,
        json=_policy_payload(a["lab_b_id"]),
    ).status_code == 403
    assert client.post(
        "/api/v1/security/restricted-applications",
        headers=a["headers"]["FACULTY"],
        json=_policy_payload(a["lab_a_id"]),
    ).status_code == 403
    assert client.post(
        "/api/v1/security/restricted-applications",
        headers=a["headers"]["STUDENT"],
        json=_policy_payload(a["lab_a_id"]),
    ).status_code == 403

    global_policy = client.post(
        "/api/v1/security/restricted-applications",
        headers=a["headers"]["SUPER_ADMIN"],
        json=_policy_payload(None, "shared.exe"),
    )
    assert global_policy.status_code == 201, global_policy.text

    listing = client.get(
        "/api/v1/security/restricted-applications",
        headers=lab_headers,
        params={"lab_id": a["lab_a_id"], "limit": 1},
    )
    assert listing.status_code == 200
    assert listing.json()["total"] == 2
    assert len(listing.json()["items"]) == 1

    effective = client.get(
        "/api/v1/security/restricted-applications/effective",
        headers=a["device_headers"],
    )
    assert effective.status_code == 200, effective.text
    effective_items = {item["process_name"]: item["policy_id"] for item in effective.json()["items"]}
    assert effective_items == {"blocked.exe": policy["id"], "shared.exe": global_policy.json()["id"]}

    updated = client.patch(
        f"/api/v1/security/restricted-applications/{policy['id']}",
        headers=lab_headers,
        json={"enabled": False},
    )
    assert updated.status_code == 200
    assert updated.json()["enabled"] is False
    deleted = client.delete(
        f"/api/v1/security/restricted-applications/{policy['id']}",
        headers=lab_headers,
    )
    assert deleted.status_code == 200


def test_device_event_alert_deduplication_and_role_redaction(security_env, monkeypatch):
    a = security_env
    created = client.post(
        "/api/v1/security/restricted-applications",
        headers=a["headers"]["LAB_ADMIN"],
        json=_policy_payload(a["lab_a_id"]),
    )
    assert created.status_code == 201
    policy_id = created.json()["id"]

    broadcasts = []

    async def record_broadcast(event_data, lab_id=None, recipient_roles=None):
        broadcasts.append((event_data, lab_id, recipient_roles))

    from backend.app.services import connection_manager

    monkeypatch.setattr(connection_manager.manager, "broadcast", record_broadcast)

    no_auth = client.post("/api/v1/security/events", json=_event_payload(policy_id))
    bad_auth = client.post(
        "/api/v1/security/events",
        headers={"X-Device-Token": "invalid-device-credential"},
        json=_event_payload(policy_id),
    )
    assert no_auth.status_code == 401
    assert bad_auth.status_code == 401

    response = client.post(
        "/api/v1/security/events",
        headers=a["device_headers"],
        json=_event_payload(policy_id),
    )
    assert response.status_code == 202, response.text
    assert response.json()["status"] == "accepted"
    assert len(broadcasts) == 1
    assert broadcasts[0][1] == a["lab_a_id"]
    assert broadcasts[0][2] == {"LAB_ADMIN", "SUPER_ADMIN"}

    duplicate_window_event = client.post(
        "/api/v1/security/events",
        headers=a["device_headers"],
        json=_event_payload(policy_id),
    )
    assert duplicate_window_event.status_code == 202
    with SessionLocal() as db:
        assert db.query(SecurityEvent).filter_by(device_id=a["device_a_id"]).count() == 2
        assert db.query(Alert).filter_by(device_id=a["device_a_id"], title="Restricted application detected").count() == 1
    assert len(broadcasts) == 1

    faculty_events = client.get(
        "/api/v1/security/events",
        headers=a["headers"]["FACULTY"],
        params={"lab_id": a["lab_a_id"]},
    )
    assert faculty_events.status_code == 200
    assert faculty_events.json()["items"][0]["subject_username"] is None

    super_events = client.get(
        "/api/v1/security/events",
        headers=a["headers"]["SUPER_ADMIN"],
        params={"lab_id": a["lab_a_id"], "device_id": a["device_a_id"], "event_type": "APP_VIOLATION"},
    )
    assert super_events.status_code == 200
    assert super_events.json()["items"][0]["subject_username"] == "student-account"
    lab_admin_events = client.get(
        "/api/v1/security/events",
        headers=a["headers"]["LAB_ADMIN"],
        params={"lab_id": a["lab_a_id"]},
    )
    assert lab_admin_events.status_code == 200
    assert lab_admin_events.json()["items"][0]["subject_username"] == "student-account"
    assert client.get(
        "/api/v1/security/events",
        headers=a["headers"]["FACULTY"],
        params={"lab_id": a["lab_b_id"]},
    ).status_code == 403


def test_device_event_rejects_policy_from_another_lab(security_env):
    a = security_env
    policy = client.post(
        "/api/v1/security/restricted-applications",
        headers=a["headers"]["SUPER_ADMIN"],
        json=_policy_payload(a["lab_b_id"]),
    )
    assert policy.status_code == 201
    response = client.post(
        "/api/v1/security/events",
        headers=a["device_headers"],
        json=_event_payload(policy.json()["id"]),
    )
    assert response.status_code == 422


def test_security_event_retention_deletes_only_expired_received_events(security_env):
    a = security_env
    now = datetime.now(timezone.utc)
    expired_event_id = str(uuid.uuid4())
    recent_event_id = str(uuid.uuid4())
    with SessionLocal() as db:
        for event_id, received_at in (
            (expired_event_id, now - timedelta(days=31)),
            (recent_event_id, now - timedelta(days=2)),
        ):
            db.add(
                SecurityEvent(
                    id=event_id,
                    device_id=a["device_a_id"],
                    lab_id=a["lab_a_id"],
                    event_type="APP_VIOLATION",
                    severity="WARNING",
                    subject_username="student-account",
                    details={"process_name": "blocked.exe"},
                    occurred_at=received_at,
                    received_at=received_at,
                )
            )
            db.add(
                ActivityAttribution(
                    source_type="SECURITY_EVENT",
                    source_event_id=event_id,
                    event_type="APP_VIOLATION",
                    device_id=a["device_a_id"],
                    lab_id=a["lab_a_id"],
                    attribution_status="UNSCHEDULED_LAB_ACTIVITY",
                    details={"process_name": "blocked.exe"},
                    occurred_at=received_at,
                    received_at=received_at,
                )
            )
        db.commit()
        assert delete_expired_security_events(db, now=now, retention_days=30) == 1
        assert db.query(SecurityEvent).filter_by(device_id=a["device_a_id"]).count() == 1
        assert db.query(ActivityAttribution).filter_by(source_event_id=expired_event_id).count() == 0
        assert db.query(ActivityAttribution).filter_by(source_event_id=recent_event_id).count() == 1


def test_security_event_retention_configuration_defaults_to_30_days(monkeypatch):
    monkeypatch.delenv("SMARTLAB_SECURITY_EVENT_RETENTION_DAYS", raising=False)
    assert configured_retention_days() == 30
    monkeypatch.setenv("SMARTLAB_SECURITY_EVENT_RETENTION_DAYS", "14")
    assert configured_retention_days() == 14
    monkeypatch.setenv("SMARTLAB_SECURITY_EVENT_RETENTION_DAYS", "0")
    with pytest.raises(ValueError, match="positive integer"):
        configured_retention_days()


def test_security_migration_upgrade_and_downgrade_on_disposable_sqlite(tmp_path, monkeypatch):
    repo_root = Path(__file__).resolve().parents[2]
    database_path = tmp_path / "security-migration.sqlite"
    database_url = f"sqlite:///{database_path.as_posix()}"
    monkeypatch.setenv("SMARTLAB_DATABASE_URL", database_url)
    config = Config(str(repo_root / "alembic.ini"))
    config.set_main_option("script_location", str(repo_root / "backend" / "alembic"))
    config.set_main_option("sqlalchemy.url", database_url)

    command.upgrade(config, "b7e34a9c1d20")
    engine = create_engine(database_url)
    try:
        before = inspect(engine)
        assert "restricted_applications" not in before.get_table_names()
        command.upgrade(config, "head")
        after = inspect(engine)
        assert {
            "restricted_applications",
            "security_events",
            "lab_schedule_contexts",
            "activity_attributions",
        }.issubset(
            after.get_table_names()
        )
        assert {
            "subject_name",
            "subject_ref",
            "batch_name",
            "batch_ref",
            "teacher_admin_id",
            "workstation_ids",
            "created_by",
        }.issubset({column["name"] for column in after.get_columns("lab_schedule_contexts")})
        assert "ix_activity_attributions_lab_occurred_at" in {
            index["name"] for index in after.get_indexes("activity_attributions")
        }
        assert "ix_security_events_lab_occurred_at" in {
            index["name"] for index in after.get_indexes("security_events")
        }
        command.downgrade(config, "b7e34a9c1d20")
        assert not {
            "restricted_applications",
            "security_events",
            "lab_schedule_contexts",
            "activity_attributions",
        }.intersection(
            inspect(engine).get_table_names()
        )
    finally:
        engine.dispose()
