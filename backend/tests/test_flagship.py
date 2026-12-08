"""Command Center + Exam Mode, Raise Hand, Smart Attendance, webcam vision and enrollment."""
import json
from datetime import datetime, time, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.models import AdminLabAssignment, LabSchedule
from backend.app.services.auth import AuthService

PASSWORD = "flagship test password"
AGENT = "f" * 40


@pytest.fixture
def lab(monkeypatch):
    prefix = uuid4().hex[:8]
    lab_id, other_lab = f"{prefix}-lab", f"{prefix}-other"
    pcs = [f"{prefix}-pc{i}" for i in range(3)]
    monkeypatch.setenv("SMARTLAB_AGENT_TOKENS", json.dumps({pc: AGENT for pc in pcs}))
    client = TestClient(app)
    for pc, lab_name in ((pcs[0], lab_id), (pcs[1], lab_id), (pcs[2], other_lab)):
        assert client.post("/api/v1/devices/register", headers={"X-SmartLab-Agent-Token": AGENT}, json={
            "device_id": pc, "pc_number": pc[-3:], "device_name": pc, "lab_name": lab_name}).status_code == 200
    with SessionLocal.begin() as db:
        auth = AuthService()
        for name, role in (("admin", "LAB_ADMIN"), ("faculty", "FACULTY"), ("outsider", "LAB_ADMIN")):
            account = auth.create_account(db, f"{prefix}-{name}", PASSWORD, role)
            if name != "outsider":
                db.add(AdminLabAssignment(assignment_id=str(uuid4()), admin_id=account.admin_id, lab_id=lab_id, active=True))

    def login(name):
        token = client.post("/api/v1/auth/browser/login", json={"username": f"{prefix}-{name}", "password": PASSWORD}).json()["access_token"]
        return {"Authorization": f"Bearer {token}"}

    return client, lab_id, pcs, login("admin"), login("faculty"), login("outsider")


AGENT_HEADERS = {"X-SmartLab-Agent-Token": AGENT}


def test_commands_are_delivered_once_and_reported(lab):
    client, lab_id, pcs, admin, faculty, outsider = lab
    assert client.post("/api/v1/admin/commands", headers=faculty, json={"kind": "MESSAGE", "lab_id": lab_id}).status_code == 422
    assert client.post("/api/v1/admin/commands", headers=outsider,
                       json={"kind": "LOCK_SCREEN", "lab_id": lab_id}).status_code == 403
    assert client.post("/api/v1/admin/commands", headers=faculty,
                       json={"kind": "LOCK_SCREEN", "device_ids": [pcs[2]]}).status_code == 403
    sent = client.post("/api/v1/admin/commands", headers=faculty,
                       json={"kind": "MESSAGE", "lab_id": lab_id, "message": "Save your work, class ends in 5 minutes"})
    assert sent.status_code == 201 and sent.json()["targets"] == 2

    commands = client.get(f"/api/v1/agent/{pcs[0]}/control", headers=AGENT_HEADERS).json()["commands"]
    assert [c["kind"] for c in commands] == ["MESSAGE"] and commands[0]["message"].startswith("Save your work")
    command_id = commands[0]["command_id"]
    result = client.post(f"/api/v1/agent/{pcs[0]}/commands/{command_id}/result", headers=AGENT_HEADERS,
                         json={"status": "COMPLETED", "result": "Shown to student"})
    assert result.status_code == 202
    assert client.get(f"/api/v1/agent/{pcs[0]}/control", headers=AGENT_HEADERS).json()["commands"] == []
    # Another PC cannot report on this PC's command.
    assert client.post(f"/api/v1/agent/{pcs[1]}/commands/{command_id}/result", headers=AGENT_HEADERS,
                       json={"status": "FAILED"}).status_code == 404

    batch = client.get("/api/v1/admin/commands", headers=admin).json()[0]
    assert batch["total"] == 2 and batch["counts"] == {"COMPLETED": 1, "PENDING": 1}
    assert client.get("/api/v1/admin/commands", headers=outsider).json() == []


def test_exam_mode_blocks_shutdown_and_escalates(lab):
    client, lab_id, pcs, admin, faculty, outsider = lab
    path = f"/api/v1/admin/labs/{lab_id}/exam-mode"
    assert client.post(path, headers=faculty, json={"enabled": True}).status_code == 403
    assert client.post(path, headers=outsider, json={"enabled": True}).status_code == 403
    started = client.post(path, headers=admin, json={
        "enabled": True, "restricted_applications": ["ChatGPT.exe"], "restricted_domains": ["https://chat.openai.com"]})
    assert started.status_code == 200 and started.json()["exam_mode"] is True

    control = client.get(f"/api/v1/agent/{pcs[0]}/control", headers=AGENT_HEADERS).json()
    assert control["exam_mode"] is True and control["schedule_active"] is True
    assert control["restrictions"] == {"applications": ["chatgpt.exe"], "domains": ["chat.openai.com"],
                                       "enforce": True, "exam_mode": True}
    other = client.get(f"/api/v1/agent/{pcs[2]}/control", headers=AGENT_HEADERS).json()
    assert other["exam_mode"] is False and other["restrictions"]["applications"] == []

    event = {"event_id": str(uuid4()), "kind": "RESTRICTED_APPLICATION", "process_name": "chatgpt.exe",
             "recorded_at": datetime.now(timezone.utc).isoformat()}
    assert client.post(f"/api/v1/agent/{pcs[0]}/security-events", headers=AGENT_HEADERS, json=event).status_code == 202
    alert = client.get("/api/v1/admin/security-events?kind=RESTRICTED_APPLICATION", headers=admin).json()["items"][0]
    assert alert["severity"] == "HIGH" and alert["detail"].startswith("During exam")
    assert any(lab["exam_mode"] for lab in client.get("/api/v1/admin/overview", headers=admin).json()["labs"])

    stopped = client.post(path, headers=admin, json={"enabled": False}).json()
    assert stopped["exam_mode"] is False and stopped["restricted_applications"] == []
    assert client.get(f"/api/v1/agent/{pcs[0]}/control", headers=AGENT_HEADERS).json()["exam_mode"] is False


def test_raise_hand_queue(lab):
    client, lab_id, pcs, admin, faculty, outsider = lab
    path = f"/api/v1/agent/{pcs[0]}/help-requests"
    first = client.post(path, headers=AGENT_HEADERS, json={"windows_user": "student1", "message": "Compiler error"}).json()
    again = client.post(path, headers=AGENT_HEADERS, json={"message": "second"}).json()
    assert first["status"] == "OPEN" and first["position"] == 1 and again["request_id"] == first["request_id"]
    client.post(f"/api/v1/agent/{pcs[1]}/help-requests", headers=AGENT_HEADERS, json={})
    assert client.get(f"/api/v1/agent/{pcs[1]}/help-requests/current", headers=AGENT_HEADERS).json()["position"] == 2

    queue = client.get("/api/v1/admin/overview", headers=faculty).json()["help_queue"]
    assert [item["device_id"] for item in queue] == [pcs[0], pcs[1]]
    assert client.get("/api/v1/admin/help-requests", headers=outsider).json() == []
    rid = first["request_id"]
    assert client.post(f"/api/v1/admin/help-requests/{rid}/acknowledge", headers=outsider).status_code == 403
    assert client.post(f"/api/v1/admin/help-requests/{rid}/acknowledge", headers=faculty).json()["status"] == "ACKNOWLEDGED"
    assert client.get(path + "/current", headers=AGENT_HEADERS).json()["status"] == "ACKNOWLEDGED"
    assert client.post(f"/api/v1/admin/help-requests/{rid}/resolve", headers=faculty).json()["status"] == "RESOLVED"
    assert client.get(path + "/current", headers=AGENT_HEADERS).json() == {"status": "NONE"}
    assert client.delete(f"/api/v1/agent/{pcs[1]}/help-requests/current", headers=AGENT_HEADERS).json() == {"status": "NONE"}
    assert client.get("/api/v1/admin/help-requests", headers=faculty).json() == []
    history = client.get("/api/v1/admin/help-requests?status=all", headers=faculty).json()
    assert {item["status"] for item in history} == {"RESOLVED", "CANCELLED"}


def test_smart_attendance(lab):
    client, lab_id, pcs, admin, faculty, outsider = lab
    local = datetime.now().astimezone()
    if local.hour < 1:
        pytest.skip("Class window would cross midnight")
    start = local - timedelta(minutes=30)
    schedule_id = str(uuid4())
    with SessionLocal.begin() as db:
        db.add(LabSchedule(schedule_id=schedule_id, lab_id=lab_id, schedule_name="Data Structures", schedule_date=local.date(),
                           start_time=start.time().replace(microsecond=0), end_time=time(23, 59), enabled=True))
    roster = client.put(f"/api/v1/schedules/{schedule_id}/roster", headers=faculty, json={"entries": [
        {"windows_user": "LAB\\Student1", "display_name": "Asha"}, {"windows_user": "student2"},
        {"windows_user": "student4", "display_name": "Ravi"}, {"windows_user": "STUDENT1"}]})
    assert roster.status_code == 200 and [r["windows_user"] for r in roster.json()] == ["student1", "student2", "student4"]
    assert client.get(f"/api/v1/schedules/{schedule_id}/roster", headers=outsider).status_code == 403

    def sign(pc, user, kind, at):
        assert client.post(f"/api/v1/agent/{pc}/security-events", headers=AGENT_HEADERS, json={
            "event_id": str(uuid4()), "kind": kind, "windows_user": user,
            "recorded_at": at.astimezone(timezone.utc).isoformat()}).status_code == 202

    sign(pcs[0], "LAB\\student1", "USER_LOGON", start - timedelta(minutes=5))
    sign(pcs[1], "student2", "USER_LOGON", start + timedelta(minutes=20))
    sign(pcs[1], "visitor", "USER_LOGON", start - timedelta(hours=2))
    sign(pcs[1], "visitor", "USER_LOGOFF", start - timedelta(hours=1))  # left before class: not counted
    sign(pcs[0], "guest9", "USER_LOGON", start + timedelta(minutes=2))
    sign(pcs[2], "student4", "USER_LOGON", start)  # other lab's PC does not count

    report = client.get(f"/api/v1/attendance?schedule_id={schedule_id}", headers=faculty).json()
    status = {s["windows_user"]: s["status"] for s in report["students"]}
    assert status == {"student1": "PRESENT", "student2": "LATE", "student4": "ABSENT", "guest9": "UNEXPECTED"}
    assert report["counts"] == {"PRESENT": 1, "LATE": 1, "ABSENT": 1, "UNEXPECTED": 1}
    seat = next(s for s in report["students"] if s["windows_user"] == "student1")["seat"]
    assert seat == pcs[0][-3:]

    csv = client.get(f"/api/v1/attendance.csv?schedule_id={schedule_id}", headers=faculty)
    assert csv.headers["content-type"].startswith("text/csv") and "student2,,LATE" in csv.text
    wrong_day = (local.date() + timedelta(days=1)).isoformat()
    assert client.get(f"/api/v1/attendance?schedule_id={schedule_id}&date={wrong_day}", headers=faculty).status_code == 409
    # Deleting the class removes its roster too.
    assert client.delete(f"/api/v1/schedules/{schedule_id}", headers=admin).status_code == 200


def test_vision_signals_and_exam_alerts(lab, monkeypatch):
    client, lab_id, pcs, admin, faculty, outsider = lab
    monkeypatch.setenv("SMARTLAB_EXAM_ABSENCE_SECONDS", "30")
    path = f"/api/v1/agent/{pcs[0]}/vision"

    def observe(**values):
        return client.post(path, headers=AGENT_HEADERS, json={
            "observed_at": datetime.now(timezone.utc).isoformat(), "camera_status": "ACTIVE", **values})

    assert observe(person_present=True, people_count=1).status_code == 409  # off by default
    assert client.post(f"/api/v1/admin/labs/{lab_id}/vision", headers=faculty, json={"enabled": True}).status_code == 403
    assert client.post(f"/api/v1/admin/labs/{lab_id}/vision", headers=admin, json={"enabled": True}).json()["vision_enabled"]
    assert client.get(f"/api/v1/agent/{pcs[0]}/control", headers=AGENT_HEADERS).json()["vision"]["enabled"] is True

    assert observe(person_present=True, people_count=1, confidence=0.93, model="test-model").status_code == 202
    seat = next(d for d in client.get("/api/v1/admin/vision", headers=faculty).json()["devices"] if d["device_id"] == pcs[0])
    assert seat["vision"]["person_present"] is True and seat["vision"]["camera_status"] == "ACTIVE"

    client.post(f"/api/v1/admin/labs/{lab_id}/exam-mode", headers=admin, json={"enabled": True})
    observe(person_present=True, people_count=2)
    observe(person_present=True, people_count=3)  # still crowded: no duplicate alert
    client.post(path, headers=AGENT_HEADERS, json={"observed_at": datetime.now(timezone.utc).isoformat(), "camera_status": "BLOCKED"})
    events = client.get("/api/v1/admin/security-events", headers=admin).json()["items"]
    kinds = [e["kind"] for e in events]
    assert kinds.count("MULTIPLE_PEOPLE") == 1 and "CAMERA_BLOCKED" in kinds
    assert all(e["severity"] == "HIGH" for e in events if e["kind"] in {"MULTIPLE_PEOPLE", "CAMERA_BLOCKED"})

    # Seat empty long enough during the exam -> one alert.
    client.post(path, headers=AGENT_HEADERS, json={
        "observed_at": (datetime.now(timezone.utc) - timedelta(seconds=40)).isoformat(),
        "camera_status": "ACTIVE", "person_present": False, "people_count": 0})
    observe(person_present=False, people_count=0)
    observe(person_present=False, people_count=0)
    kinds = [e["kind"] for e in client.get("/api/v1/admin/security-events", headers=admin).json()["items"]]
    assert kinds.count("SEAT_EMPTY") == 1

    client.post(f"/api/v1/admin/labs/{lab_id}/vision", headers=admin, json={"enabled": False})
    seat = next(d for d in client.get("/api/v1/admin/vision", headers=admin).json()["devices"] if d["device_id"] == pcs[0])
    assert seat["vision"] is None


def test_enrollment_rotation_and_decommission(lab, monkeypatch):
    client, lab_id, pcs, admin, faculty, outsider = lab
    body = {"device_id": "NEW-PC-01", "pc_number": "21", "device_name": "Lab PC 21", "lab_id": lab_id}
    assert client.post("/api/v1/admin/devices/enroll", headers=faculty, json=body).status_code == 403
    assert client.post("/api/v1/admin/devices/enroll", headers=outsider, json=body).status_code == 403
    assert client.post("/api/v1/admin/devices/enroll", headers=admin, json={**body, "device_id": "bad id"}).status_code == 422
    enrolled = client.post("/api/v1/admin/devices/enroll", headers=admin, json=body)
    assert enrolled.status_code == 201
    token = enrolled.json()["token"]
    assert enrolled.json()["agent_config"]["SMARTLAB_AGENT_TOKEN"] == token
    assert client.post("/api/v1/admin/devices/enroll", headers=admin, json=body).status_code == 409
    seat_clash = {**body, "device_id": "NEW-PC-02"}
    assert client.post("/api/v1/admin/devices/enroll", headers=admin, json=seat_clash).status_code == 409

    # The enrolled credential works even though it is not in SMARTLAB_AGENT_TOKENS, and the lab cannot be changed.
    register = {"device_id": "NEW-PC-01", "pc_number": "99", "device_name": "x", "lab_name": "elsewhere", "agent_version": "1.2.0"}
    assert client.post("/api/v1/devices/register", headers={"X-SmartLab-Agent-Token": AGENT}, json=register).status_code == 401
    registered = client.post("/api/v1/devices/register", headers={"X-SmartLab-Agent-Token": token}, json=register).json()
    assert registered["lab_id"] == lab_id and registered["pc_number"] == "21"
    listed = {d["device_id"]: d for d in client.get("/api/v1/admin/devices", headers=admin).json()}
    assert listed["NEW-PC-01"]["enrolled"] and listed["NEW-PC-01"]["agent_version"] == "1.2.0"

    rotated = client.post("/api/v1/admin/devices/NEW-PC-01/rotate-token", headers=admin).json()["token"]
    assert client.get("/api/v1/agent/NEW-PC-01/control", headers={"X-SmartLab-Agent-Token": token}).status_code == 401
    assert client.get("/api/v1/agent/NEW-PC-01/control", headers={"X-SmartLab-Agent-Token": rotated}).status_code == 200
    assert client.post("/api/v1/admin/devices/NEW-PC-01/decommission", headers=admin).json()["decommissioned_at"]
    assert client.get("/api/v1/agent/NEW-PC-01/control", headers={"X-SmartLab-Agent-Token": rotated}).status_code == 401
    assert client.post("/api/v1/devices/register", headers={"X-SmartLab-Agent-Token": rotated}, json=register).status_code == 403
    assert "NEW-PC-01" not in {d["device_id"] for d in client.get("/api/v1/admin/overview", headers=admin).json()["devices"]}
