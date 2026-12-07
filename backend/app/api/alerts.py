from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ..core.database import SessionLocal
from ..models.models import AdminSession
from ..schemas.alerts import AlertCreate, AlertResponse, AlertsListResponse
from ..services.alert_service import (
    AlertDeviceNotFound,
    AlertLabMismatch,
    AlertLabNotFound,
    AlertService,
    AlertTransitionError,
)
from .auth import get_db, require_lab_access, require_roles

router = APIRouter(prefix="/api/v1/alerts", tags=["alerts"])


@router.get("", response_model=AlertsListResponse)
def get_alerts(
    severity: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    lab_id: Optional[str] = Query(default=None),
    device_id: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    session: AdminSession = Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN", "FACULTY")),
) -> AlertsListResponse:
    try:
        return AlertService.get_alerts(
            db=db,
            session=session,
            severity=severity,
            status=status,
            lab_id=lab_id,
            device_id=device_id,
            category=category,
            search=search,
            limit=limit,
            offset=offset,
        )
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))


@router.post("", response_model=AlertResponse, status_code=status.HTTP_201_CREATED)
async def create_alert(
    payload: AlertCreate,
    db: Session = Depends(get_db),
    session: AdminSession = Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN")),
) -> AlertResponse:
    try:
        device, device_lab, requested_lab = AlertService.resolve_alert_creation_targets(db, payload)
    except AlertDeviceNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AlertLabNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))

    if device_lab is not None and requested_lab is not None and device_lab.lab_id != requested_lab.lab_id:
        raise HTTPException(status_code=400, detail="Alert laboratory does not match device laboratory")

    effective_lab = device_lab or requested_lab
    effective_lab_id = effective_lab.lab_id if effective_lab is not None else None
    if session.role != "SUPER_ADMIN":
        if not effective_lab_id:
            raise HTTPException(status_code=403, detail="Laboratory scope is required")
        require_lab_access(
            session,
            effective_lab_id,
            db,
            resource_type="ALERT",
            resource_id=payload.device_id or effective_lab_id,
        )

    normalized_payload = payload.model_copy(update={"lab_id": effective_lab_id})
    try:
        return await AlertService.create_alert(db, normalized_payload)
    except AlertDeviceNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AlertLabNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AlertLabMismatch as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{alert_id}/acknowledge", response_model=AlertResponse)
async def acknowledge_alert(
    alert_id: str,
    db: Session = Depends(get_db),
    session: AdminSession = Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN")),
) -> AlertResponse:
    try:
        return await AlertService.acknowledge_alert(db, alert_id, session)
    except KeyError:
        raise HTTPException(status_code=404, detail="Alert not found")
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except AlertDeviceNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AlertLabNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AlertTransitionError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.post("/{alert_id}/resolve", response_model=AlertResponse)
async def resolve_alert(
    alert_id: str,
    db: Session = Depends(get_db),
    session: AdminSession = Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN")),
) -> AlertResponse:
    try:
        return await AlertService.resolve_alert(db, alert_id, session)
    except KeyError:
        raise HTTPException(status_code=404, detail="Alert not found")
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except AlertDeviceNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AlertLabNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AlertTransitionError as e:
        raise HTTPException(status_code=409, detail=str(e))
