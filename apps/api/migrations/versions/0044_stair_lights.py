"""the stair lights as one light in the lighting registry

Adds light.stair_lights with its three steps, its 50 % limit and its override timer. Entries that already exist for the
same Home Assistant lights are merged into it, so nothing is listed twice. Nothing is written to any device.

Revision ID: 0044
Revises: 0043
Create Date: 2026-12-31 21:40:00
"""
import json

import sqlalchemy as sa
from alembic import op

revision = '0044'
down_revision = '0043'
branch_labels = None
depends_on = None


def upgrade() -> None:
    from rvcc.modules.compass.stairs import merge

    conn = op.get_bind()
    row = conn.execute(sa.text("SELECT settings FROM core_modules WHERE id = 'compass'")).first()
    if row is None or not row[0]:
        return  # not set up yet: the built-in defaults (which include the stair lights) apply on first start
    settings = merge(row[0] if isinstance(row[0], dict) else json.loads(row[0]))
    conn.execute(sa.text("UPDATE core_modules SET settings = CAST(:s AS JSONB) WHERE id = 'compass'"),
                 {"s": json.dumps(settings)})


def downgrade() -> None:
    pass
