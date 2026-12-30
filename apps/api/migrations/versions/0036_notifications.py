"""Notifications: recipients, notifications and how each was delivered

Revision ID: 0036
Revises: 0035
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None

J = postgresql.JSONB()


def ts(name: str, nullable: bool = True, **kw) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable, **kw)


def upgrade() -> None:
    op.create_table(
        "notifications_recipients",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("core_users.id", ondelete="CASCADE"), nullable=True, unique=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("push", sa.Boolean(), nullable=False),
        sa.Column("in_app", sa.Boolean(), nullable=False),
        sa.Column("devices", J, nullable=False),
        sa.Column("categories", J, nullable=False),
        sa.Column("quiet_hours", sa.Boolean(), nullable=False),
        sa.Column("quiet_start", sa.String(5), nullable=False),
        sa.Column("quiet_end", sa.String(5), nullable=False),
        sa.Column("quiet_allow", sa.String(16), nullable=False),
        ts("created_at", False),
    )
    op.create_table(
        "notifications_items",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("key", sa.String(200), nullable=False),
        sa.Column("group_key", sa.String(200), nullable=True),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("module", sa.String(64), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("event_id", sa.String(80), nullable=True),
        sa.Column("alert_id", sa.Uuid(), nullable=True),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("values", J, nullable=False),
        sa.Column("written", J, nullable=False),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("url", sa.String(300), nullable=True),
        sa.Column("state", sa.String(16), nullable=False),
        ts("created_at", False),
        ts("expires_at"),
        sa.Column("repeat_seconds", sa.Integer(), nullable=True),
        sa.Column("ack_stops", sa.Boolean(), nullable=False),
        ts("next_at"),
        ts("last_at"),
        sa.Column("rounds", sa.Integer(), nullable=False),
        sa.Column("suppressed", sa.Integer(), nullable=False),
        ts("ended_at"),
        sa.Column("end_reason", sa.String(200), nullable=True),
        ts("acknowledged_at"),
        sa.Column("acknowledged_by", sa.Uuid(), sa.ForeignKey("core_users.id", ondelete="SET NULL"), nullable=True),
    )
    for c in ("key", "group_key", "alert_id", "state", "created_at", "next_at"):
        op.create_index(f"ix_notifications_items_{c}", "notifications_items", [c])
    op.create_index("uq_notifications_items_active", "notifications_items", ["key"], unique=True, postgresql_where=sa.text("state = 'active'"))
    op.create_table(
        "notifications_deliveries",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("item_id", sa.Uuid(), sa.ForeignKey("notifications_items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("round", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("recipient_id", sa.Uuid(), nullable=True),
        sa.Column("recipient_name", sa.String(80), nullable=False),
        sa.Column("device", J, nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("detail", sa.String(500), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        ts("created_at", False),
        ts("next_attempt_at"),
        ts("finished_at"),
        ts("opened_at"),
        sa.Column("offline", sa.Boolean(), nullable=False),
        sa.Column("fallback", sa.Boolean(), nullable=False),
        sa.Column("spoken_ids", J, nullable=False),
    )
    for c in ("item_id", "status", "created_at"):
        op.create_index(f"ix_notifications_deliveries_{c}", "notifications_deliveries", [c])


def downgrade() -> None:
    op.drop_table("notifications_deliveries")
    op.drop_table("notifications_items")
    op.drop_table("notifications_recipients")
