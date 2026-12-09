from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ..api.auth import require_lab_access
from ..models.models import (
    AdminLabAssignment,
    AdminSession,
    Device,
    Lab,
    MaintenanceAuditEvent,
    MaintenanceRecord,
)


class MaintenanceService:
    @staticmethod
    def get_device(db: Session, device_id: str) -> Device:
        device = db.get(Device, device_id)
        if device is None:
            raise HTTPException(status_code=404, detail="Device not found")
        return device

    @staticmethod
    def _resolve_lab(db: Session, device: Device) -> Lab | None:
        if device.lab_id:
            lab = db.get(Lab, device.lab_id)
            if lab is not None:
                return lab
        if device.lab_name:
            lab = db.get(Lab, device.lab_name)
            if lab is not None:
                return lab
            return db.query(Lab).filter_by(name=device.lab_name).first()
        return None

    @staticmethod
    def _audit(db: Session, record: MaintenanceRecord, session: AdminSession, action: str) -> None:
        device = db.get(Device, record.device_id)
        if device is None:
            return
        resolved_lab = MaintenanceService._resolve_lab(db, device)
        resource_lab_id = resolved_lab.lab_id if resolved_lab is not None else device.lab_id
        if resource_lab_id is None:
            return
        db.add(
            MaintenanceAuditEvent(
                event_id=str(uuid.uuid4()),
                maintenance_record_id=record.record_id,
                admin_id=session.admin_id,
                resource_lab_id=resource_lab_id,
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

    def list_records(
        self,
        db: Session,
        session: AdminSession,
        lab_id: str | None = None,
        device_id: str | None = None,
        resolution_status: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, object]]:
        if device_id:
            target_device = self.get_device(db, device_id)
            require_lab_access(session, target_device.lab_id or target_device.lab_name, db, "MAINTENANCE", target_device.device_id)
            devices = [target_device]
            if lab_id and (target_device.lab_id != lab_id and target_device.lab_name != lab_id):
                return []
        elif lab_id:
            target_lab = db.get(Lab, lab_id)
            if target_lab is None:
                raise HTTPException(status_code=404, detail="Laboratory not found")
            require_lab_access(session, lab_id, db, "MAINTENANCE", lab_id)
            devices = (
                db.query(Device)
                .filter(
                    Device.device_id != "WEB_DASHBOARD",
                    or_(
                        Device.lab_id == lab_id,
                        Device.lab_name == lab_id,
                        Device.lab_name == target_lab.name,
                    ),
                )
                .all()
            )
        elif session.role == "SUPER_ADMIN":
            devices = db.query(Device).filter(Device.device_id != "WEB_DASHBOARD").all()
        else:
            assigned_ids = [
                row[0]
                for row in db.query(AdminLabAssignment.lab_id)
                .filter_by(admin_id=session.admin_id, active=True)
                .all()
            ]
            if not assigned_ids:
                return []
            assigned_labs = db.query(Lab).filter(Lab.lab_id.in_(assigned_ids)).all()
            lab_names = [lab.name for lab in assigned_labs]
            devices = (
                db.query(Device)
                .filter(
                    Device.device_id != "WEB_DASHBOARD",
                    or_(Device.lab_id.in_(assigned_ids), Device.lab_name.in_(assigned_ids + lab_names)),
                )
                .all()
            )

        device_map = {dev.device_id: dev for dev in devices}
        if not device_map:
            return []

        labs_by_id = {lab.lab_id: lab.name for lab in db.query(Lab).all()}
        query = db.query(MaintenanceRecord).filter(MaintenanceRecord.device_id.in_(list(device_map.keys())))
        if resolution_status and resolution_status.strip():
            query = query.filter(
                func.upper(MaintenanceRecord.resolution_status) == resolution_status.strip().upper()
            )
        rows = (
            query.order_by(
                MaintenanceRecord.maintenance_date.desc(),
                MaintenanceRecord.created_at.desc(),
                MaintenanceRecord.record_id.desc(),
            )
            .offset(offset)
            .limit(limit)
            .all()
        )
        if rows:
            self._audit(db, rows[0], session, "READ_LIST")
            db.commit()

        enriched: list[dict[str, object]] = []
        for row in rows:
            dev = device_map.get(row.device_id)
            resolved_lab_name = (
                labs_by_id.get(dev.lab_id) if dev and dev.lab_id in labs_by_id else (dev.lab_name if dev else None)
            )
            enriched.append(
                {
                    "record_id": row.record_id,
                    "device_id": row.device_id,
                    "issue_description": row.issue_description,
                    "maintenance_date": row.maintenance_date,
                    "action_taken": row.action_taken,
                    "technician_identifier": row.technician_identifier,
                    "resolution_status": row.resolution_status,
                    "next_maintenance_date": row.next_maintenance_date,
                    "created_at": row.created_at,
                    "updated_at": row.updated_at,
                    "pc_number": dev.pc_number if dev else None,
                    "device_name": dev.device_name if dev else None,
                    "lab_id": dev.lab_id if dev else None,
                    "lab_name": resolved_lab_name,
                }
            )
        return enriched

    @staticmethod
    def assistant_context(db: Session, question: str, session: AdminSession) -> tuple[str, list[dict[str, object]]] | None:
        normalized = question.lower()
        if not re.search(r"\b(?:maintenance|maintained|serviced|repair|issue|technician|action taken|resolution)\b", normalized):
            return None
        device_match = re.search(r"\b(?:pc|workstation|device)[\s-]*([a-z0-9][a-z0-9_-]*)\b", normalized, re.IGNORECASE)
        if device_match is None:
            return "Knowledge evidence was insufficient to identify a workstation for this maintenance question.", []
        raw_identifier = device_match.group(0).replace(" ", "-")
        short_identifier = device_match.group(1)
        candidates = db.query(Device).filter(
            or_(Device.device_id.ilike(raw_identifier), Device.device_id.ilike(short_identifier))
        ).all()
        if not candidates:
            candidates = db.query(Device).filter(
                or_(Device.pc_number.ilike(raw_identifier), Device.pc_number.ilike(short_identifier))
            ).all()
        if not candidates:
            return "Knowledge evidence was insufficient to identify that workstation in the registered devices.", []
        device = candidates[0]
        resolved_lab = MaintenanceService._resolve_lab(db, device)
        require_lab_access(session, resolved_lab.lab_id if resolved_lab is not None else (device.lab_id or device.lab_name), db, "MAINTENANCE", device.device_id)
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
