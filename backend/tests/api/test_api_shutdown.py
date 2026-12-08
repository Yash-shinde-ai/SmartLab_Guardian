import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.core.database import SessionLocal
from backend.app.models.models import Device, Lab, ShutdownEvent
from datetime import datetime, timezone
import uuid

@pytest.fixture
def db():
    session = SessionLocal()
    yield session
    session.close()

@pytest.fixture
def client():
    return TestClient(app)

@pytest.fixture
def test_data(db):
    lab_id = f"LAB-{uuid.uuid4()}"
    device_id = f"PC-{uuid.uuid4()}"
    
    lab = Lab(lab_id=lab_id, name=lab_id)
    device = Device(device_id=device_id, pc_number="PC-1", device_name="PC-1", lab_name=lab_id, lab_id=lab_id)
    
    db.add(lab)
    db.add(device)
    db.commit()
    
    return {"lab_id": lab_id, "device_id": device_id}

# Assuming tests mock the require_session or similar auth, 
# for brevity here we'll just check if endpoints exist and return 401 if unauthorized
# or 422 if invalid, or we can mock auth.

def test_legacy_unauthenticated_shutdown_route_is_removed(client, test_data):
    payload = {
        "event_id": str(uuid.uuid4()), "device_id": test_data["device_id"],
        "candidate_at": datetime.now(timezone.utc).isoformat(), "status": "COMPLETED", "reason": "forged",
    }
    assert client.post("/api/v1/shutdown-events", json=payload).status_code in (404, 405)
    agent_route = client.post(f"/api/v1/agent/{test_data['device_id']}/shutdown", json=payload)
    assert agent_route.status_code == 401


def test_get_shutdown_status_unauthorized(client, test_data):
    # Without auth token, should return 401
    response = client.get(f"/api/v1/devices/{test_data['device_id']}/shutdown-status")
    assert response.status_code == 401


def test_cancel_shutdown_unauthorized(client, test_data):
    response = client.post(f"/api/v1/devices/{test_data['device_id']}/shutdown/cancel", json={"reason": "Test"})
    assert response.status_code == 401

def test_list_shutdown_events_unauthorized(client, test_data):
    response = client.get(f"/api/v1/devices/{test_data['device_id']}/shutdown-events")
    assert response.status_code == 401
