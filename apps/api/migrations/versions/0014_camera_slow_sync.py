"""cameras: wait up to 360 s for Blink to deliver a captured image; separate state and image checks

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-15 18:30:00
"""
import json

from alembic import op
import sqlalchemy as sa

revision = '0014'
down_revision = '0013'
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    # Running out of time is no longer a failure: the regular refresh keeps looking for the image.
    conn.execute(sa.text("UPDATE camera_snapshots SET capture_result = 'awaiting_snapshot', "
                         "capture_message = 'Waiting for updated snapshot' WHERE capture_result = 'no_new_image'"))
    row = conn.execute(sa.text("SELECT settings FROM core_modules WHERE id = 'cameras'")).first()
    if row is None or not row[0]:
        return
    settings = row[0] if isinstance(row[0], dict) else json.loads(row[0])
    if settings.get("capture_timeout_seconds") in (None, 90, 120):  # earlier defaults; Blink can take minutes
        settings["capture_timeout_seconds"] = 360
    settings.pop("capture_poll_seconds", None)  # replaced by separate state and image check intervals
    conn.execute(sa.text("UPDATE core_modules SET settings = CAST(:s AS JSONB) WHERE id = 'cameras'"),
                 {"s": json.dumps(settings)})


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(sa.text("UPDATE camera_snapshots SET capture_result = 'no_new_image' WHERE capture_result = 'awaiting_snapshot'"))
