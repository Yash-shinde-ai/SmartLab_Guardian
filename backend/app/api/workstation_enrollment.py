from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from ..core.database import get_db
from ..models.models import AdminSession, Device
from ..schemas.schemas import DeviceResponse
from ..schemas.workstation_enrollment import (
    EnrollmentCodeExchange,
    WorkstationDecommissionResponse,
    WorkstationEnrollmentConfirmResponse,
    WorkstationEnrollmentCreate,
    WorkstationEnrollmentIssueResponse,
    WorkstationEnrollmentStatusResponse,
    WorkstationEnrollmentTokenResponse,
    WorkstationUpdate,
)
from ..services.device_auth import require_device, require_device_for_id
from ..services.workstation_enrollment import (
    broadcast_workstation_enrollment_update,
    confirm_enrollment,
    create_workstation,
    decommission_workstation,
    exchange_enrollment_code,
    issue_retry_code,
    list_workstation_enrollments,
    update_workstation,
)
from .auth import require_roles

router = APIRouter(prefix="/api/v1/workstation-enrollments", tags=["workstation-enrollment"])


def _set_no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store, private"
    response.headers["Pragma"] = "no-cache"


def _require_secure_secret_transport(request: Request) -> None:
    if request.url.scheme == "https" or request.url.hostname in {"localhost", "127.0.0.1", "::1"}:
        return
    raise HTTPException(status_code=426, detail="HTTPS is required for workstation enrollment credentials")


@router.get("", response_model=list[WorkstationEnrollmentStatusResponse])
def get_workstation_enrollments(
    db: Session = Depends(get_db),
    session: AdminSession = Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN")),
) -> list[dict[str, object]]:
    return list_workstation_enrollments(db, session)


@router.put("/{device_id}", response_model=DeviceResponse)
async def update_workstation_endpoint(
    device_id: str,
    payload: WorkstationUpdate,
    db: Session = Depends(get_db),
    session: AdminSession = Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN")),
) -> Device:
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Workstation not found")
    updated = update_workstation(db, session, device, payload)
    await broadcast_workstation_enrollment_update(db, device_id)
    return updated


@router.delete("/{device_id}", response_model=WorkstationDecommissionResponse)
def decommission_workstation_endpoint(
    device_id: str,
    db: Session = Depends(get_db),
    session: AdminSession = Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN")),
) -> WorkstationDecommissionResponse:
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Workstation not found")
    decommissioned_at = decommission_workstation(db, session, device)
    return WorkstationDecommissionResponse(
        device_id=device.device_id,
        status="DECOMMISSIONED",
        decommissioned_at=decommissioned_at,
    )


@router.post("", response_model=WorkstationEnrollmentIssueResponse, status_code=201)
async def create_workstation_endpoint(
    payload: WorkstationEnrollmentCreate,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    session: AdminSession = Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN")),
) -> WorkstationEnrollmentIssueResponse:
    _require_secure_secret_transport(request)
    device, code, expires_at = create_workstation(db, session, payload)
    _set_no_store(response)
    await broadcast_workstation_enrollment_update(db, device.device_id)
    return WorkstationEnrollmentIssueResponse(
        device_id=device.device_id,
        pc_number=device.pc_number,
        device_name=device.device_name,
        hostname=device.hostname,
        details=device.details,
        lab_id=device.lab_id or "",
        lab_name=device.lab_name,
        status="PENDING",
        enrollment_code=code,
        expires_at=expires_at,
    )


@router.post("/{device_id}/retry", response_model=WorkstationEnrollmentIssueResponse)
async def retry_workstation_enrollment(
    device_id: str,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    session: AdminSession = Depends(require_roles("SUPER_ADMIN", "LAB_ADMIN")),
) -> WorkstationEnrollmentIssueResponse:
    _require_secure_secret_transport(request)
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Workstation not found")
    enrollment, code = issue_retry_code(db, session, device)
    _set_no_store(response)
    await broadcast_workstation_enrollment_update(db, device.device_id)
    return WorkstationEnrollmentIssueResponse(
        device_id=device.device_id,
        pc_number=device.pc_number,
        device_name=device.device_name,
        hostname=device.hostname,
        details=device.details,
        lab_id=enrollment.lab_id,
        lab_name=device.lab_name,
        status="PENDING",
        enrollment_code=code,
        expires_at=enrollment.expires_at,
    )


@router.post("/{device_id}/exchange", response_model=WorkstationEnrollmentTokenResponse)
async def exchange_workstation_enrollment(
    device_id: str,
    payload: EnrollmentCodeExchange,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> WorkstationEnrollmentTokenResponse:
    _require_secure_secret_transport(request)
    try:
        raw_token = exchange_enrollment_code(
            db,
            device_id,
            payload.enrollment_code,
            lab_name=payload.lab_name,
        )
    except HTTPException as exc:
        if exc.status_code == 410:
            await broadcast_workstation_enrollment_update(db, device_id)
        raise
    _set_no_store(response)
    await broadcast_workstation_enrollment_update(db, device_id)
    return WorkstationEnrollmentTokenResponse(
        device_id=device_id,
        device_token=raw_token,
        status="ENROLLING",
    )


@router.post("/{device_id}/confirm", response_model=WorkstationEnrollmentConfirmResponse)
async def confirm_workstation_enrollment(
    device_id: str,
    authenticated_device: Device = Depends(require_device),
    db: Session = Depends(get_db),
) -> WorkstationEnrollmentConfirmResponse:
    device = require_device_for_id(authenticated_device, device_id)
    confirm_enrollment(db, device)
    await broadcast_workstation_enrollment_update(db, device_id)
    return WorkstationEnrollmentConfirmResponse(device_id=device_id, status="ACTIVE")
