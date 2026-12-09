"""Add persistent Copilot conversation and message history tables.

Revision ID: b9e5c2d1f4a0
Revises: a8d4f1c2e903
Create Date: 2026-12-09
"""

from alembic import op
import sqlalchemy as sa


revision = "b9e5c2d1f4a0"
down_revision = "a8d4f1c2e903"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "copilot_conversations",
        sa.Column("conversation_id", sa.String(length=36), nullable=False),
        sa.Column("admin_id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False, server_default="New conversation"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["admin_id"], ["admin_accounts.admin_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("conversation_id"),
    )
    op.create_index("ix_copilot_conversations_admin_id", "copilot_conversations", ["admin_id"])
    op.create_index("ix_copilot_conversations_created_at", "copilot_conversations", ["created_at"])
    op.create_index("ix_copilot_conversations_updated_at", "copilot_conversations", ["updated_at"])

    op.create_table(
        "copilot_messages",
        sa.Column("message_id", sa.String(length=36), nullable=False),
        sa.Column("conversation_id", sa.String(length=36), nullable=False),
        sa.Column("sequence_index", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("source", sa.String(length=30), nullable=True),
        sa.Column("actions_json", sa.JSON(), nullable=False),
        sa.Column("sources_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["conversation_id"], ["copilot_conversations.conversation_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("message_id"),
    )
    op.create_index("ix_copilot_messages_conversation_id", "copilot_messages", ["conversation_id"])
    op.create_index("ix_copilot_messages_created_at", "copilot_messages", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_copilot_messages_created_at", table_name="copilot_messages")
    op.drop_index("ix_copilot_messages_conversation_id", table_name="copilot_messages")
    op.drop_table("copilot_messages")
    op.drop_index("ix_copilot_conversations_updated_at", table_name="copilot_conversations")
    op.drop_index("ix_copilot_conversations_created_at", table_name="copilot_conversations")
    op.drop_index("ix_copilot_conversations_admin_id", table_name="copilot_conversations")
    op.drop_table("copilot_conversations")
