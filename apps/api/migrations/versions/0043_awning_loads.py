"""Awnings: motor load and voltage of every run

Revision ID: 0043
Revises: 0042
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0043"
down_revision = "0042"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "awning_loads",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("awning", sa.String(16), nullable=False),
        sa.Column("direction", sa.String(8), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("seconds", sa.Float(), nullable=False),
        sa.Column("data", postgresql.JSONB(), nullable=False),
        sa.UniqueConstraint("awning", "started_at", name="uq_awning_loads_run"),
    )


def downgrade() -> None:
    op.drop_table("awning_loads")
