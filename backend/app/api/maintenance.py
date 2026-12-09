from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..core.database import get_db as _core_get_db
from ..models.models import MaintenanceRecord
from ..schemas.maintenance import (
    MaintenanceOverviewRecordResponse,
    MaintenanceRecordCreate,
    MaintenanceRecordResponse,
    MaintenanceRecordUpdate,
)
from ..services.maintenance import MaintenanceService
from .auth import require_lab_access, require_roles

router = APIRouter(prefix="/api/v1")
maintenance_service = MaintenanceService()


def get_db():
    yield from _core_get_db()


def authorized_device(device_id: str, db: Session, session):
    device = maintenance_service.get_device(db, device_id)
    require_lab_access(session, device.lab_id or device.lab_name, db, "MAINTENANCE", device_id)
    return device


@router.get("/maintenance", response_model=list[MaintenanceOverviewRecordResponse])
def list_maintenance_records(
    lab_id: str | None = Query(default=None),
    device_id: str | None = Query(default=None),
    resolution_status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY")),
):
    return maintenance_service.list_records(
        db,
        session,
        lab_id=lab_id,
        device_id=device_id,
        resolution_status=resolution_status,
        limit=limit,
        offset=offset,
    )


@router.post("/devices/{device_id}/maintenance", response_model=MaintenanceRecordResponse, status_code=201)
def create_maintenance_record(device_id: str, payload: MaintenanceRecordCreate, db: Session = Depends(get_db), session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY"))):
    authorized_device(device_id, db, session)
    return maintenance_service.create(db, device_id, payload, session)


@router.patch("/maintenance/{record_id}", response_model=MaintenanceRecordResponse)
def update_maintenance_record(record_id: str, payload: MaintenanceRecordUpdate, db: Session = Depends(get_db), session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY"))):
    record = db.get(MaintenanceRecord, record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Maintenance record not found")
    authorized_device(record.device_id, db, session)
    return maintenance_service.update(db, record_id, payload, session)


@router.get("/devices/{device_id}/maintenance", response_model=list[MaintenanceRecordResponse])
def maintenance_history(
    device_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY")),
):
    authorized_device(device_id, db, session)
    return maintenance_service.history(db, device_id, session, limit=limit, offset=offset)


@router.get("/devices/{device_id}/maintenance/latest", response_model=MaintenanceRecordResponse | None)
def latest_maintenance(device_id: str, db: Session = Depends(get_db), session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY"))):
    authorized_device(device_id, db, session)
    return maintenance_service.latest(db, device_id, session)
