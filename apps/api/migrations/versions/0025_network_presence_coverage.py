"""network: device presence, monitoring coverage, connection history, plan offsets and billing time zone

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-21 18:00:00
"""
from alembic import op
import sqlalchemy as sa

revision = '0025'
down_revision = '0024'
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    for name, col in (('last_activity_at', TS), ('last_identity_at', TS), ('router_online', sa.Boolean()),
                      ('router_seen_at', TS)):
        op.add_column('net_devices', sa.Column(name, col, nullable=True))
    op.create_table('net_coverage_hourly',
        sa.Column('router_id', sa.String(64), nullable=False),
        sa.Column('hour', TS, nullable=False),
        sa.Column('covered_s', sa.Float(), nullable=False),
        sa.PrimaryKeyConstraint('router_id', 'hour', name=op.f('pk_net_coverage_hourly')))
    op.create_table('net_wan_changes',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('at', TS, nullable=False),
        sa.Column('from_name', sa.String(60), nullable=True),
        sa.Column('from_provider', sa.String(16), nullable=True),
        sa.Column('to_name', sa.String(60), nullable=True),
        sa.Column('to_provider', sa.String(16), nullable=True),
        sa.Column('kind', sa.String(16), nullable=False),
        sa.Column('reason', sa.String(200), nullable=False),
        sa.Column('carrier', sa.String(40), nullable=True),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_net_wan_changes')))
    op.create_index(op.f('ix_net_wan_changes_at'), 'net_wan_changes', ['at'])
    op.add_column('net_data_plans', sa.Column('initial_used_gb', sa.Float(), nullable=True))
    op.add_column('net_data_plans', sa.Column('initial_used_cycle', sa.Date(), nullable=True))
    op.add_column('net_data_plans', sa.Column('billing_tz', sa.String(64), nullable=False, server_default=''))
    # Coverage from the raw WAN samples still kept (7 days by default): each gap of up to 10 minutes
    # between consecutive samples counts, credited to the hour of the later sample.
    op.execute("""
        INSERT INTO net_coverage_hourly (router_id, hour, covered_s)
        SELECT router_id, date_trunc('hour', t, 'UTC'), SUM(gap)
        FROM (SELECT router_id, t, EXTRACT(EPOCH FROM t - LAG(t) OVER (PARTITION BY router_id ORDER BY t)) AS gap
              FROM (SELECT DISTINCT router_id, sample_ts AS t FROM net_wan_samples) s) g
        WHERE gap > 0 AND gap <= 600
        GROUP BY router_id, date_trunc('hour', t, 'UTC')""")
    # Last activity from the intervals still kept, last identity sighting from last_seen
    op.execute("""
        UPDATE net_devices d SET last_activity_at = a.t
        FROM (SELECT device_id, MAX(interval_ts) AS t FROM net_device_intervals
              WHERE device_id IS NOT NULL AND sent_bytes + received_bytes >= 1000 GROUP BY device_id) a
        WHERE a.device_id = d.id""")
    op.execute("UPDATE net_devices SET last_identity_at = last_seen")


def downgrade() -> None:
    for c in ('billing_tz', 'initial_used_cycle', 'initial_used_gb'):
        op.drop_column('net_data_plans', c)
    op.drop_index(op.f('ix_net_wan_changes_at'), table_name='net_wan_changes')
    op.drop_table('net_wan_changes')
    op.drop_table('net_coverage_hourly')
    for c in ('router_seen_at', 'router_online', 'last_identity_at', 'last_activity_at'):
        op.drop_column('net_devices', c)
