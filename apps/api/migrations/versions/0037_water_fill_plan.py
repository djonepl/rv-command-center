"""Water: the plan of a freshwater fill (starting level, target in gallons, pause) and the level it ended with

Revision ID: 0037
Revises: 0035
"""

import sqlalchemy as sa
from alembic import op

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)
COLUMNS = (("start_from", sa.String(length=8)), ("target_gallons", sa.Float()), ("counter_start", sa.Float()), ("flow_avg", sa.Float()),
           ("flow_avg_at", TS), ("paused_at", TS), ("reached_at", TS), ("notice_at", TS), ("est_end_pct", sa.Float()))


def upgrade() -> None:
    for name, kind in COLUMNS:
        op.add_column("water_fills", sa.Column(name, kind, nullable=True))


def downgrade() -> None:
    for name, _ in reversed(COLUMNS):
        op.drop_column("water_fills", name)
