from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..api.auth import require_lab_access
from ..models.models import AdminSession, Device, MaintenanceAuditEvent, MaintenanceRecord


class MaintenanceService:
    @staticmethod
    def get_device(db: Session, device_id: str) -> Device:
        device = db.get(Device, device_id)
        if device is None:
            raise HTTPException(status_code=404, detail="Device not found")
        return device

    @staticmethod
    def _audit(db: Session, record: MaintenanceRecord, session: AdminSession, action: str) -> None:
        device = db.get(Device, record.device_id)
        db.add(
            MaintenanceAuditEvent(
                event_id=str(uuid.uuid4()),
                maintenance_record_id=record.record_id,
                admin_id=session.admin_id,
                resource_lab_id=device.lab_id or device.lab_name,
                action=action,
            )
        )

    def create(self, db: Session, device_id: str, payload, session: AdminSession) -> MaintenanceRecord:
        device = self.get_device(db, device_id)
        record = MaintenanceRecord(record_id=str(uuid.uuid4()), device_id=device.device_id, **payload.model_dump())
        db.add(record)
        db.flush()
        self._audit(db, record, session, "CREATE")
        db.commit()
        db.refresh(record)
        return record

    def update(self, db: Session, record_id: str, payload, session: AdminSession) -> MaintenanceRecord:
        record = db.get(MaintenanceRecord, record_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Maintenance record not found")
        for key, value in payload.model_dump(exclude_unset=True).items():
            setattr(record, key, value)
        record.updated_at = datetime.now(timezone.utc)
        self._audit(db, record, session, "UPDATE")
        db.commit()
        db.refresh(record)
        return record

    def history(self, db: Session, device_id: str, session: AdminSession, limit: int = 100, offset: int = 0) -> list[MaintenanceRecord]:
        device = self.get_device(db, device_id)
        rows = (
            db.query(MaintenanceRecord)
            .filter(MaintenanceRecord.device_id == device.device_id)
            .order_by(MaintenanceRecord.maintenance_date.desc(), MaintenanceRecord.created_at.desc(), MaintenanceRecord.record_id.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )
        if rows:
            self._audit(db, rows[0], session, "READ_HISTORY")
            db.commit()
        return rows

    def latest(self, db: Session, device_id: str, session: AdminSession) -> MaintenanceRecord | None:
        device = self.get_device(db, device_id)
        record = (
            db.query(MaintenanceRecord)
            .filter(MaintenanceRecord.device_id == device.device_id)
            .order_by(MaintenanceRecord.maintenance_date.desc(), MaintenanceRecord.created_at.desc(), MaintenanceRecord.record_id.desc())
            .first()
        )
        if record is not None:
            self._audit(db, record, session, "READ_LATEST")
            db.commit()
        return record

    @staticmethod
    def assistant_context(db: Session, question: str, session: AdminSession) -> tuple[str, list[dict[str, object]]] | None:
        normalized = question.lower()
        if not re.search(r"\b(?:maintenance|maintained|serviced|repair|issue|technician|action taken|resolution)\b", normalized):
            return None
        device_match = re.search(r"\b(?:pc|workstation|device)[\s-]*([a-z0-9][a-z0-9_-]*)\b", normalized, re.IGNORECASE)
        if device_match is None:
            return "Knowledge evidence was insufficient to identify a workstation for this maintenance question.", []
        raw_identifier = device_match.group(0).replace(" ", "-")
        candidates = db.query(Device).filter(Device.device_id.ilike(raw_identifier)).all()
        if not candidates:
            candidates = db.query(Device).filter(Device.pc_number.ilike(raw_identifier)).all()
        if not candidates:
            return "Knowledge evidence was insufficient to identify that workstation in the registered devices.", []
        device = candidates[0]
        require_lab_access(session, device.lab_id or device.lab_name, db, "MAINTENANCE", device.device_id)
        record = (
            db.query(MaintenanceRecord)
            .filter(MaintenanceRecord.device_id == device.device_id)
            .order_by(MaintenanceRecord.maintenance_date.desc(), MaintenanceRecord.created_at.desc(), MaintenanceRecord.record_id.desc())
            .first()
        )
        if record is None:
            return "Knowledge evidence was insufficient: no maintenance record exists for that workstation.", []
        MaintenanceService()._audit(db, record, session, "READ_ASSISTANT")
        db.commit()
        context = (
            "Verified maintenance record from the application database:\n"
            f"Workstation: {device.device_id}\n"
            f"Issue description: {record.issue_description}\n"
            f"Maintenance date: {record.maintenance_date.isoformat()}\n"
            f"Action taken: {record.action_taken}\n"
            f"Technician: {record.technician_identifier}\n"
            f"Resolution status: {record.resolution_status}\n"
            f"Next maintenance date: {record.next_maintenance_date.isoformat() if record.next_maintenance_date else 'Not scheduled'}"
        )
        source = {"document": "maintenance_records", "section": "verified database record", "record_id": record.record_id}
        return context, [source]
