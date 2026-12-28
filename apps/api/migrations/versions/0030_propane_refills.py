"""propane: refill log with prices, and the state of spare tanks without a sensor

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-28 16:00:00
"""
from alembic import op
import sqlalchemy as sa

revision = '0030'
down_revision = '0029'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('propane_refills',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('tank_key', sa.String(length=24), nullable=False),
    sa.Column('tank_name', sa.String(length=60), nullable=False),
    sa.Column('filled_on', sa.Date(), nullable=False),
    sa.Column('gallons', sa.Float(), nullable=True),
    sa.Column('cost', sa.Numeric(precision=10, scale=2), nullable=True),
    sa.Column('place', sa.String(length=120), nullable=False),
    sa.Column('notes', sa.Text(), nullable=False),
    sa.Column('created_by', sa.Uuid(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['created_by'], ['core_users.id'], name=op.f('fk_propane_refills_created_by_core_users'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_propane_refills'))
    )
    op.create_index(op.f('ix_propane_refills_filled_on'), 'propane_refills', ['filled_on'], unique=False)
    op.create_table('propane_spare_state',
    sa.Column('tank_key', sa.String(length=24), nullable=False),
    sa.Column('state', sa.String(length=16), nullable=False),
    sa.Column('since', sa.Date(), nullable=False),
    sa.PrimaryKeyConstraint('tank_key', name=op.f('pk_propane_spare_state'))
    )


def downgrade() -> None:
    op.drop_table('propane_spare_state')
    op.drop_index(op.f('ix_propane_refills_filled_on'), table_name='propane_refills')
    op.drop_table('propane_refills')
