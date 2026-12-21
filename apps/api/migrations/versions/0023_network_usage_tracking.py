"""network: WAN counter accounting, per-device traffic, data plans and archive import status

Tables for importing the independent network archive (SQLite, read-only): WAN counter state, raw samples, hourly and daily
totals; devices, IP history, BandwidthD intervals (unique per router + IP + interval), hourly and daily
device totals; import status and checkpoints; Starlink / Cellular data plans. Existing tables are untouched.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-21 16:00:00
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0023'
down_revision = '0022'
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')
TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table('net_wan_state',
        sa.Column('router_id', sa.String(64), nullable=False),
        sa.Column('interface', sa.String(32), nullable=False),
        sa.Column('boot_id', sa.String(64), nullable=False),
        sa.Column('sample_ts', TS, nullable=False),
        sa.Column('rx_bytes', sa.BigInteger(), nullable=False),
        sa.Column('tx_bytes', sa.BigInteger(), nullable=False),
        sa.Column('rx_errors', sa.BigInteger(), nullable=False),
        sa.Column('tx_errors', sa.BigInteger(), nullable=False),
        sa.Column('state', sa.String(16), nullable=False),
        sa.Column('rx_bps', sa.Float(), nullable=True),
        sa.Column('tx_bps', sa.Float(), nullable=True),
        sa.Column('updated_at', TS, server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('router_id', 'interface', name=op.f('pk_net_wan_state')))
    op.create_table('net_wan_samples',
        sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('router_id', sa.String(64), nullable=False),
        sa.Column('interface', sa.String(32), nullable=False),
        sa.Column('sample_ts', TS, nullable=False),
        sa.Column('boot_id', sa.String(64), nullable=False),
        sa.Column('rx_bytes', sa.BigInteger(), nullable=False),
        sa.Column('tx_bytes', sa.BigInteger(), nullable=False),
        sa.Column('delta_rx', sa.BigInteger(), nullable=False),
        sa.Column('delta_tx', sa.BigInteger(), nullable=False),
        sa.Column('elapsed_s', sa.Float(), nullable=True),
        sa.Column('rx_bps', sa.Float(), nullable=True),
        sa.Column('tx_bps', sa.Float(), nullable=True),
        sa.Column('state', sa.String(16), nullable=False),
        sa.Column('kind', sa.String(16), nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_net_wan_samples')),
        sa.UniqueConstraint('router_id', 'interface', 'sample_ts', name='uq_net_wan_samples_sample'))
    op.create_index('ix_net_wan_samples_ts', 'net_wan_samples', ['sample_ts'])
    op.create_table('net_wan_hourly',
        sa.Column('router_id', sa.String(64), nullable=False),
        sa.Column('interface', sa.String(32), nullable=False),
        sa.Column('hour', TS, nullable=False),
        sa.Column('rx_bytes', sa.BigInteger(), nullable=False),
        sa.Column('tx_bytes', sa.BigInteger(), nullable=False),
        sa.Column('seconds', sa.Float(), nullable=False),
        sa.Column('max_rx_bps', sa.Float(), nullable=False),
        sa.Column('max_tx_bps', sa.Float(), nullable=False),
        sa.PrimaryKeyConstraint('router_id', 'interface', 'hour', name=op.f('pk_net_wan_hourly')))
    op.create_index('ix_net_wan_hourly_hour', 'net_wan_hourly', ['hour'])
    op.create_table('net_wan_daily',
        sa.Column('router_id', sa.String(64), nullable=False),
        sa.Column('interface', sa.String(32), nullable=False),
        sa.Column('day', sa.Date(), nullable=False),
        sa.Column('rx_bytes', sa.BigInteger(), nullable=False),
        sa.Column('tx_bytes', sa.BigInteger(), nullable=False),
        sa.Column('tz', sa.String(64), nullable=False),
        sa.PrimaryKeyConstraint('router_id', 'interface', 'day', name=op.f('pk_net_wan_daily')))
    op.create_index('ix_net_wan_daily_day', 'net_wan_daily', ['day'])

    op.create_table('net_devices',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('mac', sa.String(17), nullable=True),
        sa.Column('name', sa.String(80), nullable=True),
        sa.Column('hostname', sa.String(80), nullable=True),
        sa.Column('router_name', sa.String(80), nullable=True),
        sa.Column('icon', sa.String(32), nullable=True),
        sa.Column('category', sa.String(32), nullable=True),
        sa.Column('owner_id', sa.Uuid(), nullable=True),
        sa.Column('group_name', sa.String(60), nullable=True),
        sa.Column('hidden', sa.Boolean(), nullable=False),
        sa.Column('merged_into_id', sa.Integer(), nullable=True),
        sa.Column('notes', sa.Text(), nullable=False),
        sa.Column('last_ip', sa.String(15), nullable=True),
        sa.Column('first_seen', TS, nullable=False),
        sa.Column('last_seen', TS, nullable=False),
        sa.Column('online_at', TS, nullable=True),
        sa.Column('online_source', sa.String(16), nullable=True),
        sa.Column('created_at', TS, server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['owner_id'], ['core_users.id'], name=op.f('fk_net_devices_owner_id_core_users'), ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['merged_into_id'], ['net_devices.id'], name=op.f('fk_net_devices_merged_into_id_net_devices'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_net_devices')),
        sa.UniqueConstraint('mac', name=op.f('uq_net_devices_mac')))
    op.create_table('net_ip_history',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('router_id', sa.String(64), nullable=False),
        sa.Column('ip', sa.String(15), nullable=False),
        sa.Column('mac', sa.String(17), nullable=False),
        sa.Column('device_id', sa.Integer(), nullable=False),
        sa.Column('first_seen', TS, nullable=False),
        sa.Column('last_seen', TS, nullable=False),
        sa.Column('source', sa.String(16), nullable=False),
        sa.ForeignKeyConstraint(['device_id'], ['net_devices.id'], name=op.f('fk_net_ip_history_device_id_net_devices'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_net_ip_history')))
    op.create_index('ix_net_ip_history_ip', 'net_ip_history', ['router_id', 'ip', 'first_seen'])
    op.create_index(op.f('ix_net_ip_history_device_id'), 'net_ip_history', ['device_id'])
    op.create_table('net_device_intervals',
        sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('router_id', sa.String(64), nullable=False),
        sa.Column('ip', sa.String(15), nullable=False),
        sa.Column('interval_ts', TS, nullable=False),
        sa.Column('sent_bytes', sa.BigInteger(), nullable=False),
        sa.Column('received_bytes', sa.BigInteger(), nullable=False),
        sa.Column('device_id', sa.Integer(), nullable=True),
        sa.Column('imported_at', TS, server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['device_id'], ['net_devices.id'], name=op.f('fk_net_device_intervals_device_id_net_devices'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_net_device_intervals')),
        sa.UniqueConstraint('router_id', 'ip', 'interval_ts', name='uq_net_device_intervals_interval'))
    op.create_index('ix_net_device_intervals_ts', 'net_device_intervals', ['interval_ts'])
    op.create_index('ix_net_device_intervals_device', 'net_device_intervals', ['device_id', 'interval_ts'])
    op.create_table('net_device_hourly',
        sa.Column('router_id', sa.String(64), nullable=False),
        sa.Column('hour', TS, nullable=False),
        sa.Column('device_key', sa.String(40), nullable=False),
        sa.Column('device_id', sa.Integer(), nullable=True),
        sa.Column('ip', sa.String(15), nullable=True),
        sa.Column('rx_bytes', sa.BigInteger(), nullable=False),
        sa.Column('tx_bytes', sa.BigInteger(), nullable=False),
        sa.Column('intervals', sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint('router_id', 'hour', 'device_key', name=op.f('pk_net_device_hourly')))
    op.create_index('ix_net_device_hourly_hour', 'net_device_hourly', ['hour'])
    op.create_table('net_device_daily',
        sa.Column('router_id', sa.String(64), nullable=False),
        sa.Column('day', sa.Date(), nullable=False),
        sa.Column('device_key', sa.String(40), nullable=False),
        sa.Column('device_id', sa.Integer(), nullable=True),
        sa.Column('ip', sa.String(15), nullable=True),
        sa.Column('rx_bytes', sa.BigInteger(), nullable=False),
        sa.Column('tx_bytes', sa.BigInteger(), nullable=False),
        sa.Column('tz', sa.String(64), nullable=False),
        sa.PrimaryKeyConstraint('router_id', 'day', 'device_key', name=op.f('pk_net_device_daily')))
    op.create_index('ix_net_device_daily_day', 'net_device_daily', ['day'])

    op.create_table('net_collector_status',
        sa.Column('router_id', sa.String(64), nullable=False),
        sa.Column('source', sa.String(16), nullable=False),
        sa.Column('state', sa.String(16), nullable=False),
        sa.Column('last_attempt_at', TS, nullable=True),
        sa.Column('last_success_at', TS, nullable=True),
        sa.Column('last_error_at', TS, nullable=True),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column('consecutive_failures', sa.Integer(), nullable=False),
        sa.Column('runs', sa.BigInteger(), nullable=False),
        sa.Column('imported', sa.BigInteger(), nullable=False),
        sa.Column('duplicates', sa.BigInteger(), nullable=False),
        sa.Column('malformed', sa.BigInteger(), nullable=False),
        sa.Column('stale_skipped', sa.BigInteger(), nullable=False),
        sa.Column('missing_intervals', sa.BigInteger(), nullable=False),
        sa.Column('latest_interval_ts', TS, nullable=True),
        sa.Column('last_duration_ms', sa.Integer(), nullable=True),
        sa.Column('last_raw', sa.Text(), nullable=True),
        sa.Column('meta', JSON, nullable=False),
        sa.Column('refresh_requested_at', TS, nullable=True),
        sa.Column('heartbeat_at', TS, nullable=True),
        sa.PrimaryKeyConstraint('router_id', 'source', name=op.f('pk_net_collector_status')))
    op.create_table('net_archive_checkpoints',
        sa.Column('router_id', sa.String(64), nullable=False),
        sa.Column('stream', sa.String(16), nullable=False),
        sa.Column('position', sa.BigInteger(), nullable=False),
        sa.Column('updated_at', TS, server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('router_id', 'stream', name=op.f('pk_net_archive_checkpoints')))
    op.create_table('net_data_plans',
        sa.Column('provider', sa.String(16), nullable=False),
        sa.Column('display_name', sa.String(60), nullable=False),
        sa.Column('cycle_day', sa.Integer(), nullable=False),
        sa.Column('allowance_gb', sa.Float(), nullable=True),
        sa.Column('unlimited', sa.Boolean(), nullable=False),
        sa.Column('warn_pcts', JSON, nullable=False),
        sa.Column('monthly_cost', sa.Float(), nullable=True),
        sa.Column('overage_cost_per_gb', sa.Float(), nullable=True),
        sa.Column('overage_note', sa.String(200), nullable=False),
        sa.Column('daily_alert_gb', sa.Float(), nullable=True),
        sa.Column('updated_at', TS, server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('provider', name=op.f('pk_net_data_plans')))


def downgrade() -> None:
    for t in ('net_data_plans', 'net_archive_checkpoints', 'net_collector_status', 'net_device_daily', 'net_device_hourly', 'net_device_intervals',
              'net_ip_history', 'net_devices', 'net_wan_daily', 'net_wan_hourly', 'net_wan_samples', 'net_wan_state'):
        op.drop_table(t)
