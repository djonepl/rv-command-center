"""cameras: confirmed-capture time, where the image time comes from; 120 s capture verification

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-15 17:40:00
"""
import json

from alembic import op
import sqlalchemy as sa

revision = '0013'
down_revision = '0012'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('camera_snapshots', sa.Column('capture_confirmed_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('camera_snapshots', sa.Column('image_time_source', sa.String(length=16), nullable=True))
    op.add_column('camera_snapshots', sa.Column('capture_detail', sa.String(length=300), nullable=True))
    conn = op.get_bind()
    # Old states from 0.15.0 mean the same as the new ones.
    conn.execute(sa.text("UPDATE camera_snapshots SET capture_result = 'confirmed' WHERE capture_result = 'new_image'"))
    conn.execute(sa.text("UPDATE camera_snapshots SET capture_result = 'rejected' WHERE capture_result = 'failed'"))
    conn.execute(sa.text("UPDATE camera_snapshots SET capture_result = 'no_new_image' WHERE capture_result = 'pending'"))
    row = conn.execute(sa.text("SELECT settings FROM core_modules WHERE id = 'cameras'")).first()
    if row is None or not row[0]:
        return
    settings = row[0] if isinstance(row[0], dict) else json.loads(row[0])
    if settings.get("capture_timeout_seconds") in (None, 90):  # the 0.15.0 default; Blink can take longer
        settings["capture_timeout_seconds"] = 120
    settings.setdefault("capture_request_timeout_seconds", 120)
    conn.execute(sa.text("UPDATE core_modules SET settings = CAST(:s AS JSONB) WHERE id = 'cameras'"),
                 {"s": json.dumps(settings)})


def downgrade() -> None:
    op.drop_column('camera_snapshots', 'capture_detail')
    op.drop_column('camera_snapshots', 'image_time_source')
    op.drop_column('camera_snapshots', 'capture_confirmed_at')
