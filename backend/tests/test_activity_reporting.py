import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import (
    ActivityAttribution,
    AdminLabAssignment,
    Alert,
    Device,
    Lab,
)
from backend.app.services.auth import AuthService
from backend.app.services.device_auth import issue_token_for_device

client = TestClient(app)
auth_service = AuthService()


@pytest.fixture
def activity_env():
    suffix = uuid.uuid4().hex[:8]
    lab_a_id, lab_b_id = f"ACT-LAB-A-{suffix}", f"ACT-LAB-B-{suffix}"
    device_a_id, device_b_id = f"ACT-PC-A-{suffix}", f"ACT-PC-B-{suffix}"
    device_foreign_id = f"ACT-PC-X-{suffix}"
    roles = (
        "SUPER_ADMIN",
        "LAB_ADMIN",
        "LAB_ASSISTANT",
        "SUBJECT_TEACHER",
        "FACULTY",
        "STUDENT",
    )
    with SessionLocal() as db:
        db.add_all(
            [
                Lab(lab_id=lab_a_id, name=lab_a_id),
                Lab(lab_id=lab_b_id, name=lab_b_id),
            ]
        )
        db.flush()
        devices = [
            Device(
                device_id=device_id,
                pc_number=device_id,
                device_name=device_id,
                lab_name=lab_id,
                lab_id=lab_id,
            )
            for device_id, lab_id in (
                (device_a_id, lab_a_id),
                (device_b_id, lab_a_id),
                (device_foreign_id, lab_b_id),
            )
        ]
        db.add_all(devices)
        db.flush()
        device_token_a, _ = issue_token_for_device(devices[0])
        device_token_b, _ = issue_token_for_device(devices[1])

        accounts = {
            role: auth_service.create_account(
                db,
                f"activity_{role.lower()}_{suffix}",
                f"ActivityPassword-{role}-123!",
                role,
            )
            for role in roles
        }
        teacher_two = auth_service.create_account(
            db,
            f"activity_teacher_two_{suffix}",
            "ActivityPassword-TeacherTwo-123!",
            "SUBJECT_TEACHER",
        )
        db.flush()
        for account in (
            accounts["LAB_ADMIN"],
            accounts["LAB_ASSISTANT"],
            accounts["SUBJECT_TEACHER"],
            accounts["FACULTY"],
            teacher_two,
        ):
            db.add(
                AdminLabAssignment(
                    assignment_id=str(uuid.uuid4()),
                    admin_id=account.admin_id,
                    lab_id=lab_a_id,
                    active=True,
                )
            )
        sessions = {
            role: auth_service.create_session(db, account, device_a_id)[1]
            for role, account in accounts.items()
        }
        teacher_two_token = auth_service.create_session(db, teacher_two, device_a_id)[1]
        db.commit()

    return {
        "lab_a_id": lab_a_id,
        "lab_b_id": lab_b_id,
        "device_a_id": device_a_id,
        "device_b_id": device_b_id,
        "device_foreign_id": device_foreign_id,
        "device_headers": {
            "device_a_id": {"X-Device-Token": device_token_a},
            "device_b_id": {"X-Device-Token": device_token_b},
        },
        "accounts": {
            **{role: account.admin_id for role, account in accounts.items()},
            "SUBJECT_TEACHER_TWO": teacher_two.admin_id,
        },
        "headers": {
            **{
                role: {"Authorization": f"Bearer {token}"}
                for role, token in sessions.items()
            },
            "SUBJECT_TEACHER_TWO": {"Authorization": f"Bearer {teacher_two_token}"},
        },
    }


def _schedule_payload(
    lab_id: str,
    teacher_admin_id: str,
    device_id: str,
    occurred_at: datetime,
    name: str = "Practical Session",
) -> dict[str, object]:
    local_date = occurred_at.astimezone().date()
    return {
        "lab_id": lab_id,
        "schedule_name": name,
        "schedule_date": local_date.isoformat(),
        "start_time": "00:00:00",
        "end_time": "23:59:59",
        "enabled": True,
        "subject_name": "Physics",
        "subject_ref": "PHY-101",
        "batch_name": "Batch A",
        "batch_ref": "BATCH-A",
        "teacher_admin_id": teacher_admin_id,
        "workstation_ids": [device_id],
    }


def _create_schedule(activity_env, *, teacher_key: str = "SUBJECT_TEACHER", device_key: str = "device_a_id"):
    occurred_at = datetime.now(timezone.utc)
    response = client.post(
        f"/api/v1/labs/{activity_env['lab_a_id']}/schedules",
        headers=activity_env["headers"]["LAB_ADMIN"],
        json=_schedule_payload(
            activity_env["lab_a_id"],
            activity_env["accounts"][teacher_key],
            activity_env[device_key],
            occurred_at,
        ),
    )
    assert response.status_code == 200, response.text
    return response.json(), occurred_at


def _post_application_session(
    activity_env,
    occurred_at: datetime,
    process_name: str = "python.exe",
    device_key: str = "device_a_id",
) -> str:
    event_id = str(uuid.uuid4())
    device_id = activity_env[device_key]
    response = client.post(
        "/api/v1/application-sessions",
        headers=activity_env["device_headers"][device_key],
        json={
            "event_id": event_id,
            "device_id": device_id,
            "process_name": process_name,
            "application_name": "Python",
            "started_at": occurred_at.timestamp(),
            "duration_seconds": 45,
        },
    )
    assert response.status_code == 202, response.text
    return event_id


def test_schedule_context_and_subject_teacher_scope(activity_env):
    a = activity_env
    schedule, occurred_at = _create_schedule(a)
    assert schedule["created_by"] == a["accounts"]["LAB_ADMIN"]
    assert schedule["subject_ref"] == "PHY-101"
    assert schedule["teacher_admin_id"] == a["accounts"]["SUBJECT_TEACHER"]
    assert schedule["workstation_ids"] == [a["device_a_id"]]

    other_schedule_response = client.post(
        f"/api/v1/labs/{a['lab_a_id']}/schedules",
        headers=a["headers"]["LAB_ADMIN"],
        json=_schedule_payload(
            a["lab_a_id"],
            a["accounts"]["SUBJECT_TEACHER_TWO"],
            a["device_b_id"],
            occurred_at,
            name="Other Teacher Session",
        ),
    )
    assert other_schedule_response.status_code == 200, other_schedule_response.text

    own_schedules = client.get(
        f"/api/v1/labs/{a['lab_a_id']}/schedules",
        headers=a["headers"]["SUBJECT_TEACHER"],
    )
    assert own_schedules.status_code == 200
    assert [row["schedule_id"] for row in own_schedules.json()] == [schedule["schedule_id"]]

    event_id = _post_application_session(a, occurred_at)
    with SessionLocal() as db:
        attribution = db.query(ActivityAttribution).filter_by(
            source_type="APPLICATION_SESSION",
            source_event_id=event_id,
        ).one()
        assert attribution.attribution_status == "SCHEDULED"
        assert attribution.schedule_id == schedule["schedule_id"]
        assert attribution.subject_ref == "PHY-101"
        assert attribution.batch_ref == "BATCH-A"

    teacher_report = client.get(
        "/api/v1/activity/reports",
        headers=a["headers"]["SUBJECT_TEACHER"],
        params={"schedule_id": schedule["schedule_id"]},
    )
    assert teacher_report.status_code == 200, teacher_report.text
    assert teacher_report.json()["items"][0]["event_id"] == event_id
    assert teacher_report.json()["items"][0]["subject_username"] is None

    denied_other_schedule = client.get(
        "/api/v1/activity/reports",
        headers=a["headers"]["SUBJECT_TEACHER"],
        params={"schedule_id": other_schedule_response.json()["schedule_id"]},
    )
    assert denied_other_schedule.status_code == 403


def test_unscheduled_activity_never_inherits_previous_schedule(activity_env):
    a = activity_env
    schedule, occurred_at = _create_schedule(a)
    scheduled_event_id = _post_application_session(a, occurred_at)
    unscheduled_at = occurred_at - timedelta(days=1)
    unscheduled_event_id = _post_application_session(a, unscheduled_at, "notes.exe")

    with SessionLocal() as db:
        scheduled = db.query(ActivityAttribution).filter_by(source_event_id=scheduled_event_id).one()
        unscheduled = db.query(ActivityAttribution).filter_by(source_event_id=unscheduled_event_id).one()
        assert scheduled.schedule_id == schedule["schedule_id"]
        assert unscheduled.attribution_status == "UNSCHEDULED_LAB_ACTIVITY"
        assert unscheduled.schedule_id is None
        assert unscheduled.subject_ref is None
        assert unscheduled.batch_ref is None

    filtered = client.get(
        "/api/v1/activity/reports",
        headers=a["headers"]["LAB_ADMIN"],
        params={"scheduled": "false", "event_type": "APPLICATION_SESSION"},
    )
    assert filtered.status_code == 200, filtered.text
    assert [item["event_id"] for item in filtered.json()["items"]] == [unscheduled_event_id]


def test_workstation_scope_and_assignment_role_support(activity_env):
    a = activity_env
    schedule, occurred_at = _create_schedule(a)
    other_device_event = _post_application_session(
        a,
        occurred_at,
        process_name="editor.exe",
        device_key="device_b_id",
    )
    with SessionLocal() as db:
        unscoped = db.query(ActivityAttribution).filter_by(source_event_id=other_device_event).one()
        assert unscoped.attribution_status == "UNSCHEDULED_LAB_ACTIVITY"
        assert unscoped.schedule_id is None

    with SessionLocal() as db:
        assistant = auth_service.create_account(
            db,
            f"activity_assistant_unassigned_{uuid.uuid4().hex[:6]}",
            "ActivityPassword-AssistantExtra-123!",
            "LAB_ASSISTANT",
        )
        db.commit()

    assigned = client.post(
        f"/api/v1/admin/{assistant.admin_id}/labs/{a['lab_a_id']}",
        headers=a["headers"]["SUPER_ADMIN"],
    )
    assert assigned.status_code == 200, assigned.text
    with SessionLocal() as db:
        assert db.query(AdminLabAssignment).filter_by(
            admin_id=assistant.admin_id,
            lab_id=a["lab_a_id"],
            active=True,
        ).count() == 1

    invalid_scope = client.post(
        f"/api/v1/labs/{a['lab_a_id']}/schedules",
        headers=a["headers"]["LAB_ADMIN"],
        json=_schedule_payload(
            a["lab_a_id"],
            a["accounts"]["SUBJECT_TEACHER"],
            a["device_foreign_id"],
            occurred_at,
            name="Invalid workstation scope",
        ),
    )
    assert invalid_scope.status_code == 422
    assert schedule["schedule_id"]

    foreign_report = client.get(
        "/api/v1/activity/reports",
        headers=a["headers"]["LAB_ASSISTANT"],
        params={"lab_id": a["lab_b_id"]},
    )
    assert foreign_report.status_code == 403


def test_security_activity_alert_correlation_and_username_redaction(activity_env):
    a = activity_env
    schedule, occurred_at = _create_schedule(a)
    policy_response = client.post(
        "/api/v1/security/restricted-applications",
        headers=a["headers"]["LAB_ADMIN"],
        json={
            "lab_id": a["lab_a_id"],
            "process_name": "restricted.exe",
            "display_name": "Restricted App",
            "category": "Testing",
            "enabled": True,
        },
    )
    assert policy_response.status_code == 201, policy_response.text

    event_id = str(uuid.uuid4())
    event_response = client.post(
        "/api/v1/security/events",
        headers=a["device_headers"]["device_a_id"],
        json={
            "event_id": event_id,
            "event_type": "APP_VIOLATION",
            "severity": "WARNING",
            "subject_username": "student-windows-user",
            "details": {
                "process_name": "restricted.exe",
                "policy_id": policy_response.json()["id"],
            },
            "occurred_at": occurred_at.isoformat(),
        },
    )
    assert event_response.status_code == 202, event_response.text
    alert_id = event_response.json()["alert_id"]

    with SessionLocal() as db:
        attribution = db.query(ActivityAttribution).filter_by(
            source_type="SECURITY_EVENT",
            source_event_id=event_id,
        ).one()
        assert attribution.schedule_id == schedule["schedule_id"]
        assert attribution.alert_id == alert_id
        assert db.get(Alert, alert_id) is not None

    for role in ("LAB_ASSISTANT", "SUBJECT_TEACHER", "FACULTY"):
        report = client.get(
            "/api/v1/activity/reports",
            headers=a["headers"][role],
            params={"event_type": "APP_VIOLATION"},
        )
        assert report.status_code == 200, report.text
        item = next(row for row in report.json()["items"] if row["event_id"] == event_id)
        assert item["subject_username"] is None
        assert item["alert_id"] == alert_id
        assert item["alert_title"] == "Restricted application detected"

    for role in ("LAB_ADMIN", "SUPER_ADMIN"):
        report = client.get(
            "/api/v1/activity/reports",
            headers=a["headers"][role],
            params={"event_type": "APP_VIOLATION"},
        )
        assert report.status_code == 200, report.text
        item = next(row for row in report.json()["items"] if row["event_id"] == event_id)
        assert item["subject_username"] == "student-windows-user"

    other_teacher = client.get(
        "/api/v1/activity/reports",
        headers=a["headers"]["SUBJECT_TEACHER_TWO"],
        params={"event_type": "APP_VIOLATION"},
    )
    assert other_teacher.status_code == 200
    assert event_id not in {row["event_id"] for row in other_teacher.json()["items"]}

    denied_student = client.get(
        "/api/v1/activity/reports",
        headers=a["headers"]["STUDENT"],
    )
    assert denied_student.status_code == 403
