"""Awnings: state, movements, events, calibration and the (unused) command log

Revision ID: 0039
Revises: 0038
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None

J = postgresql.JSONB()


def ts(name: str, nullable: bool = False, **kw) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable, **kw)


def user() -> sa.Column:
    return sa.Column("user_id", sa.Uuid(), sa.ForeignKey("core_users.id", ondelete="SET NULL"), nullable=True)


def upgrade() -> None:
    op.create_table(
        "awning_state",
        sa.Column("key", sa.String(16), primary_key=True),
        sa.Column("data", J, nullable=False),
        sa.Column("wizard", J, nullable=True),
        ts("updated_at", server_default=sa.func.now()),
    )
    op.create_table(
        "awning_movements",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("awning", sa.String(16), nullable=False, index=True),
        sa.Column("direction", sa.String(8), nullable=False),
        ts("started_at", index=True),
        ts("ended_at"),
        sa.Column("seconds", sa.Float(), nullable=True),
        sa.Column("from_position", sa.Float(), nullable=True),
        sa.Column("to_position", sa.Float(), nullable=True),
        sa.Column("confidence", sa.String(12), nullable=False),
        sa.Column("start_known", sa.Boolean(), nullable=False),
        sa.Column("end_known", sa.Boolean(), nullable=False),
    )
    op.create_table(
        "awning_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        ts("at", index=True),
        sa.Column("awning", sa.String(16), nullable=True),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("data", J, nullable=False),
        user(),
    )
    op.create_table(
        "awning_calibration_cycles",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("awning", sa.String(16), nullable=False, index=True),
        sa.Column("session_id", sa.String(36), nullable=False),
        sa.Column("direction", sa.String(8), nullable=False),
        sa.Column("seconds", sa.Float(), nullable=False),
        sa.Column("parts", sa.Integer(), nullable=False),
        ts("at"),
        user(),
    )
    op.create_table(
        "awning_profiles",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("awning", sa.String(16), nullable=False, index=True),
        sa.Column("direction", sa.String(8), nullable=False),
        sa.Column("seconds", sa.Float(), nullable=False),
        sa.Column("samples", sa.Integer(), nullable=False),
        sa.Column("spread", sa.Float(), nullable=False),
        sa.Column("quality", sa.String(16), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        ts("created_at"),
        user(),
    )
    # For Phase 2. Nothing writes to it: there is no awning command in this version.
    op.create_table(
        "awning_commands",
        sa.Column("id", sa.Uuid(), primary_key=True),
        ts("at", index=True),
        sa.Column("awning", sa.String(16), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("outcome", sa.String(24), nullable=False),
        sa.Column("detail", J, nullable=False),
        user(),
    )


def downgrade() -> None:
    for t in ("awning_commands", "awning_profiles", "awning_calibration_cycles", "awning_events", "awning_movements", "awning_state"):
        op.drop_table(t)
