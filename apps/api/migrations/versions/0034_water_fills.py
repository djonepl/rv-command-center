"""water: freshwater tank fills

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-30 00:00:00
"""
from alembic import op
import sqlalchemy as sa

revision = '0034'
down_revision = '0033'
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table('water_fills',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('source', sa.String(length=16), nullable=False),
    sa.Column('started_at', TS, nullable=False),
    sa.Column('ended_at', TS, nullable=True),
    sa.Column('ended_by', sa.String(length=16), nullable=True),
    sa.Column('start_pct', sa.Float(), nullable=True),
    sa.Column('end_pct', sa.Float(), nullable=True),
    sa.Column('target_pct', sa.Float(), nullable=True),
    sa.Column('capacity_gal', sa.Float(), nullable=True),
    sa.Column('step_pct', sa.Float(), nullable=True),
    sa.Column('step_gallons', sa.Float(), nullable=True),
    sa.Column('created_by', sa.Uuid(), nullable=True),
    sa.ForeignKeyConstraint(['created_by'], ['core_users.id'], name=op.f('fk_water_fills_created_by_core_users'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_water_fills'))
    )
    op.create_index(op.f('ix_water_fills_started_at'), 'water_fills', ['started_at'], unique=False)
    op.create_index('ux_water_fills_active', 'water_fills', ['status'], unique=True, postgresql_where=sa.text("status = 'active'"))
    for col in ('before_fill_gallons', 'before_fill_seconds'):
        op.add_column('water_sessions', sa.Column(col, sa.Float(), server_default='0', nullable=False))
    for table in ('water_sessions', 'water_intake'):
        op.add_column(table, sa.Column('fill_id', sa.Uuid(), nullable=True))
        op.create_index(op.f(f'ix_{table}_fill_id'), table, ['fill_id'], unique=False)
        op.create_foreign_key(op.f(f'fk_{table}_fill_id_water_fills'), table, 'water_fills', ['fill_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    for table in ('water_intake', 'water_sessions'):
        op.drop_constraint(op.f(f'fk_{table}_fill_id_water_fills'), table, type_='foreignkey')
        op.drop_index(op.f(f'ix_{table}_fill_id'), table_name=table)
        op.drop_column(table, 'fill_id')
    op.drop_column('water_sessions', 'before_fill_seconds')
    op.drop_column('water_sessions', 'before_fill_gallons')
    op.drop_table('water_fills')
