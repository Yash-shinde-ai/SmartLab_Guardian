from datetime import datetime, timezone, timedelta
import logging
from typing import Optional
from uuid import uuid4

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..models.models import AdminAccount, AdminLabAssignment, AdminSession, Alert, Device, Lab
from ..schemas.alerts import AlertCreate, AlertResponse, AlertSummaryResponse, AlertsListResponse
from .connection_manager import manager

logger = logging.getLogger(__name__)

ALERT_STATUS_TRANSITIONS = {
    "OPEN": frozenset({"ACKNOWLEDGED", "RESOLVED"}),
    "ACKNOWLEDGED": frozenset({"RESOLVED"}),
    "RESOLVED": frozenset(),
}


class AlertDeviceNotFound(Exception):
    pass


class AlertLabNotFound(Exception):
    pass


class AlertLabMismatch(Exception):
    pass


class AlertTransitionError(Exception):
    pass


def _as_utc(dt: Optional[datetime]) -> datetime:
    if dt is None:
        return datetime.fromtimestamp(0, tz=timezone.utc)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class AlertService:
    @staticmethod
    def _resolve_device_lab(db: Session, device: Device) -> Optional[Lab]:
        if device.lab_id is not None:
            return db.get(Lab, device.lab_id)

        lab_identity = (device.lab_name or "").strip()
        if not lab_identity:
            return None

        lab = db.get(Lab, lab_identity)
        if lab is None:
            lab = db.query(Lab).filter(Lab.name == lab_identity).first()
        return lab

    @staticmethod
    def _resolve_effective_alert_context(
        alert: Alert,
        device: Optional[Device],
        labs_by_id: dict[str, Lab],
        labs_by_name: dict[str, Lab],
    ) -> tuple[Optional[Lab], Optional[str]]:
        if alert.lab_id is not None:
            lab = labs_by_id.get(alert.lab_id)
            return lab, (lab.lab_id if lab is not None else alert.lab_id)

        if device is None:
            return None, None

        if device.lab_id is not None:
            lab = labs_by_id.get(device.lab_id)
            return lab, (lab.lab_id if lab is not None else device.lab_id)

        lab_identity = (device.lab_name or "").strip()
        if not lab_identity:
            return None, None

        lab = labs_by_id.get(lab_identity) or labs_by_name.get(lab_identity)
        if lab is None:
            return None, None
        return lab, lab.lab_id

    @staticmethod
    def resolve_alert_creation_targets(
        db: Session,
        payload: AlertCreate,
    ) -> tuple[Optional[Device], Optional[Lab], Optional[Lab]]:
        device = db.get(Device, payload.device_id) if payload.device_id is not None else None
        if payload.device_id is not None and device is None:
            raise AlertDeviceNotFound("Device not found")

        requested_lab = None
        if payload.lab_id is not None:
            requested_lab = db.get(Lab, payload.lab_id)
            if requested_lab is None:
                raise AlertLabNotFound("Laboratory not found")

        device_lab = None
        if device is not None:
            device_lab = AlertService._resolve_device_lab(db, device)
            if device_lab is None:
                raise AlertLabNotFound("Device laboratory could not be resolved")

        return device, device_lab, requested_lab

    @classmethod
    def _resolve_alert_lab(cls, db: Session, alert: Alert) -> Optional[Lab]:
        if alert.lab_id is not None:
            lab = db.get(Lab, alert.lab_id)
            if lab is None:
                raise AlertLabNotFound("Alert laboratory could not be resolved")
            return lab

        if alert.device_id is None:
            return None

        device = db.get(Device, alert.device_id)
        if device is None:
            raise AlertDeviceNotFound("Alert device could not be resolved")

        lab = cls._resolve_device_lab(db, device)
        if lab is None:
            raise AlertLabNotFound("Alert laboratory could not be resolved")
        return lab

    @classmethod
    def _response_for_alert(cls, db: Session, alert: Alert, lab: Optional[Lab]) -> AlertResponse:
        device = db.get(Device, alert.device_id) if alert.device_id else None
        return cls._to_response(
            alert,
            device,
            lab,
            lab_id_override=lab.lab_id if lab is not None else None,
        )

    @classmethod
    async def _broadcast_alert(
        cls,
        event_type: str,
        response: AlertResponse,
        now: datetime,
        recipient_roles: set[str] | None = None,
    ) -> None:
        try:
            event_data = {
                "type": event_type,
                "timestamp": now.isoformat(),
                "device_id": response.device_id,
                "lab_id": response.lab_id,
                "data": response.model_dump(mode="json"),
            }
            if recipient_roles is None:
                await manager.broadcast(event_data, lab_id=response.lab_id)
            else:
                await manager.broadcast(
                    event_data,
                    lab_id=response.lab_id,
                    recipient_roles=recipient_roles,
                )
        except Exception:
            logger.warning(
                "Could not broadcast %s for alert_id=%s",
                event_type,
                response.alert_id,
                exc_info=True,
            )

    @staticmethod
    def get_scoped_lab_ids(session: AdminSession, db: Session) -> Optional[set[str]]:
        if session.role == "SUPER_ADMIN":
            return None
        if session.role not in {"LAB_ADMIN", "FACULTY"}:
            raise PermissionError("Insufficient role")
        assignments = db.query(AdminLabAssignment).filter_by(admin_id=session.admin_id, active=True).all()
        return {a.lab_id for a in assignments}

    @staticmethod
    def _to_response(
        alert: Alert,
        device: Optional[Device] = None,
        lab: Optional[Lab] = None,
        lab_id_override: Optional[str] = None,
    ) -> AlertResponse:
        pc_num = device.pc_number if device else None
        l_name = (lab.name if lab else (device.lab_name if device else None))
        return AlertResponse(
            alert_id=alert.alert_id,
            device_id=alert.device_id,
            pc_number=pc_num,
            lab_id=lab_id_override if lab_id_override is not None else alert.lab_id,
            lab_name=l_name,
            title=alert.title,
            description=alert.description,
            severity=alert.severity,
            category=alert.category,
            status=alert.status,
            source=alert.source,
            system_decision=alert.system_decision,
            ai_assessment=alert.ai_assessment,
            created_at=alert.created_at,
            acknowledged_at=alert.acknowledged_at,
            acknowledged_by=alert.acknowledged_by,
            resolved_at=alert.resolved_at,
            resolved_by=alert.resolved_by,
        )

    @classmethod
    def get_alerts(
        cls,
        db: Session,
        session: AdminSession,
        severity: Optional[str] = None,
        status: Optional[str] = None,
        lab_id: Optional[str] = None,
        device_id: Optional[str] = None,
        category: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> AlertsListResponse:
        scoped_labs = cls.get_scoped_lab_ids(session, db)

        if scoped_labs is not None and not scoped_labs:
            if lab_id and lab_id != "All Laboratories":
                raise PermissionError("Laboratory access denied")
            if device_id:
                target_device = db.get(Device, device_id)
                if target_device is not None:
                    raise PermissionError("Laboratory access denied")
            return AlertsListResponse(
                alerts=[],
                summary=AlertSummaryResponse(
                    critical_count=0,
                    warning_count=0,
                    info_count=0,
                    unresolved_count=0,
                    total_count=0,
                ),
                filtered_count=0,
                limit=limit,
                offset=offset,
            )

        all_labs = db.query(Lab).all()
        labs_by_id = {lab.lab_id: lab for lab in all_labs}
        labs_by_name = {lab.name: lab for lab in all_labs}

        if lab_id and lab_id != "All Laboratories" and scoped_labs is not None:
            matched_ids = {
                lab.lab_id
                for lab in all_labs
                if lab.lab_id == lab_id or lab.name == lab_id
            }
            if (not matched_ids and lab_id not in scoped_labs) or (
                matched_ids and not matched_ids.issubset(scoped_labs)
            ):
                raise PermissionError("Laboratory access denied")

        if device_id and scoped_labs is not None:
            target_device = db.get(Device, device_id)
            if target_device is not None:
                dev_lab = cls._resolve_device_lab(db, target_device)
                dev_lab_id = dev_lab.lab_id if dev_lab is not None else target_device.lab_id
                if dev_lab_id not in scoped_labs:
                    raise PermissionError("Laboratory access denied")

        base_query = db.query(Alert, Device).outerjoin(Device, Alert.device_id == Device.device_id)
        if scoped_labs is not None:
            base_query = base_query.filter(
                or_(
                    Alert.lab_id.in_(scoped_labs),
                    (Alert.lab_id.is_(None) & Alert.device_id.is_not(None)),
                )
            )

        scoped_rows: list[tuple[Alert, Optional[Device], Optional[Lab], Optional[str]]] = []
        for alert, device in base_query.all():
            resolved_lab, canonical_lab_id = cls._resolve_effective_alert_context(
                alert, device, labs_by_id, labs_by_name
            )
            if scoped_labs is not None and canonical_lab_id not in scoped_labs:
                continue
            scoped_rows.append((alert, device, resolved_lab, canonical_lab_id))

        critical_count = 0
        warning_count = 0
        info_count = 0
        unresolved_count = 0
        for alert, _device, _resolved_lab, _canonical_lab_id in scoped_rows:
            status_upper = (alert.status or "").upper()
            if status_upper in ("OPEN", "ACKNOWLEDGED", "INVESTIGATING"):
                unresolved_count += 1
                sev_upper = (alert.severity or "").upper()
                if sev_upper == "CRITICAL":
                    critical_count += 1
                elif sev_upper in ("WARNING", "HIGH", "MEDIUM"):
                    warning_count += 1
                else:
                    info_count += 1

        summary = AlertSummaryResponse(
            critical_count=critical_count,
            warning_count=warning_count,
            info_count=info_count,
            unresolved_count=unresolved_count,
            total_count=len(scoped_rows),
        )

        severity_terms = (
            {item.strip().upper() for item in severity.split(",") if item.strip()}
            if severity and severity != "All Severity"
            else None
        )
        status_terms = (
            {item.strip().upper() for item in status.split(",") if item.strip()}
            if status and status != "All Status"
            else None
        )
        category_upper = category.upper() if category and category != "All" else None
        search_lower = search.strip().lower() if search and search.strip() else None

        filtered_rows: list[tuple[Alert, Optional[Device], Optional[Lab], Optional[str]]] = []
        for row in scoped_rows:
            alert, device, resolved_lab, canonical_lab_id = row
            if lab_id and lab_id != "All Laboratories":
                matches_lab = (
                    canonical_lab_id == lab_id
                    or (resolved_lab is not None and resolved_lab.name == lab_id)
                    or (device is not None and device.lab_name == lab_id)
                )
                if not matches_lab:
                    continue

            if severity_terms is not None and (alert.severity or "").upper() not in severity_terms:
                continue

            if status_terms is not None and (alert.status or "").upper() not in status_terms:
                continue

            if device_id and alert.device_id != device_id:
                continue

            if category_upper is not None and (alert.category or "").upper() != category_upper:
                continue

            if search_lower is not None:
                haystack = " ".join(
                    part
                    for part in (
                        alert.title,
                        alert.description,
                        alert.device_id or "",
                        device.pc_number if device else "",
                        resolved_lab.name if resolved_lab else (device.lab_name if device else ""),
                        alert.category,
                        alert.source,
                    )
                    if part
                ).lower()
                if search_lower not in haystack:
                    continue

            filtered_rows.append(row)

        filtered_rows.sort(
            key=lambda item: (_as_utc(item[0].created_at), item[0].alert_id),
            reverse=True,
        )
        filtered_count = len(filtered_rows)
        page_rows = filtered_rows[offset : offset + limit]

        alerts_list = [
            cls._to_response(
                alert,
                device,
                resolved_lab,
                lab_id_override=canonical_lab_id if canonical_lab_id is not None else alert.lab_id,
            )
            for alert, device, resolved_lab, canonical_lab_id in page_rows
        ]

        return AlertsListResponse(
            alerts=alerts_list,
            summary=summary,
            filtered_count=filtered_count,
            limit=limit,
            offset=offset,
        )

    @classmethod
    async def create_alert(
        cls,
        db: Session,
        payload: AlertCreate,
        deduplicate_minutes: int = 5,
        recipient_roles: set[str] | None = None,
    ) -> AlertResponse:
        now = datetime.now(timezone.utc)

        device, device_lab, requested_lab = cls.resolve_alert_creation_targets(db, payload)
        if device_lab is not None and requested_lab is not None and device_lab.lab_id != requested_lab.lab_id:
            raise AlertLabMismatch("Alert laboratory does not match device laboratory")

        lab = device_lab or requested_lab
        lab_id = lab.lab_id if lab is not None else None

        # Deduplication check: Avoid spamming identical OPEN alerts within deduplicate_minutes
        if deduplicate_minutes > 0 and device is not None:
            threshold = now - timedelta(minutes=deduplicate_minutes)
            existing = (
                db.query(Alert)
                .filter(
                    Alert.device_id == device.device_id,
                    or_(Alert.lab_id == lab_id, Alert.lab_id.is_(None)),
                    Alert.title == payload.title,
                    Alert.status == "OPEN",
                    Alert.created_at >= threshold,
                )
                .order_by(Alert.created_at.desc(), Alert.alert_id.desc())
                .first()
            )
            if existing:
                return cls._to_response(existing, device, lab, lab_id_override=lab_id)

        alert = Alert(
            alert_id=str(uuid4()),
            device_id=payload.device_id,
            lab_id=lab_id,
            title=payload.title,
            description=payload.description,
            severity=payload.severity.upper(),
            category=payload.category,
            status="OPEN",
            source=payload.source,
            system_decision=payload.system_decision,
            ai_assessment=payload.ai_assessment,
            created_at=now,
        )
        db.add(alert)
        db.commit()
        db.refresh(alert)

        res = cls._to_response(alert, device, lab)

        # Broadcast real-time event to authorized WebSocket subscribers
        await cls._broadcast_alert("alert.created", res, now, recipient_roles=recipient_roles)

        return res

    @classmethod
    async def _transition_alert(
        cls,
        db: Session,
        alert_id: str,
        session: AdminSession,
        target_status: str,
    ) -> AlertResponse:
        alert = db.get(Alert, alert_id)
        if alert is None:
            raise KeyError("Alert not found")

        lab = cls._resolve_alert_lab(db, alert)
        canonical_lab_id = lab.lab_id if lab is not None else None
        scoped_labs = cls.get_scoped_lab_ids(session, db)
        if scoped_labs is not None and canonical_lab_id not in scoped_labs:
            raise PermissionError("Access denied to this laboratory alert")

        current_status = alert.status.upper()
        if current_status == target_status:
            return cls._response_for_alert(db, alert, lab)

        allowed_source_statuses = tuple(
            source
            for source, destinations in ALERT_STATUS_TRANSITIONS.items()
            if target_status in destinations
        )
        if current_status not in allowed_source_statuses:
            raise AlertTransitionError(
                f"Cannot transition alert from {current_status} to {target_status}"
            )

        account = db.get(AdminAccount, session.admin_id)
        username = account.username if account else "Administrator"
        now = datetime.now(timezone.utc)

        values: dict[str, object] = {"status": target_status}
        if target_status == "ACKNOWLEDGED":
            values.update(acknowledged_at=now, acknowledged_by=username)
        else:
            values.update(resolved_at=now, resolved_by=username)

        updated_count = (
            db.query(Alert)
            .filter(
                Alert.alert_id == alert_id,
                func.upper(Alert.status).in_(allowed_source_statuses),
            )
            .update(values, synchronize_session=False)
        )
        if updated_count == 0:
            db.refresh(alert)
            if alert.status.upper() == target_status:
                return cls._response_for_alert(db, alert, lab)
            raise AlertTransitionError(
                f"Cannot transition alert from {alert.status.upper()} to {target_status}"
            )

        db.commit()
        db.refresh(alert)

        response = cls._response_for_alert(db, alert, lab)
        await cls._broadcast_alert("alert.updated", response, now)
        return response

    @classmethod
    async def acknowledge_alert(
        cls,
        db: Session,
        alert_id: str,
        session: AdminSession,
    ) -> AlertResponse:
        return await cls._transition_alert(db, alert_id, session, "ACKNOWLEDGED")

    @classmethod
    async def resolve_alert(
        cls,
        db: Session,
        alert_id: str,
        session: AdminSession,
    ) -> AlertResponse:
        return await cls._transition_alert(db, alert_id, session, "RESOLVED")
