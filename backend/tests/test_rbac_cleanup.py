"""Tests for LAB_ASSISTANT, SUBJECT_TEACHER, and username redaction RBAC fixes."""
import json
from datetime import datetime, time, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import (
    AdminLabAssignment,
    LabSchedule,
    LabScheduleContext,
    WorkstationSecurityEvent,
)
from backend.app.services.auth import AuthService


def _setup_rbac_env(monkeypatch=None):
    suffix = uuid4().hex[:8]
    lab_a = f"RBAC-LAB-A-{suffix}"
    lab_b = f"RBAC-LAB-B-{suffix}"
    pc_a = f"RBAC-PC-A-{suffix}"
    pc_a2 = f"RBAC-PC-A2-{suffix}"
    pc_b = f"RBAC-PC-B-{suffix}"
    agent_token = "r" * 40
    if monkeypatch is not None:
        monkeypatch.setenv("SMARTLAB_AGENT_TOKENS", json.dumps({pc_a: agent_token, pc_a2: agent_token, pc_b: agent_token}))
    password = "RbacTestPassword123!"
    auth = AuthService()
    client = TestClient(app)
    for pc, lab in ((pc_a, lab_a), (pc_a2, lab_a), (pc_b, lab_b)):
        res = client.post(
            "/api/v1/devices/register",
            headers={"X-SmartLab-Agent-Token": agent_token},
            json={"device_id": pc, "pc_number": pc[-4:], "device_name": pc, "lab_name": lab},
        )
        assert res.status_code == 200, res.text

    tokens: dict[str, str] = {}
    accounts = {}
    with SessionLocal.begin() as db:
        for role_key, role in (
            ("LAB_ADMIN", "LAB_ADMIN"),
            ("LAB_ASSISTANT", "LAB_ASSISTANT"),
            ("SUBJECT_TEACHER", "SUBJECT_TEACHER"),
            ("SUBJECT_TEACHER_2", "SUBJECT_TEACHER"),
            ("FACULTY", "FACULTY"),
            ("OUTSIDER_ASSISTANT", "LAB_ASSISTANT"),
        ):
            acc = auth.create_account(db, f"rbac_{role_key.lower()}_{suffix}", password, role)
            accounts[role_key] = acc.admin_id
            if role_key != "OUTSIDER_ASSISTANT":
                db.add(
                    AdminLabAssignment(
                        assignment_id=str(uuid4()),
                        admin_id=acc.admin_id,
                        lab_id=lab_a,
                        active=True,
                    )
                )
            tokens[role_key] = auth.create_session(db, acc, pc_a)[1]

    headers = {k: {"Authorization": f"Bearer {tok}"} for k, tok in tokens.items()}
    return client, lab_a, lab_b, pc_a, pc_a2, pc_b, accounts, headers, {"X-SmartLab-Agent-Token": agent_token}


def test_lab_assistant_help_queue_and_redaction(monkeypatch):
    client, lab_a, _lab_b, pc_a, _pc_a2, pc_b, _accounts, headers, agent_headers = _setup_rbac_env(monkeypatch)

    created = client.post(
        f"/api/v1/agent/{pc_a}/help-requests",
        headers=agent_headers,
        json={"windows_user": "secret_student_01", "message": "Compiler blocked"},
    )
    assert created.status_code == 201
    req_id = created.json()["request_id"]

    # Assigned LAB_ASSISTANT sees the request in assigned lab with redacted windows_user.
    listed = client.get("/api/v1/admin/help-requests", headers=headers["LAB_ASSISTANT"])
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert listed.json()[0]["request_id"] == req_id
    assert listed.json()[0]["windows_user"] is None

    # Outsider LAB_ASSISTANT sees nothing and cannot mutate assigned-lab requests.
    assert client.get("/api/v1/admin/help-requests", headers=headers["OUTSIDER_ASSISTANT"]).json() == []
    assert (
        client.post(
            f"/api/v1/admin/help-requests/{req_id}/acknowledge",
            headers=headers["OUTSIDER_ASSISTANT"],
        ).status_code
        == 403
    )

    # Assigned LAB_ASSISTANT can acknowledge and resolve.
    acked = client.post(f"/api/v1/admin/help-requests/{req_id}/acknowledge", headers=headers["LAB_ASSISTANT"])
    assert acked.status_code == 200 and acked.json()["status"] == "ACKNOWLEDGED"
    assert acked.json()["windows_user"] is None

    resolved = client.post(f"/api/v1/admin/help-requests/{req_id}/resolve", headers=headers["LAB_ASSISTANT"])
    assert resolved.status_code == 200 and resolved.json()["status"] == "RESOLVED"

    # Foreign lab request is invisible and 403 on direct action.
    other = client.post(f"/api/v1/agent/{pc_b}/help-requests", headers=agent_headers, json={"windows_user": "other"})
    assert other.status_code == 201
    other_id = other.json()["request_id"]
    assert client.post(f"/api/v1/admin/help-requests/{other_id}/acknowledge", headers=headers["LAB_ASSISTANT"]).status_code == 403

    # Scoped lab listing & schedule read works for LAB_ASSISTANT.
    labs = client.get("/api/v1/labs", headers=headers["LAB_ASSISTANT"])
    assert labs.status_code == 200 and [l["lab_id"] for l in labs.json()] == [lab_a]
    assert client.get(f"/api/v1/labs/{lab_a}/schedules", headers=headers["LAB_ASSISTANT"]).status_code == 200


def test_subject_teacher_attendance_scope_and_workstation_filter(monkeypatch):
    client, lab_a, _lab_b, pc_a, pc_a2, _pc_b, accounts, headers, _agent_headers = _setup_rbac_env(monkeypatch)
    local = datetime.now().astimezone()
    start = (local - timedelta(minutes=20)).time().replace(microsecond=0)
    end = time(23, 59)
    if local.hour < 1:
        start = time(0, 0)

    sched_teacher1 = str(uuid4())
    sched_teacher2 = str(uuid4())
    with SessionLocal.begin() as db:
        db.add_all([
            LabSchedule(
                schedule_id=sched_teacher1,
                lab_id=lab_a,
                schedule_name="Teacher 1 Practical",
                schedule_date=local.date(),
                start_time=start,
                end_time=end,
                enabled=True,
            ),
            LabScheduleContext(
                schedule_id=sched_teacher1,
                subject_name="OS",
                subject_ref="CS-301",
                batch_name="Batch A",
                batch_ref="B-A",
                teacher_admin_id=accounts["SUBJECT_TEACHER"],
                workstation_ids=[pc_a],
                created_by=accounts["LAB_ADMIN"],
            ),
            LabSchedule(
                schedule_id=sched_teacher2,
                lab_id=lab_a,
                schedule_name="Teacher 2 Practical",
                schedule_date=local.date(),
                start_time=start,
                end_time=end,
                enabled=True,
            ),
            LabScheduleContext(
                schedule_id=sched_teacher2,
                subject_name="Networks",
                subject_ref="CS-302",
                batch_name="Batch B",
                batch_ref="B-B",
                teacher_admin_id=accounts["SUBJECT_TEACHER_2"],
                workstation_ids=[pc_a2],
                created_by=accounts["LAB_ADMIN"],
            ),
        ])
        now_utc = datetime.now(timezone.utc)
        db.add_all([
            WorkstationSecurityEvent(
                event_id=str(uuid4()),
                device_id=pc_a,
                kind="USER_LOGON",
                severity="INFO",
                detail="Signed in on PC-A",
                windows_user="student_on_pca",
                recorded_at=now_utc,
            ),
            WorkstationSecurityEvent(
                event_id=str(uuid4()),
                device_id=pc_a2,
                kind="USER_LOGON",
                severity="INFO",
                detail="Signed in on PC-A2",
                windows_user="student_on_pca2",
                recorded_at=now_utc,
            ),
        ])

    # SUBJECT_TEACHER sees their assigned labs and only their own schedule's attendance/roster.
    labs = client.get("/api/v1/labs", headers=headers["SUBJECT_TEACHER"])
    assert labs.status_code == 200 and [l["lab_id"] for l in labs.json()] == [lab_a]

    roster_res = client.put(
        f"/api/v1/schedules/{sched_teacher1}/roster",
        headers=headers["SUBJECT_TEACHER"],
        json={"entries": [{"windows_user": "student_on_pca", "display_name": "Student One"}]},
    )
    assert roster_res.status_code == 200

    att_res = client.get(f"/api/v1/attendance?schedule_id={sched_teacher1}", headers=headers["SUBJECT_TEACHER"])
    assert att_res.status_code == 200
    seen_users = {s["windows_user"] for s in att_res.json()["students"]}
    # Workstation-scoped schedule only attributes pc_a, excluding pc_a2 student_on_pca2.
    assert seen_users == {"student_on_pca"}

    assert client.get(f"/api/v1/attendance.csv?schedule_id={sched_teacher1}", headers=headers["SUBJECT_TEACHER"]).status_code == 200
    assert client.get(f"/api/v1/attendance?schedule_id={sched_teacher2}", headers=headers["SUBJECT_TEACHER"]).status_code == 403
    assert client.get(f"/api/v1/schedules/{sched_teacher2}/roster", headers=headers["SUBJECT_TEACHER"]).status_code == 403


def test_admin_security_events_redacts_usernames_for_faculty(monkeypatch):
    client, _lab_a, _lab_b, pc_a, _pc_a2, _pc_b, _accounts, headers, _agent_headers = _setup_rbac_env(monkeypatch)
    with SessionLocal.begin() as db:
        db.add(
            WorkstationSecurityEvent(
                event_id=str(uuid4()),
                device_id=pc_a,
                kind="RESTRICTED_APPLICATION",
                severity="WARNING",
                detail="Restricted app launched: steam.exe",
                windows_user="hidden_student_xyz",
                subject="steam.exe",
                action_taken="NONE",
                recorded_at=datetime.now(timezone.utc),
            )
        )

    admin_res = client.get("/api/v1/admin/security-events", headers=headers["LAB_ADMIN"]).json()
    assert admin_res["items"][0]["windows_user"] == "hidden_student_xyz"

    faculty_res = client.get("/api/v1/admin/security-events", headers=headers["FACULTY"]).json()
    assert faculty_res["items"][0]["windows_user"] is None

    # Searching by student username does not leak via q filter for non-admin FACULTY.
    faculty_probe = client.get(
        "/api/v1/admin/security-events",
        headers=headers["FACULTY"],
        params={"q": "hidden_student_xyz"},
    ).json()
    assert faculty_probe["items"] == []
