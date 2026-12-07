"""FastAPI endpoints for isolated presence diagnostics.

SmartLab Guardian - Phase 3: Isolated Diagnostics-Only Presence Evaluation.
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from .auth import require_roles
from ..core.database import get_db as _core_get_db
from ..models.models import AdminLabAssignment, Device, Lab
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
    yield from _core_get_db()


@router.post("/presence", status_code=202)
async def report_presence_diagnostics(
    report: PresenceDiagnosticsReport,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Receives ephemeral diagnostics metadata reported by a workstation agent.
    
    Zero raw image or video data is accepted or stored.
    """
    device = db.get(Device, report.device_id)
    if device is None or device.decommissioned_at is not None:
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
    session=Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY")),
) -> PresenceDiagnosticsResponse:
    """Returns presence diagnostics metadata for a workstation.
    
    Enforces laboratory access scoping and staleness checks.
    """
    if device_id is None:
        # Resolve to first accessible workstation for the caller's scope
        query = db.query(Device).filter(
            Device.device_id != "WEB_DASHBOARD",
            Device.decommissioned_at.is_(None),
        )
        if session.role != "SUPER_ADMIN":
            assigned_lab_ids = [
                row[0]
                for row in db.query(AdminLabAssignment.lab_id)
                .filter_by(admin_id=session.admin_id, active=True)
                .all()
            ]
            if not assigned_lab_ids:
                raise HTTPException(status_code=403, detail="Laboratory access denied")
            assigned_labs = db.query(Lab).filter(Lab.lab_id.in_(assigned_lab_ids)).all()
            assigned_lab_names = [lab.name for lab in assigned_labs]
            query = query.filter(
                (Device.lab_id.in_(assigned_lab_ids)) | (Device.lab_name.in_(assigned_lab_names))
            )
        device = query.order_by(Device.device_id.asc()).first()
        if device is None:
            raise HTTPException(status_code=404, detail="No registered workstations found")
        device_id = device.device_id

    return get_device_presence_diagnostics(device_id=device_id, db=db, session=session)
