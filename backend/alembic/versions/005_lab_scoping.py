"""Add normalized laboratories and administrator laboratory scoping."""
from alembic import op
import sqlalchemy as sa

revision = "005_lab_scoping"
down_revision = "004_phase5_decision_engine"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "labs",
        sa.Column("lab_id", sa.String(100), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False, unique=True),
        sa.Column("description", sa.String(1000)),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.execute("INSERT INTO labs (lab_id, name, active) SELECT DISTINCT lab_name, lab_name, TRUE FROM devices")
    op.execute("INSERT INTO labs (lab_id, name, active) SELECT DISTINCT lab_id, lab_id, TRUE FROM lab_schedules WHERE lab_id NOT IN (SELECT lab_id FROM labs)")
    with op.batch_alter_table("devices") as batch:
        batch.add_column(sa.Column("lab_id", sa.String(100), nullable=True))
        batch.create_foreign_key("fk_devices_lab_id", "labs", ["lab_id"], ["lab_id"])
    op.execute("UPDATE devices SET lab_id = lab_name")
    op.create_index("ix_devices_lab_id", "devices", ["lab_id"])
    with op.batch_alter_table("lab_schedules") as batch:
        batch.create_foreign_key("fk_lab_schedules_lab_id", "labs", ["lab_id"], ["lab_id"])
    with op.batch_alter_table("monitoring_policies") as batch:
        batch.add_column(sa.Column("lab_id", sa.String(100), nullable=True))
        batch.create_foreign_key("fk_monitoring_policies_lab_id", "labs", ["lab_id"], ["lab_id"])
    op.create_index("ix_monitoring_policies_lab_id", "monitoring_policies", ["lab_id"])
    op.create_table(
        "admin_lab_assignments",
        sa.Column("assignment_id", sa.String(36), primary_key=True),
        sa.Column("admin_id", sa.String(36), sa.ForeignKey("admin_accounts.admin_id"), nullable=False),
        sa.Column("lab_id", sa.String(100), sa.ForeignKey("labs.lab_id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.UniqueConstraint("admin_id", "lab_id", name="uq_admin_lab_assignment"),
    )
    op.create_index("ix_admin_lab_assignments_admin_id", "admin_lab_assignments", ["admin_id"])
    op.create_index("ix_admin_lab_assignments_lab_id", "admin_lab_assignments", ["lab_id"])
    op.create_table(
        "authorization_audit_events",
        sa.Column("event_id", sa.String(36), primary_key=True),
        sa.Column("admin_id", sa.String(36), sa.ForeignKey("admin_accounts.admin_id"), nullable=False),
        sa.Column("resource_type", sa.String(50), nullable=False),
        sa.Column("resource_id", sa.String(100), nullable=False),
        sa.Column("resource_lab_id", sa.String(100), sa.ForeignKey("labs.lab_id"), nullable=False),
        sa.Column("result", sa.String(20), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_authorization_audit_events_admin_id", "authorization_audit_events", ["admin_id"])


def downgrade() -> None:
    op.drop_table("authorization_audit_events")
    op.drop_table("admin_lab_assignments")
    op.drop_index("ix_monitoring_policies_lab_id", table_name="monitoring_policies")
    with op.batch_alter_table("monitoring_policies") as batch:
        batch.drop_constraint("fk_monitoring_policies_lab_id", type_="foreignkey")
        batch.drop_column("lab_id")
    with op.batch_alter_table("lab_schedules") as batch:
        batch.drop_constraint("fk_lab_schedules_lab_id", type_="foreignkey")
    op.drop_index("ix_devices_lab_id", table_name="devices")
    with op.batch_alter_table("devices") as batch:
        batch.drop_constraint("fk_devices_lab_id", type_="foreignkey")
        batch.drop_column("lab_id")
    op.drop_table("labs")