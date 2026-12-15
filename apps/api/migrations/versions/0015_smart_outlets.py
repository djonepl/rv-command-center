"""outlets: countdown timers and schedule runs

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-15 21:00:00
"""
from alembic import op
import sqlalchemy as sa

revision = '0015'
down_revision = '0014'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('outlets_timers',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('outlet_key', sa.String(length=32), nullable=False),
    sa.Column('action', sa.String(length=8), nullable=False),
    sa.Column('due_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('result', sa.String(length=300), nullable=True),
    sa.Column('created_by', sa.Uuid(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['created_by'], ['core_users.id'], name=op.f('fk_outlets_timers_created_by_core_users'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_outlets_timers'))
    )
    op.create_index(op.f('ix_outlets_timers_outlet_key'), 'outlets_timers', ['outlet_key'], unique=False)
    op.create_index(op.f('ix_outlets_timers_due_at'), 'outlets_timers', ['due_at'], unique=False)
    op.create_index(op.f('ix_outlets_timers_status'), 'outlets_timers', ['status'], unique=False)
    op.create_table('outlets_runs',
    sa.Column('key', sa.String(length=80), nullable=False),
    sa.Column('last_run_on', sa.Date(), nullable=True),
    sa.Column('last_run_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_result', sa.String(length=300), nullable=True),
    sa.PrimaryKeyConstraint('key', name=op.f('pk_outlets_runs'))
    )


def downgrade() -> None:
    op.drop_table('outlets_runs')
    op.drop_index(op.f('ix_outlets_timers_status'), table_name='outlets_timers')
    op.drop_index(op.f('ix_outlets_timers_due_at'), table_name='outlets_timers')
    op.drop_index(op.f('ix_outlets_timers_outlet_key'), table_name='outlets_timers')
    op.drop_table('outlets_timers')
