"""compass: level/on-off history and the floorplan image

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-15 01:00:00
"""
from alembic import op
import sqlalchemy as sa

revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('compass_samples',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('device_key', sa.String(length=32), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('value', sa.Float(), nullable=True),
    sa.Column('source', sa.String(length=16), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_compass_samples'))
    )
    op.create_index('ix_compass_samples_device_at', 'compass_samples', ['device_key', 'at'], unique=False)
    op.create_table('compass_floorplan',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('content_type', sa.String(length=32), nullable=False),
    sa.Column('data', sa.LargeBinary(), nullable=False),
    sa.Column('width', sa.Integer(), nullable=False),
    sa.Column('height', sa.Integer(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_compass_floorplan'))
    )


def downgrade() -> None:
    op.drop_table('compass_floorplan')
    op.drop_index('ix_compass_samples_device_at', table_name='compass_samples')
    op.drop_table('compass_samples')
