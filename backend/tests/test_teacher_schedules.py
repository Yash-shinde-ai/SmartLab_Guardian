import uuid

from fastapi.testclient import TestClient

from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import (
    AdminLabAssignment,
    AuthorizationAuditEvent,
    Device,
    Lab,
    LabSchedule,
    LabScheduleContext,
)
from backend.app.services.auth import AuthService

client = TestClient(app)
auth_service = AuthService()


def _setup_teacher_schedule_env():
    suffix = uuid.uuid4().hex[:8]
    lab_a = f"TCH-LAB-A-{suffix}"
    lab_b = f"TCH-LAB-B-{suffix}"
    dev_a = f"TCH-PC-A-{suffix}"
    dev_a_decomm = f"TCH-PC-DEAD-{suffix}"
    dev_b = f"TCH-PC-B-{suffix}"

    with SessionLocal() as db:
        db.add_all([Lab(lab_id=lab_a, name=f"Teacher Lab A {suffix}"), Lab(lab_id=lab_b, name=f"Teacher Lab B {suffix}")])
        db.flush()
        db.add_all([
            Device(device_id=dev_a, pc_number="01", device_name="PC A1", lab_id=lab_a, lab_name=lab_a),
            Device(
                device_id=dev_a_decomm,
                pc_number="02",
                device_name="PC Dead",
                lab_id=lab_a,
                lab_name=lab_a,
            ),
            Device(device_id=dev_b, pc_number="01", device_name="PC B1", lab_id=lab_b, lab_name=lab_b),
        ])
        from datetime import datetime, timezone
        db.flush()
        db.get(Device, dev_a_decomm).decommissioned_at = datetime.now(timezone.utc)

        super_admin = auth_service.create_account(db, f"tch_super_{suffix}", "StrongPass-123!", "SUPER_ADMIN")
        lab_admin_a = auth_service.create_account(db, f"tch_labadmin_{suffix}", "StrongPass-123!", "LAB_ADMIN")
        teacher_1 = auth_service.create_account(db, f"tch_one_{suffix}", "StrongPass-123!", "SUBJECT_TEACHER")
        teacher_2 = auth_service.create_account(db, f"tch_two_{suffix}", "StrongPass-123!", "SUBJECT_TEACHER")
        teacher_disabled = auth_service.create_account(db, f"tch_off_{suffix}", "StrongPass-123!", "SUBJECT_TEACHER")
        teacher_disabled.enabled = False
        faculty = auth_service.create_account(db, f"tch_fac_{suffix}", "StrongPass-123!", "FACULTY")
        assistant = auth_service.create_account(db, f"tch_asst_{suffix}", "StrongPass-123!", "LAB_ASSISTANT")
        student = auth_service.create_account(db, f"tch_stu_{suffix}", "StrongPass-123!", "STUDENT")
        db.flush()

        for account in (lab_admin_a, teacher_1, teacher_2, teacher_disabled, faculty, assistant):
            db.add(
                AdminLabAssignment(
                    assignment_id=str(uuid.uuid4()),
                    admin_id=account.admin_id,
                    lab_id=lab_a,
                    active=True,
                )
            )
        # Also assign teacher_2 to lab_b to verify cross-lab scoping
        db.add(
            AdminLabAssignment(
                assignment_id=str(uuid.uuid4()),
                admin_id=teacher_2.admin_id,
                lab_id=lab_b,
                active=True,
            )
        )

        accounts = {
            "SUPER_ADMIN": super_admin,
            "LAB_ADMIN": lab_admin_a,
            "TEACHER_1": teacher_1,
            "TEACHER_2": teacher_2,
            "FACULTY": faculty,
            "LAB_ASSISTANT": assistant,
            "STUDENT": student,
        }
        headers = {}
        for key, account in accounts.items():
            _, raw_token = auth_service.create_session(db, account, "WEB_DASHBOARD")
            headers[key] = {"Authorization": f"Bearer {raw_token}"}
        db.commit()

    return {
        "lab_a": lab_a,
        "lab_b": lab_b,
        "dev_a": dev_a,
        "dev_a_decomm": dev_a_decomm,
        "dev_b": dev_b,
        "accounts": {k: v.admin_id for k, v in accounts.items()},
        "usernames": {k: v.username for k, v in accounts.items()},
        "headers": headers,
    }


def test_teacher_lookup_and_devices_scoping():
    env = _setup_teacher_schedule_env()

    # LAB_ADMIN sees enabled assigned Subject Teachers in lab_a (excludes disabled teacher)
    res_admin = client.get(
        f"/api/v1/schedules/teachers?lab_id={env['lab_a']}",
        headers=env["headers"]["LAB_ADMIN"],
    )
    assert res_admin.status_code == 200, res_admin.text
    ids = {row["admin_id"] for row in res_admin.json()}
    assert ids == {env["accounts"]["TEACHER_1"], env["accounts"]["TEACHER_2"]}
    assert all(env["lab_a"] in row["lab_ids"] for row in res_admin.json())

    # LAB_ADMIN cannot look up teachers for unassigned lab_b
    assert (
        client.get(
            f"/api/v1/schedules/teachers?lab_id={env['lab_b']}",
            headers=env["headers"]["LAB_ADMIN"],
        ).status_code
        == 403
    )

    # SUBJECT_TEACHER receives only themselves in assigned lab and 403 in unassigned lab
    res_t1 = client.get(
        f"/api/v1/schedules/teachers?lab_id={env['lab_a']}",
        headers=env["headers"]["TEACHER_1"],
    )
    assert res_t1.status_code == 200
    assert [row["admin_id"] for row in res_t1.json()] == [env["accounts"]["TEACHER_1"]]
    assert (
        client.get(
            f"/api/v1/schedules/teachers?lab_id={env['lab_b']}",
            headers=env["headers"]["TEACHER_1"],
        ).status_code
        == 403
    )

    # SUBJECT_TEACHER and LAB_ASSISTANT can list active devices only in assigned labs
    dev_t1 = client.get("/api/v1/devices", headers=env["headers"]["TEACHER_1"])
    assert dev_t1.status_code == 200
    dev_ids = {d["device_id"] for d in dev_t1.json()}
    assert env["dev_a"] in dev_ids
    assert env["dev_a_decomm"] not in dev_ids
    assert env["dev_b"] not in dev_ids

    assert client.get("/api/v1/devices", headers=env["headers"]["LAB_ASSISTANT"]).status_code == 200
    assert client.get("/api/v1/devices", headers=env["headers"]["STUDENT"]).status_code == 403


def test_subject_teacher_crud_own_schedules_and_cross_owner_isolation():
    env = _setup_teacher_schedule_env()

    base_payload = {
        "lab_id": env["lab_a"],
        "schedule_name": "Networks Lab Batch 1",
        "description": "TCP/UDP sockets",
        "weekday": 1,
        "schedule_date": None,
        "start_time": "10:00:00",
        "end_time": "12:00:00",
        "enabled": True,
        "subject_name": "Computer Networks",
        "subject_ref": "CS-302",
        "batch_name": "CSE B1",
        "batch_ref": "B1",
        "workstation_ids": [env["dev_a"]],
    }

    # Creating inside unassigned lab fails 403
    assert (
        client.post(
            f"/api/v1/labs/{env['lab_b']}/schedules",
            headers=env["headers"]["TEACHER_1"],
            json={**base_payload, "lab_id": env["lab_b"], "workstation_ids": [env["dev_b"]]},
        ).status_code
        == 403
    )

    # Creating schedule assigned to another teacher fails 403
    assert (
        client.post(
            f"/api/v1/labs/{env['lab_a']}/schedules",
            headers=env["headers"]["TEACHER_1"],
            json={**base_payload, "teacher_admin_id": env["accounts"]["TEACHER_2"]},
        ).status_code
        == 403
    )

    # Rejects cross-lab or decommissioned workstations with 422
    assert (
        client.post(
            f"/api/v1/labs/{env['lab_a']}/schedules",
            headers=env["headers"]["TEACHER_1"],
            json={**base_payload, "workstation_ids": [env["dev_b"]]},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/labs/{env['lab_a']}/schedules",
            headers=env["headers"]["TEACHER_1"],
            json={**base_payload, "workstation_ids": [env["dev_a_decomm"]]},
        ).status_code
        == 422
    )

    # Valid SUBJECT_TEACHER schedule creation (teacher_admin_id omitted -> bound to caller)
    created = client.post(
        f"/api/v1/labs/{env['lab_a']}/schedules",
        headers=env["headers"]["TEACHER_1"],
        json=base_payload,
    )
    assert created.status_code == 200, created.text
    created_json = created.json()
    sched_id = created_json["schedule_id"]
    assert created_json["teacher_admin_id"] == env["accounts"]["TEACHER_1"]
    assert created_json["teacher_name"] == env["usernames"]["TEACHER_1"]

    # Non-managing roles still denied write actions
    for forbidden_role in ("FACULTY", "LAB_ASSISTANT", "STUDENT"):
        assert (
            client.post(
                f"/api/v1/labs/{env['lab_a']}/schedules",
                headers=env["headers"][forbidden_role],
                json=base_payload,
            ).status_code
            == 403
        )
        assert (
            client.put(
                f"/api/v1/schedules/{sched_id}",
                headers=env["headers"][forbidden_role],
                json=base_payload,
            ).status_code
            == 403
        )
        assert (
            client.delete(
                f"/api/v1/schedules/{sched_id}",
                headers=env["headers"][forbidden_role],
            ).status_code
            == 403
        )

    # Another teacher in the SAME lab cannot see, modify, or delete teacher_1's schedule
    t2_list = client.get(f"/api/v1/labs/{env['lab_a']}/schedules", headers=env["headers"]["TEACHER_2"])
    assert t2_list.status_code == 200
    assert all(row["schedule_id"] != sched_id for row in t2_list.json())

    assert (
        client.put(
            f"/api/v1/schedules/{sched_id}",
            headers=env["headers"]["TEACHER_2"],
            json=base_payload,
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/v1/schedules/{sched_id}",
            headers=env["headers"]["TEACHER_2"],
        ).status_code
        == 403
    )

    # teacher_1 cannot reassign own schedule to teacher_2
    assert (
        client.put(
            f"/api/v1/schedules/{sched_id}",
            headers=env["headers"]["TEACHER_1"],
            json={**base_payload, "teacher_admin_id": env["accounts"]["TEACHER_2"]},
        ).status_code
        == 403
    )

    # teacher_1 CAN edit their own schedule
    updated = client.put(
        f"/api/v1/schedules/{sched_id}",
        headers=env["headers"]["TEACHER_1"],
        json={**base_payload, "schedule_name": "Networks Lab Batch 1 Revised", "enabled": False},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["schedule_name"] == "Networks Lab Batch 1 Revised"
    assert updated.json()["enabled"] is False
    assert updated.json()["teacher_admin_id"] == env["accounts"]["TEACHER_1"]

    # LAB_ADMIN creates schedule for teacher_2 and verifies SUPER_ADMIN/LAB_ADMIN retain full management
    admin_sched = client.post(
        f"/api/v1/labs/{env['lab_a']}/schedules",
        headers=env["headers"]["LAB_ADMIN"],
        json={**base_payload, "schedule_name": "Admin Assigned", "teacher_admin_id": env["accounts"]["TEACHER_2"]},
    )
    assert admin_sched.status_code == 200
    admin_sched_id = admin_sched.json()["schedule_id"]
    assert admin_sched.json()["teacher_name"] == env["usernames"]["TEACHER_2"]

    # teacher_1 CAN delete own schedule, cannot delete admin_sched
    assert (
        client.delete(f"/api/v1/schedules/{admin_sched_id}", headers=env["headers"]["TEACHER_1"]).status_code
        == 403
    )
    deleted = client.delete(f"/api/v1/schedules/{sched_id}", headers=env["headers"]["TEACHER_1"])
    assert deleted.status_code == 200

    with SessionLocal() as db:
        assert db.get(LabSchedule, sched_id) is None
        assert db.get(LabScheduleContext, sched_id) is None
        audits = (
            db.query(AuthorizationAuditEvent)
            .filter_by(resource_type="SCHEDULE", resource_id=sched_id, admin_id=env["accounts"]["TEACHER_1"])
            .all()
        )
        assert len(audits) >= 3
