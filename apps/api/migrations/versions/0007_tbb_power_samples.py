"""tbb power samples

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-14 21:00:00
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')


def upgrade() -> None:
    op.create_table('tbb_samples',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('device_key', sa.String(length=24), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('values', JSON, nullable=False),
    sa.Column('units', JSON, nullable=False),
    sa.Column('source', sa.String(length=16), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_tbb_samples'))
    )
    op.create_index('ix_tbb_samples_device_at', 'tbb_samples', ['device_key', 'at'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_tbb_samples_device_at', table_name='tbb_samples')
    op.drop_table('tbb_samples')
