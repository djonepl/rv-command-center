"""smart devices: no automatic "left open" alert for doors and hatches (Lukas, 2026-12-19)

Clears a stored left_open_minutes so the old type default (hatch 10 min, refrigerator 2 min) stops raising and
announcing an open alert. A left-open time can still be set per device, and custom alert rules still work.

Revision ID: 0021
Revises: 0020
"""
from alembic import op

revision = '0021'
down_revision = '0020'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE smart_devices SET config = config - 'left_open_minutes' WHERE config ? 'left_open_minutes'")


def downgrade() -> None:
    pass
