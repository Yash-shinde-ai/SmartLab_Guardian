"""
Backend persistence tests for lab_schedules.

Verifies:
- Create persists after the database session closes.
- GET returns the persisted schedule.
- Update persists.
- Delete persists.
- Unauthenticated requests return 401.
- Unauthorized lab access returns 403.
- SUPER_ADMIN can access any lab's schedules.
"""
import uuid

import pytest

from backend.tests.test_api import request
from backend.app.core.database import SessionLocal
from backend.app.models.models import AdminAccount, AdminLabAssignment, Lab
from backend.app.services.auth import AuthService

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_lab(lab_id: str, name: str) -> None:
    """Ensure a lab row exists in the test database."""
    with SessionLocal() as db:
        if db.get(Lab, lab_id) is None:
            db.add(Lab(lab_id=lab_id, name=name, active=True))
            db.commit()


def _register_and_login(username: str, password: str, role: str, lab_id: str | None = None) -> str:
    """Register a device + admin account and return an access token."""
    device_id = f"PERSIST-PC-{uuid.uuid4().hex[:8]}"
    request("POST", "/api/v1/devices/register", json={
        "device_id": device_id,
        "pc_number": device_id,
        "device_name": "Persistence Test PC",
        "lab_name": "PERSIST-TEST-LAB",
    })
    with SessionLocal() as db:
        if db.query(AdminAccount).filter_by(username=username).first() is None:
            AuthService().create_account(db, username, password, role)
            db.commit()
        account = db.query(AdminAccount).filter_by(username=username).first()
        if lab_id:
            existing = db.query(AdminLabAssignment).filter_by(
                admin_id=account.admin_id, lab_id=lab_id
            ).first()
            if existing is None:
                db.add(AdminLabAssignment(
                    assignment_id=str(uuid.uuid4()),
                    admin_id=account.admin_id,
                    lab_id=lab_id,
                    active=True,
                ))
                db.commit()

    event_id = str(uuid.uuid4())
    request("POST", "/api/v1/admin/access-attempt", json={"event_id": event_id, "device_id": device_id})
    resp = request("POST", "/api/v1/auth/admin/login", json={
        "event_id": event_id,
        "device_id": device_id,
        "username": username,
        "password": password,
    })
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def _schedule_payload(lab_id: str, name: str = "Persistence Test Session") -> dict:
    return {
        "lab_id": lab_id,
        "schedule_name": name,
        "start_time": "08:00:00",
        "end_time": "10:00:00",
        "enabled": True,
    }


LAB_A = "PERSIST-LAB-A"
LAB_B = "PERSIST-LAB-B"


@pytest.fixture(scope="module", autouse=True)
def _prepare_labs():
    _make_lab(LAB_A, "Persistence Lab A")
    _make_lab(LAB_B, "Persistence Lab B")


# ---------------------------------------------------------------------------
# Module-level tokens (avoid class-scoped fixture deprecation warnings)
# ---------------------------------------------------------------------------

_admin_token: str | None = None
_super_token: str | None = None


def _get_admin_token() -> str:
    global _admin_token
    if _admin_token is None:
        _admin_token = _register_and_login(
            f"persist-admin-{uuid.uuid4().hex[:6]}",
            "persist-admin-password-secret-12345",
            "LAB_ADMIN",
            lab_id=LAB_A,
        )
    return _admin_token


def _get_super_token() -> str:
    global _super_token
    if _super_token is None:
        _super_token = _register_and_login(
            f"persist-super-{uuid.uuid4().hex[:6]}",
            "persist-super-password-secret-12345",
            "SUPER_ADMIN",
        )
    return _super_token


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_create_returns_persisted_id():
    """POST create should return a schedule with a real UUID, not a fake id."""
    headers = {"Authorization": f"Bearer {_get_admin_token()}"}
    resp = request("POST", f"/api/v1/labs/{LAB_A}/schedules", headers=headers,
                   json=_schedule_payload(LAB_A, "Create-Persist"))
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert "schedule_id" in data
    assert len(data["schedule_id"]) == 36  # standard UUID length
    assert data["schedule_name"] == "Create-Persist"


def test_create_persists_after_session_closes():
    """Schedule created in one request should be retrievable in a fresh session."""
    headers = {"Authorization": f"Bearer {_get_admin_token()}"}
    create_resp = request("POST", f"/api/v1/labs/{LAB_A}/schedules", headers=headers,
                          json=_schedule_payload(LAB_A, "DB-Persist-Check"))
    assert create_resp.status_code == 200
    created_id = create_resp.json()["schedule_id"]

    # Verify directly via SQLAlchemy in a new session (no HTTP layer)
    with SessionLocal() as db:
        from backend.app.models.models import LabSchedule
        row = db.get(LabSchedule, created_id)
        assert row is not None, "Schedule not found in database after creation"
        assert row.schedule_name == "DB-Persist-Check"


def test_get_returns_persisted_schedule():
    """GET schedules endpoint should include the schedule created above."""
    headers = {"Authorization": f"Bearer {_get_admin_token()}"}
    # create first
    create_resp = request("POST", f"/api/v1/labs/{LAB_A}/schedules", headers=headers,
                          json=_schedule_payload(LAB_A, "GET-Verify"))
    assert create_resp.status_code == 200
    created_id = create_resp.json()["schedule_id"]

    # list and find it
    list_resp = request("GET", f"/api/v1/labs/{LAB_A}/schedules", headers=headers)
    assert list_resp.status_code == 200
    ids = [s["schedule_id"] for s in list_resp.json()]
    assert created_id in ids, "Created schedule not returned by GET endpoint"


def test_update_persists():
    """PUT update should persist the new name through database session boundary."""
    headers = {"Authorization": f"Bearer {_get_admin_token()}"}
    create_resp = request("POST", f"/api/v1/labs/{LAB_A}/schedules", headers=headers,
                          json=_schedule_payload(LAB_A, "Before-Update"))
    assert create_resp.status_code == 200
    schedule_id = create_resp.json()["schedule_id"]

    updated_payload = _schedule_payload(LAB_A, "After-Update")
    up_resp = request("PUT", f"/api/v1/schedules/{schedule_id}", headers=headers, json=updated_payload)
    assert up_resp.status_code == 200
    assert up_resp.json()["schedule_name"] == "After-Update"

    # verify in new DB session
    with SessionLocal() as db:
        from backend.app.models.models import LabSchedule
        row = db.get(LabSchedule, schedule_id)
        assert row is not None
        assert row.schedule_name == "After-Update", "Update was not persisted to the database"


def test_delete_persists():
    """DELETE should remove the row from the database permanently."""
    headers = {"Authorization": f"Bearer {_get_admin_token()}"}
    create_resp = request("POST", f"/api/v1/labs/{LAB_A}/schedules", headers=headers,
                          json=_schedule_payload(LAB_A, "To-Be-Deleted"))
    assert create_resp.status_code == 200
    schedule_id = create_resp.json()["schedule_id"]

    del_resp = request("DELETE", f"/api/v1/schedules/{schedule_id}", headers=headers)
    assert del_resp.status_code == 200

    with SessionLocal() as db:
        from backend.app.models.models import LabSchedule
        row = db.get(LabSchedule, schedule_id)
        assert row is None, "Deleted schedule still found in the database"

    # also confirm GET no longer returns it
    list_resp = request("GET", f"/api/v1/labs/{LAB_A}/schedules", headers=headers)
    ids = [s["schedule_id"] for s in list_resp.json()]
    assert schedule_id not in ids, "Deleted schedule still appears in GET response"


def test_unauthenticated_get_returns_401():
    """GET without token should return 401."""
    resp = request("GET", f"/api/v1/labs/{LAB_A}/schedules")
    assert resp.status_code == 401


def test_unauthenticated_create_returns_401():
    """POST without token should return 401."""
    resp = request("POST", f"/api/v1/labs/{LAB_A}/schedules",
                   json=_schedule_payload(LAB_A))
    assert resp.status_code == 401


def test_unauthorized_lab_access_returns_403():
    """LAB_ADMIN for LAB_A must not create schedules in LAB_B."""
    headers = {"Authorization": f"Bearer {_get_admin_token()}"}
    resp = request("POST", f"/api/v1/labs/{LAB_B}/schedules", headers=headers,
                   json=_schedule_payload(LAB_B))
    assert resp.status_code == 403, f"Expected 403, got {resp.status_code}: {resp.text}"


def test_unauthorized_lab_get_returns_403():
    """LAB_ADMIN for LAB_A must not list LAB_B schedules."""
    headers = {"Authorization": f"Bearer {_get_admin_token()}"}
    resp = request("GET", f"/api/v1/labs/{LAB_B}/schedules", headers=headers)
    assert resp.status_code == 403


def test_super_admin_can_access_any_lab():
    """SUPER_ADMIN should be able to create and read schedules for any lab."""
    headers = {"Authorization": f"Bearer {_get_super_token()}"}
    for lab_id in (LAB_A, LAB_B):
        resp = request("GET", f"/api/v1/labs/{lab_id}/schedules", headers=headers)
        assert resp.status_code == 200, f"SUPER_ADMIN GET failed for {lab_id}: {resp.text}"

    create_resp = request("POST", f"/api/v1/labs/{LAB_B}/schedules", headers=headers,
                          json=_schedule_payload(LAB_B, "Super-Admin-Test"))
    assert create_resp.status_code == 200, create_resp.text
