from datetime import datetime, timezone, timedelta
from typing import Optional
from uuid import uuid4

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..models.models import AdminAccount, AdminLabAssignment, AdminSession, Alert, Device, Lab
from ..schemas.alerts import AlertCreate, AlertResponse, AlertSummaryResponse, AlertsListResponse
from .connection_manager import manager


class AlertService:
    @staticmethod
    def get_scoped_lab_ids(session: AdminSession, db: Session) -> Optional[set[str]]:
        if session.role == "SUPER_ADMIN":
            return None
        if session.role not in {"LAB_ADMIN", "FACULTY"}:
            raise PermissionError("Insufficient role")
        assignments = db.query(AdminLabAssignment).filter_by(admin_id=session.admin_id, active=True).all()
        return {a.lab_id for a in assignments}

    @staticmethod
    def _to_response(alert: Alert, device: Optional[Device] = None, lab: Optional[Lab] = None) -> AlertResponse:
        pc_num = device.pc_number if device else None
        l_name = (lab.name if lab else (device.lab_name if device else None))
        return AlertResponse(
            alert_id=alert.alert_id,
            device_id=alert.device_id,
            pc_number=pc_num,
            lab_id=alert.lab_id,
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

        # Base query joined with Device and Lab
        query = (
            db.query(Alert, Device, Lab)
            .outerjoin(Device, Alert.device_id == Device.device_id)
            .outerjoin(Lab, Alert.lab_id == Lab.lab_id)
        )

        if scoped_labs is not None:
            if not scoped_labs:
                query = query.filter(False)
            else:
                query = query.filter(Alert.lab_id.in_(scoped_labs))

        if lab_id and lab_id != "All Laboratories":
            if scoped_labs is not None:
                matched_labs = db.query(Lab).filter(or_(Lab.lab_id == lab_id, Lab.name == lab_id)).all()
                matched_ids = {l.lab_id for l in matched_labs}
                if (not matched_ids and lab_id not in scoped_labs) or (matched_ids and not matched_ids.issubset(scoped_labs)):
                    raise PermissionError("Laboratory access denied")
            query = query.filter(or_(Alert.lab_id == lab_id, Device.lab_name == lab_id, Lab.name == lab_id))

        if severity and severity != "All Severity":
            query = query.filter(func.upper(Alert.severity) == severity.upper())

        if status and status != "All Status":
            query = query.filter(func.upper(Alert.status) == status.upper())

        if device_id:
            if scoped_labs is not None:
                target_device = db.get(Device, device_id)
                if target_device is not None:
                    dev_lab_id = target_device.lab_id
                    if dev_lab_id is None and target_device.lab_name:
                        dev_lab = db.query(Lab).filter_by(name=target_device.lab_name).first()
                        dev_lab_id = dev_lab.lab_id if dev_lab is not None else None
                    if dev_lab_id not in scoped_labs:
                        raise PermissionError("Laboratory access denied")
            query = query.filter(Alert.device_id == device_id)

        if category and category != "All":
            query = query.filter(func.upper(Alert.category) == category.upper())

        if search:
            pattern = f"%{search.strip().lower()}%"
            query = query.filter(
                or_(
                    func.lower(Alert.title).like(pattern),
                    func.lower(Alert.description).like(pattern),
                    func.lower(Alert.device_id).like(pattern),
                    func.lower(Device.pc_number).like(pattern),
                )
            )

        total_results = query.order_by(Alert.created_at.desc()).offset(offset).limit(limit).all()

        alerts_list = [
            cls._to_response(alert, device, lab)
            for alert, device, lab in total_results
        ]

        # Calculate summary counts for scoped labs
        summary_query = db.query(Alert)
        if scoped_labs is not None:
            if not scoped_labs:
                summary_query = summary_query.filter(False)
            else:
                summary_query = summary_query.filter(Alert.lab_id.in_(scoped_labs))
        all_scoped_alerts = summary_query.all()

        critical_count = sum(1 for a in all_scoped_alerts if a.severity.upper() == "CRITICAL" and a.status.upper() in ("OPEN", "ACKNOWLEDGED"))
        warning_count = sum(1 for a in all_scoped_alerts if a.severity.upper() in ("WARNING", "HIGH") and a.status.upper() in ("OPEN", "ACKNOWLEDGED"))
        info_count = sum(1 for a in all_scoped_alerts if a.severity.upper() in ("INFO", "LOW") and a.status.upper() in ("OPEN", "ACKNOWLEDGED"))
        unresolved_count = sum(1 for a in all_scoped_alerts if a.status.upper() in ("OPEN", "ACKNOWLEDGED"))
        total_count = len(all_scoped_alerts)

        summary = AlertSummaryResponse(
            critical_count=critical_count,
            warning_count=warning_count,
            info_count=info_count,
            unresolved_count=unresolved_count,
            total_count=total_count,
        )

        return AlertsListResponse(alerts=alerts_list, summary=summary)

    @classmethod
    async def create_alert(
        cls,
        db: Session,
        payload: AlertCreate,
        deduplicate_minutes: int = 5,
    ) -> AlertResponse:
        now = datetime.now(timezone.utc)
        
        # Resolve lab_id from device if not provided
        lab_id = payload.lab_id
        device = None
        lab = None
        if payload.device_id:
            device = db.get(Device, payload.device_id)
            if device and not lab_id:
                lab_id = device.lab_id
        if lab_id:
            lab = db.get(Lab, lab_id)

        # Deduplication check: Avoid spamming identical OPEN alerts within deduplicate_minutes
        if deduplicate_minutes > 0 and payload.device_id:
            threshold = now - timedelta(minutes=deduplicate_minutes)
            existing = (
                db.query(Alert)
                .filter(
                    Alert.device_id == payload.device_id,
                    Alert.title == payload.title,
                    Alert.status == "OPEN",
                    Alert.created_at >= threshold,
                )
                .order_by(Alert.created_at.desc())
                .first()
            )
            if existing:
                return cls._to_response(existing, device, lab)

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
        try:
            await manager.broadcast({
                "type": "alert.created",
                "timestamp": now.isoformat(),
                "device_id": alert.device_id,
                "lab_id": alert.lab_id,
                "data": res.model_dump(mode="json"),
            }, lab_id=alert.lab_id)
        except Exception:
            pass

        return res

    @classmethod
    async def acknowledge_alert(
        cls,
        db: Session,
        alert_id: str,
        session: AdminSession,
    ) -> AlertResponse:
        alert = db.get(Alert, alert_id)
        if alert is None:
            raise KeyError("Alert not found")

        scoped_labs = cls.get_scoped_lab_ids(session, db)
        if scoped_labs is not None and alert.lab_id not in scoped_labs:
            raise PermissionError("Access denied to this laboratory alert")

        account = db.get(AdminAccount, session.admin_id)
        username = account.username if account else "Administrator"

        now = datetime.now(timezone.utc)
        alert.status = "ACKNOWLEDGED"
        alert.acknowledged_at = now
        alert.acknowledged_by = username
        db.commit()
        db.refresh(alert)

        device = db.get(Device, alert.device_id) if alert.device_id else None
        lab = db.get(Lab, alert.lab_id) if alert.lab_id else None
        res = cls._to_response(alert, device, lab)

        try:
            await manager.broadcast({
                "type": "alert.updated",
                "timestamp": now.isoformat(),
                "device_id": alert.device_id,
                "lab_id": alert.lab_id,
                "data": res.model_dump(mode="json"),
            }, lab_id=alert.lab_id)
        except Exception:
            pass

        return res

    @classmethod
    async def resolve_alert(
        cls,
        db: Session,
        alert_id: str,
        session: AdminSession,
    ) -> AlertResponse:
        alert = db.get(Alert, alert_id)
        if alert is None:
            raise KeyError("Alert not found")

        scoped_labs = cls.get_scoped_lab_ids(session, db)
        if scoped_labs is not None and alert.lab_id not in scoped_labs:
            raise PermissionError("Access denied to this laboratory alert")

        account = db.get(AdminAccount, session.admin_id)
        username = account.username if account else "Administrator"

        now = datetime.now(timezone.utc)
        alert.status = "RESOLVED"
        alert.resolved_at = now
        alert.resolved_by = username
        db.commit()
        db.refresh(alert)

        device = db.get(Device, alert.device_id) if alert.device_id else None
        lab = db.get(Lab, alert.lab_id) if alert.lab_id else None
        res = cls._to_response(alert, device, lab)

        try:
            await manager.broadcast({
                "type": "alert.updated",
                "timestamp": now.isoformat(),
                "device_id": alert.device_id,
                "lab_id": alert.lab_id,
                "data": res.model_dump(mode="json"),
            }, lab_id=alert.lab_id)
        except Exception:
            pass

        return res
