"""Household presence: people, their phones, the current state and what happened

Revision ID: 0042
Revises: 0041
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0042"
down_revision = "0041"
branch_labels = None
depends_on = None

AT = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "presence_people",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("core_users.id", ondelete="SET NULL"), nullable=True, unique=True),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("private", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", AT, nullable=False),
    )
    op.create_table(
        "presence_devices",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("person_id", sa.Uuid(), sa.ForeignKey("presence_people.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("macs", postgresql.JSONB(), nullable=False),
        sa.Column("tracker", sa.String(255), nullable=True),
        sa.Column("counts", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("state", sa.String(16), nullable=False, server_default="unknown"),
        sa.Column("seen_since", AT, nullable=True),
        sa.Column("last_seen_at", AT, nullable=True),
        sa.Column("last_source", sa.String(16), nullable=True),
        sa.Column("link", sa.String(16), nullable=True),
        sa.Column("arrived_at", AT, nullable=True),
        sa.Column("departed_at", AT, nullable=True),
        sa.Column("hostname", sa.String(80), nullable=True),
        sa.Column("new_mac", sa.String(17), nullable=True),
    )
    op.create_table(
        "presence_state",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("since", AT, nullable=True),
        sa.Column("evaluated_at", AT, nullable=True),
        sa.Column("data", postgresql.JSONB(), nullable=False),
    )
    op.create_table(
        "presence_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("at", AT, nullable=False, index=True),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("person_id", sa.Uuid(), sa.ForeignKey("presence_people.id", ondelete="CASCADE"), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("detail", postgresql.JSONB(), nullable=False),
    )


def downgrade() -> None:
    for t in ("presence_events", "presence_state", "presence_devices", "presence_people"):
        op.drop_table(t)
