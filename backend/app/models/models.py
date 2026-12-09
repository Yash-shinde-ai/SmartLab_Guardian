from datetime import date, datetime, time

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, JSON, String, Text, Time, UniqueConstraint, func, true
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..core.database import Base


class Lab(Base):
    __tablename__ = "labs"
    lab_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    description: Mapped[str | None] = mapped_column(String(1000))
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    workstation_enrollments: Mapped[list["WorkstationEnrollment"]] = relationship(back_populates="lab")
    exam_mode: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    exam_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    exam_restricted_applications: Mapped[str] = mapped_column(String(2000), nullable=False, default="")
    exam_restricted_domains: Mapped[str] = mapped_column(String(2000), nullable=False, default="")
    exam_started_by: Mapped[str | None] = mapped_column(String(36))
    vision_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class Device(Base):
    __tablename__ = "devices"
    device_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    pc_number: Mapped[str] = mapped_column(String(100), nullable=False)
    device_name: Mapped[str] = mapped_column(String(255), nullable=False)
    hostname: Mapped[str | None] = mapped_column(String(255), nullable=True)
    details: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    lab_name: Mapped[str] = mapped_column(String(255), nullable=False)
    lab_id: Mapped[str | None] = mapped_column(ForeignKey("labs.lab_id"), index=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    device_token_hash: Mapped[str | None] = mapped_column(String(64), unique=True, index=True, nullable=True)
    device_token_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    credential_hash: Mapped[str | None] = mapped_column(String(64))
    enrolled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decommissioned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True, nullable=True)
    agent_version: Mapped[str | None] = mapped_column(String(40))
    workstation_enrollment: Mapped["WorkstationEnrollment | None"] = relationship(
        back_populates="device",
        uselist=False,
    )


class DeviceSession(Base):
    __tablename__ = "device_sessions"
    session_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.device_id"), index=True)
    mode: Mapped[str] = mapped_column(String(50), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_seconds: Mapped[float | None] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(30), default="active", nullable=False)


class ApplicationUsage(Base):
    __tablename__ = "application_usage"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[str] = mapped_column(String(36), unique=True, index=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.device_id"), index=True)
    device_session_id: Mapped[str | None] = mapped_column(ForeignKey("device_sessions.session_id"), nullable=True)
    process_name: Mapped[str] = mapped_column(String(255))
    application_name: Mapped[str | None] = mapped_column(String(255))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_seconds: Mapped[float | None] = mapped_column(Float)


class PCTelemetry(Base):
    __tablename__ = "pc_telemetry"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[str] = mapped_column(String(36), unique=True, index=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.device_id"), index=True)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    cpu_percent: Mapped[float] = mapped_column(Float)
    memory_percent: Mapped[float] = mapped_column(Float)
    disk_percent: Mapped[float] = mapped_column(Float)
    bytes_sent: Mapped[int] = mapped_column(BigInteger)
    bytes_received: Mapped[int] = mapped_column(BigInteger)
    uptime_seconds: Mapped[float] = mapped_column(Float)


class WorkstationStateHistory(Base):
    __tablename__ = "workstation_state_history"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[str] = mapped_column(String(36), unique=True, index=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.device_id"), index=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_user_interaction: Mapped[float | None] = mapped_column(Float)
    last_interaction: Mapped[float | None] = mapped_column(Float)
    idle_seconds: Mapped[float | None] = mapped_column(Float)
    is_fresh: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())

    def __init__(self, **kwargs):
        kwargs.setdefault("is_fresh", True)
        super().__init__(**kwargs)


class WebActivity(Base):
    __tablename__ = "web_activity"
    __table_args__ = (
        Index("ix_web_activity_device_ts", "device_id", "timestamp"),
        Index("ix_web_activity_domain_ts", "domain", "timestamp"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[str] = mapped_column(String(36), unique=True, index=True)
    visit_id: Mapped[str | None] = mapped_column(String(64), unique=True, index=True, nullable=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.device_id"), index=True)
    device_session_id: Mapped[str | None] = mapped_column(ForeignKey("device_sessions.session_id"), index=True, nullable=True)
    browser: Mapped[str] = mapped_column(String(50), nullable=False)
    domain: Mapped[str | None] = mapped_column(String(255))
    url_path: Mapped[str | None] = mapped_column(String(2048))
    full_url: Mapped[str | None] = mapped_column(String(2048))
    page_title: Mapped[str | None] = mapped_column(String(512))
    event_type: Mapped[str] = mapped_column(String(32), nullable=False, default="PAGE_VISIT", server_default="PAGE_VISIT")
    visit_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_activity_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    active_duration_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    inactive_duration_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    idle_duration_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    total_duration_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    classification: Mapped[str] = mapped_column(String(32), nullable=False, default="NEUTRAL", server_default="NEUTRAL")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="RECORDED", server_default="RECORDED")
    subject_username: Mapped[str | None] = mapped_column(String(120))
    tab_id: Mapped[int | None] = mapped_column(Integer)
    window_id: Mapped[int | None] = mapped_column(Integer)
    collector: Mapped[str] = mapped_column(String(32), nullable=False, default="agent_process", server_default="agent_process")
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class FileActivity(Base):
    __tablename__ = "file_activity"
    __table_args__ = (
        Index("ix_file_activity_device_ts", "device_id", "timestamp"),
        Index("ix_file_activity_op_ts", "operation", "timestamp"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[str] = mapped_column(String(36), unique=True, index=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.device_id"), index=True)
    device_session_id: Mapped[str] = mapped_column(ForeignKey("device_sessions.session_id"), index=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    operation: Mapped[str] = mapped_column(String(30), nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_extension: Mapped[str] = mapped_column(String(50), nullable=False)
    directory: Mapped[str] = mapped_column(String(2048), nullable=False)
    process_name: Mapped[str | None] = mapped_column(String(255))
    previous_file_name: Mapped[str | None] = mapped_column(String(255))
    previous_directory: Mapped[str | None] = mapped_column(String(2048))
    subject_username: Mapped[str | None] = mapped_column(String(120))
    source_mechanism: Mapped[str] = mapped_column(String(32), nullable=False, default="watchdog_rdcw", server_default="watchdog_rdcw")


class AdminAccount(Base):
    __tablename__ = "admin_accounts"
    admin_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    username: Mapped[str] = mapped_column(String(150), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)
    role: Mapped[str] = mapped_column(String(30), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_workstation_enrollments: Mapped[list["WorkstationEnrollment"]] = relationship(back_populates="creator")


class WorkstationEnrollment(Base):
    __tablename__ = "workstation_enrollments"
    device_id: Mapped[str] = mapped_column(String(100), ForeignKey("devices.device_id"), primary_key=True)
    lab_id: Mapped[str] = mapped_column(String(100), ForeignKey("labs.lab_id"), nullable=False, index=True)
    enrollment_code_hash: Mapped[str | None] = mapped_column(
        String(64),
        unique=True,
        index=True,
        nullable=True,
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    created_by: Mapped[str] = mapped_column(String(36), ForeignKey("admin_accounts.admin_id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    device: Mapped["Device"] = relationship(back_populates="workstation_enrollment")
    lab: Mapped["Lab"] = relationship(back_populates="workstation_enrollments")
    creator: Mapped["AdminAccount"] = relationship(back_populates="created_workstation_enrollments")


class AdminSession(Base):
    __tablename__ = "admin_sessions"
    admin_session_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    admin_id: Mapped[str] = mapped_column(ForeignKey("admin_accounts.admin_id"), index=True)
    device_id: Mapped[str | None] = mapped_column(String(100), ForeignKey("devices.device_id"), index=True, nullable=True)
    client_identity: Mapped[str] = mapped_column(String(100), nullable=False, default="WORKSTATION")
    role: Mapped[str] = mapped_column(String(30), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="ACTIVE")


class AdminAccessEvent(Base):
    __tablename__ = "admin_access_events"
    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    device_id: Mapped[str | None] = mapped_column(String(100), ForeignKey("devices.device_id"), index=True, nullable=True)
    client_identity: Mapped[str] = mapped_column(String(100), nullable=False, default="WORKSTATION")
    pc_number: Mapped[str] = mapped_column(String(100), nullable=False)
    lab_name: Mapped[str] = mapped_column(String(255), nullable=False)
    attempted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    authorization_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    admin_id: Mapped[str | None] = mapped_column(ForeignKey("admin_accounts.admin_id"))
    role: Mapped[str | None] = mapped_column(String(30))


class AuthFailureRecord(Base):
    __tablename__ = "auth_failure_records"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(150), index=True, nullable=False)
    client_ip: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    client_identity: Mapped[str] = mapped_column(String(100), nullable=False)
    failed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    cleared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LabSchedule(Base):
    __tablename__ = "lab_schedules"
    schedule_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    lab_id: Mapped[str] = mapped_column(ForeignKey("labs.lab_id"), index=True)
    schedule_name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(String(1000))
    weekday: Mapped[int | None] = mapped_column(Integer)
    schedule_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    context: Mapped["LabScheduleContext | None"] = relationship(
        back_populates="schedule",
        cascade="all, delete-orphan",
        uselist=False,
    )


class LabScheduleContext(Base):
    __tablename__ = "lab_schedule_contexts"

    schedule_id: Mapped[str] = mapped_column(
        ForeignKey("lab_schedules.schedule_id", ondelete="CASCADE"),
        primary_key=True,
    )
    subject_name: Mapped[str | None] = mapped_column(String(255))
    subject_ref: Mapped[str | None] = mapped_column(String(100))
    batch_name: Mapped[str | None] = mapped_column(String(255))
    batch_ref: Mapped[str | None] = mapped_column(String(100))
    teacher_admin_id: Mapped[str | None] = mapped_column(
        ForeignKey("admin_accounts.admin_id"),
        index=True,
    )
    workstation_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("admin_accounts.admin_id"),
        index=True,
    )

    schedule: Mapped[LabSchedule] = relationship(back_populates="context")


class BrowserVisit(Base):
    __tablename__ = "browser_visits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.device_id"), index=True)
    lab_id: Mapped[str] = mapped_column(String(100), index=True)
    schedule_id: Mapped[str] = mapped_column(String(36))
    schedule_name: Mapped[str] = mapped_column(String(255))
    url: Mapped[str] = mapped_column(String(2048))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class MonitoringPolicy(Base):
    __tablename__ = "monitoring_policies"
    policy_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    lab_id: Mapped[str | None] = mapped_column(ForeignKey("labs.lab_id"), index=True)
    policy_name: Mapped[str] = mapped_column(String(255), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    effective_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    idle_threshold_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    minimum_confidence: Mapped[float | None] = mapped_column(Float)
    warning_duration_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    allowed_shutdown_start: Mapped[time | None] = mapped_column(Time)
    allowed_shutdown_end: Mapped[time | None] = mapped_column(Time)
    protected_workloads: Mapped[str] = mapped_column(String(2000), nullable=False, default="")
    restricted_applications: Mapped[str] = mapped_column(String(2000), nullable=False, default="")
    restricted_domains: Mapped[str] = mapped_column(String(2000), nullable=False, default="")
    enforce_restrictions: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    capture_full_url: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    privacy_excluded_domains: Mapped[str] = mapped_column(String(2000), nullable=False, default="", server_default="")
    web_retention_days: Mapped[int] = mapped_column(Integer, nullable=False, default=30, server_default="30")
    file_retention_days: Mapped[int] = mapped_column(Integer, nullable=False, default=30, server_default="30")
    presence_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[str] = mapped_column(String(36), ForeignKey("admin_accounts.admin_id"), nullable=False)


class WorkstationOverride(Base):
    __tablename__ = "workstation_overrides"
    override_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    device_id: Mapped[str] = mapped_column(String(100), ForeignKey("devices.device_id"), index=True)
    admin_session_id: Mapped[str] = mapped_column(String(36), ForeignKey("admin_sessions.admin_session_id"), nullable=False)
    reason: Mapped[str] = mapped_column(String(1000), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="ACTIVE")


class DecisionEvent(Base):
    __tablename__ = "decision_events"
    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    device_id: Mapped[str] = mapped_column(String(100), ForeignKey("devices.device_id"), index=True)
    device_session_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("device_sessions.session_id"), index=True)
    state: Mapped[str] = mapped_column(String(40), nullable=False)
    decision: Mapped[str] = mapped_column(String(40), nullable=False)
    reason: Mapped[str] = mapped_column(String(2000), nullable=False)
    policy_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("monitoring_policies.policy_id"))
    policy_version: Mapped[int | None] = mapped_column(Integer)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AdminLabAssignment(Base):
    __tablename__ = "admin_lab_assignments"
    __table_args__ = (UniqueConstraint("admin_id", "lab_id", name="uq_admin_lab_assignment"),)
    assignment_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    admin_id: Mapped[str] = mapped_column(ForeignKey("admin_accounts.admin_id"), index=True)
    lab_id: Mapped[str] = mapped_column(ForeignKey("labs.lab_id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class AuthorizationAuditEvent(Base):
    __tablename__ = "authorization_audit_events"
    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    admin_id: Mapped[str] = mapped_column(ForeignKey("admin_accounts.admin_id"), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(50), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(100), nullable=False)
    resource_lab_id: Mapped[str] = mapped_column(ForeignKey("labs.lab_id"), nullable=False)
    result: Mapped[str] = mapped_column(String(20), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AdminNotificationAcknowledgement(Base):
    __tablename__ = "admin_notification_acknowledgements"

    admin_id: Mapped[str] = mapped_column(ForeignKey("admin_accounts.admin_id"), primary_key=True)
    notification_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    acknowledged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ShutdownEvent(Base):
    __tablename__ = "shutdown_events"
    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    device_id: Mapped[str] = mapped_column(String(100), ForeignKey("devices.device_id"), index=True)
    device_session_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("device_sessions.session_id"), index=True)
    candidate_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    warning_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    countdown_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    reason: Mapped[str] = mapped_column(String(2000), nullable=False)
    policy_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("monitoring_policies.policy_id"))
    policy_version: Mapped[int | None] = mapped_column(Integer)
    cancellation_reason: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MaintenanceRecord(Base):
    __tablename__ = "maintenance_records"
    record_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    device_id: Mapped[str] = mapped_column(String(100), ForeignKey("devices.device_id"), index=True)
    issue_description: Mapped[str] = mapped_column(String(2000), nullable=False)
    maintenance_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    action_taken: Mapped[str] = mapped_column(String(2000), nullable=False)
    technician_identifier: Mapped[str] = mapped_column(String(255), nullable=False)
    resolution_status: Mapped[str] = mapped_column(String(50), nullable=False)
    next_maintenance_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class MaintenanceAuditEvent(Base):
    __tablename__ = "maintenance_audit_events"
    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    maintenance_record_id: Mapped[str] = mapped_column(String(36), ForeignKey("maintenance_records.record_id"), index=True)
    admin_id: Mapped[str] = mapped_column(String(36), ForeignKey("admin_accounts.admin_id"), index=True)
    resource_lab_id: Mapped[str] = mapped_column(String(100), ForeignKey("labs.lab_id"), index=True)
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Alert(Base):
    __tablename__ = "alerts"
    alert_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    device_id: Mapped[str | None] = mapped_column(String(100), ForeignKey("devices.device_id"), index=True, nullable=True)
    lab_id: Mapped[str | None] = mapped_column(String(100), ForeignKey("labs.lab_id"), index=True, nullable=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(String(2000), nullable=False)
    severity: Mapped[str] = mapped_column(String(20), nullable=False, default="INFO")
    category: Mapped[str] = mapped_column(String(50), nullable=False, default="System")
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="OPEN")
    source: Mapped[str] = mapped_column(String(100), nullable=False, default="System Monitor")
    system_decision: Mapped[str | None] = mapped_column(String(100), nullable=True)
    ai_assessment: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    acknowledged_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String(100), nullable=True)


class RestrictedApplication(Base):
    __tablename__ = "restricted_applications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    lab_id: Mapped[str | None] = mapped_column(ForeignKey("labs.lab_id"), nullable=True, index=True)
    process_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(100), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    created_by: Mapped[str] = mapped_column(ForeignKey("admin_accounts.admin_id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class SecurityEvent(Base):
    __tablename__ = "security_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.device_id"), nullable=False, index=True)
    lab_id: Mapped[str | None] = mapped_column(ForeignKey("labs.lab_id"), nullable=True, index=True)
    event_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(20), nullable=False)
    subject_username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    details: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), index=True)


class ActivityAttribution(Base):
    __tablename__ = "activity_attributions"
    __table_args__ = (
        UniqueConstraint("source_type", "source_event_id", name="uq_activity_attribution_source_event"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_type: Mapped[str] = mapped_column(String(40), nullable=False)
    source_event_id: Mapped[str] = mapped_column(String(36), nullable=False)
    event_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.device_id"), nullable=False, index=True)
    lab_id: Mapped[str | None] = mapped_column(ForeignKey("labs.lab_id"), nullable=True, index=True)
    schedule_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    schedule_name: Mapped[str | None] = mapped_column(String(255))
    attribution_status: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    subject_name: Mapped[str | None] = mapped_column(String(255))
    subject_ref: Mapped[str | None] = mapped_column(String(100))
    batch_name: Mapped[str | None] = mapped_column(String(255))
    batch_ref: Mapped[str | None] = mapped_column(String(100))
    teacher_admin_id: Mapped[str | None] = mapped_column(String(36), index=True)
    subject_username: Mapped[str | None] = mapped_column(String(255))
    details: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    severity: Mapped[str | None] = mapped_column(String(20))
    alert_id: Mapped[str | None] = mapped_column(ForeignKey("alerts.alert_id"), index=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class WorkstationSecurityEvent(Base):
    __tablename__ = "workstation_security_events"

    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.device_id"), index=True)
    kind: Mapped[str] = mapped_column(String(40))
    detail: Mapped[str] = mapped_column(String(255))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="INFO")
    windows_user: Mapped[str | None] = mapped_column(String(100))
    subject: Mapped[str | None] = mapped_column(String(255))
    action_taken: Mapped[str | None] = mapped_column(String(40))


class WorkstationCommand(Base):
    __tablename__ = "workstation_commands"
    command_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.device_id"), index=True)
    batch_id: Mapped[str] = mapped_column(String(36), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    message: Mapped[str | None] = mapped_column(String(500))
    issued_by: Mapped[str] = mapped_column(ForeignKey("admin_accounts.admin_id"))
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), index=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result: Mapped[str | None] = mapped_column(String(255))


class WorkstationHourlyUsage(Base):
    __tablename__ = "workstation_hourly_usage"
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.device_id"), primary_key=True)
    hour_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True, index=True)
    telemetry_samples: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cpu_total: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    cpu_max: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    memory_total: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    activity_samples: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    active_samples: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class RosterEntry(Base):
    __tablename__ = "roster_entries"
    schedule_id: Mapped[str] = mapped_column(ForeignKey("lab_schedules.schedule_id", ondelete="CASCADE"), primary_key=True)
    windows_user: Mapped[str] = mapped_column(String(100), primary_key=True)
    display_name: Mapped[str | None] = mapped_column(String(255))


class HelpRequest(Base):
    __tablename__ = "help_requests"
    request_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.device_id"), index=True)
    windows_user: Mapped[str | None] = mapped_column(String(100))
    message: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_by: Mapped[str | None] = mapped_column(ForeignKey("admin_accounts.admin_id"))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WorkstationVisionState(Base):
    """Latest webcam-derived signals for a PC. Frames stay on the workstation; only these numbers arrive."""
    __tablename__ = "workstation_vision_state"
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.device_id"), primary_key=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    camera_status: Mapped[str] = mapped_column(String(20))
    person_present: Mapped[bool | None] = mapped_column(Boolean)
    people_count: Mapped[int | None] = mapped_column(Integer)
    confidence: Mapped[float | None] = mapped_column(Float)
    model: Mapped[str | None] = mapped_column(String(80))
    present_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    absent_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CopilotConversation(Base):
    """Persistent administrator Copilot conversation scoped to a single owner account."""

    __tablename__ = "copilot_conversations"

    conversation_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    admin_id: Mapped[str] = mapped_column(
        ForeignKey("admin_accounts.admin_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="New conversation")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
        index=True,
    )

    messages: Mapped[list["CopilotMessage"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="CopilotMessage.sequence_index",
    )


class CopilotMessage(Base):
    """Individual ordered turn inside a persistent Copilot conversation."""

    __tablename__ = "copilot_messages"

    message_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("copilot_conversations.conversation_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sequence_index: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str | None] = mapped_column(String(30), nullable=True)
    actions_json: Mapped[list[dict[str, object]]] = mapped_column(JSON, nullable=False, default=list)
    sources_json: Mapped[list[dict[str, object]]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )

    conversation: Mapped["CopilotConversation"] = relationship(back_populates="messages")
