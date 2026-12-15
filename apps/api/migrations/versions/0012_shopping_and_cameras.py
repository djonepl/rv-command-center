"""shopping: list cache; cameras: snapshots

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-15 15:00:00
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0012'
down_revision = '0011'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('shopping_cache',
    sa.Column('key', sa.String(length=300), nullable=False),
    sa.Column('data', postgresql.JSONB(), nullable=False),
    sa.Column('fetched_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_attempt_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_error', sa.String(length=500), nullable=True),
    sa.Column('last_error_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('key', name=op.f('pk_shopping_cache'))
    )
    op.create_table('camera_snapshots',
    sa.Column('entity_id', sa.String(length=255), nullable=False),
    sa.Column('content_type', sa.String(length=32), nullable=True),
    sa.Column('data', sa.LargeBinary(), nullable=True),
    sa.Column('sha256', sa.String(length=64), nullable=True),
    sa.Column('width', sa.Integer(), nullable=True),
    sa.Column('height', sa.Integer(), nullable=True),
    sa.Column('thumbnail_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('retrieved_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('image_changed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('capture_requested_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('capture_finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('capture_result', sa.String(length=24), nullable=True),
    sa.Column('capture_message', sa.String(length=300), nullable=True),
    sa.Column('last_error', sa.String(length=500), nullable=True),
    sa.Column('last_error_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('entity_id', name=op.f('pk_camera_snapshots'))
    )


def downgrade() -> None:
    op.drop_table('camera_snapshots')
    op.drop_table('shopping_cache')
