"""network: time zone timeline for usage days, and a traffic checkpoint that survives archive retention

net_usage_zones records the RV's time zone over time, so days, months and billing cycles follow the zone
the RV was in. The traffic import checkpoint moves from SQLite rowid (which VACUUM may renumber after old
rows are deleted) to the newest imported interval time; it starts from what Postgres already holds.

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-21 17:00:00
"""
from alembic import op
import sqlalchemy as sa

revision = '0024'
down_revision = '0023'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('net_usage_zones',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('effective_from', sa.DateTime(timezone=True), nullable=False),
        sa.Column('tz', sa.String(64), nullable=False),
        sa.Column('source', sa.String(24), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_net_usage_zones')),
        sa.UniqueConstraint('effective_from', name=op.f('uq_net_usage_zones_effective_from')))
    # Every row up to the old rowid checkpoint is in Postgres, and later rows are recent, so continuing from
    # the newest stored interval (the importer re-reads a window before it) misses nothing.
    op.execute("""
        INSERT INTO net_archive_checkpoints (router_id, stream, position, updated_at)
        SELECT c.router_id, 'traffic_ts',
               COALESCE((SELECT EXTRACT(EPOCH FROM MAX(i.interval_ts))::bigint FROM net_device_intervals i
                         WHERE i.router_id = c.router_id), 0), now()
        FROM net_archive_checkpoints c WHERE c.stream = 'traffic'
        ON CONFLICT DO NOTHING""")
    op.execute("DELETE FROM net_archive_checkpoints WHERE stream = 'traffic'")


def downgrade() -> None:
    op.execute("DELETE FROM net_archive_checkpoints WHERE stream = 'traffic_ts'")
    op.drop_table('net_usage_zones')
