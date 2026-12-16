"""dashboard half-width cards; stay hookups become Power / Water / Sewer switches

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-16 18:30:00
"""
import json

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0017'
down_revision = '0016'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('cc_layouts', sa.Column('half', postgresql.JSONB(), nullable=True))
    # Free-text hookups ("50A", "water", "sewer", "full hookup") -> the three switches.
    from rvcc.modules.reservations.models import normalize_hookups
    conn = op.get_bind()
    for sid, hookups in conn.execute(sa.text("SELECT id, hookups FROM res_stays")).all():
        raw = hookups if isinstance(hookups, list) else json.loads(hookups or "[]")
        new = normalize_hookups(raw)
        if new != raw:
            conn.execute(sa.text("UPDATE res_stays SET hookups = CAST(:h AS JSONB) WHERE id = :id"),
                         {"h": json.dumps(new), "id": sid})


def downgrade() -> None:
    op.drop_column('cc_layouts', 'half')
