"""smart devices: capability-driven sensors (climate, leak, contact, battery), events and samples;
the IKEA Matter devices from 2026-12-18 as the starting configuration; the desk lamp as a color light

Seeds Lukas's five sensors (two TIMMERFLOTTE temperature/humidity, two water leak, the outside kitchen
hatch) without floor plan positions, and adds the KAJPLATS RGB desk lamp to the lighting registry unless
its entity is already set up. Existing devices, lights, scenes and floor plan placements are not changed.
Nothing is written to any device.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-18 20:00:00
"""
import json
import uuid

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0020'
down_revision = '0019'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('smart_devices',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('key', sa.String(length=40), nullable=False),
    sa.Column('name', sa.String(length=60), nullable=False),
    sa.Column('room', sa.String(length=40), nullable=False),
    sa.Column('device_type', sa.String(length=24), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('manufacturer', sa.String(length=40), nullable=False),
    sa.Column('model', sa.String(length=60), nullable=False),
    sa.Column('integration', sa.String(length=40), nullable=False),
    sa.Column('ha_device_id', sa.String(length=64), nullable=True),
    sa.Column('entities', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=False),
    sa.Column('config', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=False),
    sa.Column('floorplan', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=True),
    sa.Column('runtime', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_smart_devices')),
    sa.UniqueConstraint('key', name=op.f('uq_smart_devices_key'))
    )
    op.create_table('smart_events',
    sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('device_id', sa.Uuid(), nullable=False),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('ended_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('note', sa.String(length=200), nullable=True),
    sa.ForeignKeyConstraint(['device_id'], ['smart_devices.id'], name=op.f('fk_smart_events_device_id_smart_devices'),
                            ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_smart_events'))
    )
    op.create_index('ix_smart_events_device_started', 'smart_events', ['device_id', 'started_at'], unique=False)
    op.create_table('smart_samples',
    sa.Column('device_id', sa.Uuid(), nullable=False),
    sa.Column('metric', sa.String(length=16), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('value', sa.Float(), nullable=False),
    sa.ForeignKeyConstraint(['device_id'], ['smart_devices.id'], name=op.f('fk_smart_samples_device_id_smart_devices'),
                            ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('device_id', 'metric', 'at', name=op.f('pk_smart_samples'))
    )

    from rvcc.modules.smart_devices.seed import DESK_LAMP, INITIAL_DEVICES

    conn = op.get_bind()
    for i, d in enumerate(INITIAL_DEVICES):
        conn.execute(sa.text(
            "INSERT INTO smart_devices (id, key, name, room, device_type, enabled, position, manufacturer, model, "
            "integration, entities, config, runtime) VALUES (:id, :key, :name, :room, :type, true, :pos, :man, :model, "
            ":integ, CAST(:ent AS JSONB), CAST(:cfg AS JSONB), '{}'::jsonb)"),
            {"id": uuid.uuid4(), "key": d["key"], "name": d["name"], "room": d["room"], "type": d["device_type"],
             "pos": (i + 1) * 10, "man": d.get("manufacturer", ""), "model": d.get("model", ""),
             "integ": d.get("integration", ""), "ent": json.dumps(d["entities"]), "cfg": json.dumps(d.get("config", {}))})

    row = conn.execute(sa.text("SELECT settings FROM core_modules WHERE id = 'compass'")).first()
    if row is None or not row[0]:
        return  # not set up yet: the built-in defaults (which include the lamp) apply on first start
    settings = row[0] if isinstance(row[0], dict) else json.loads(row[0])
    devices = settings.get("devices")
    if not isinstance(devices, list):
        return
    if not any(isinstance(x, dict) and x.get("entity_id") == DESK_LAMP["entity_id"] for x in devices):
        keys = {x.get("key") for x in devices if isinstance(x, dict)}
        orders = [x.get("order", 0) for x in devices if isinstance(x, dict) and "light" in str(x.get("kind"))]
        lamp = dict(DESK_LAMP) | {"key": DESK_LAMP["key"] if DESK_LAMP["key"] not in keys else "desk_lamp_2",
                                  "order": (max(orders) if orders else 80) + 5}
        devices.append(lamp)
        settings["devices"] = devices
        conn.execute(sa.text("UPDATE core_modules SET settings = CAST(:s AS JSONB) WHERE id = 'compass'"),
                     {"s": json.dumps(settings)})


def downgrade() -> None:
    op.drop_table('smart_samples')
    op.drop_index('ix_smart_events_device_started', table_name='smart_events')
    op.drop_table('smart_events')
    op.drop_table('smart_devices')
