"""FastAPI endpoints for isolated presence diagnostics.

SmartLab Guardian - Phase 3: Isolated Diagnostics-Only Presence Evaluation.
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from .auth import require_session
from ..core.database import SessionLocal
from ..models.models import Device
from ..schemas.presence_diagnostics import (
    PresenceDiagnosticsReport,
    PresenceDiagnosticsResponse,
)
from ..services.presence_diagnostics import (
    get_device_presence_diagnostics,
    record_diagnostics_report,
)

router = APIRouter(prefix="/api/v1/diagnostics", tags=["presence_diagnostics"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@router.post("/presence", status_code=202)
async def report_presence_diagnostics(
    report: PresenceDiagnosticsReport,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Receives ephemeral diagnostics metadata reported by a workstation agent.
    
    Zero raw image or video data is accepted or stored.
    """
    device = db.get(Device, report.device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not registered")

    record_diagnostics_report(report)

    try:
        from ..services.connection_manager import manager
        await manager.broadcast({
            "type": "presence.diagnostics",
            "timestamp": report.timestamp.isoformat(),
            "device_id": report.device_id,
            "lab_id": device.lab_id,
            "data": report.model_dump(mode="json"),
        }, lab_id=device.lab_id)
    except Exception:
        pass

    return {"status": "accepted"}


@router.get("/presence", response_model=PresenceDiagnosticsResponse)
def get_presence_diagnostics(
    device_id: Optional[str] = Query(None, description="Target workstation device ID"),
    db: Session = Depends(get_db),
    session=Depends(require_session),
) -> PresenceDiagnosticsResponse:
    """Returns presence diagnostics metadata for a workstation.
    
    Enforces laboratory access scoping and staleness checks.
    """
    if device_id is None:
        # Resolve to first device accessible by the admin
        query = db.query(Device)
        if session.role != "SUPER_ADMIN" and session.assigned_lab_ids:
            query = query.filter(Device.lab_id.in_(session.assigned_lab_ids))
        device = query.first()
        if device is None:
            raise HTTPException(status_code=404, detail="No registered workstations found")
        device_id = device.device_id

    return get_device_presence_diagnostics(device_id=device_id, db=db, session=session)
