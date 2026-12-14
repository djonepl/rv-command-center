"""tbb power: settings for TBB Power integration v0.2.3

Adds the inverter and the communication diagnostic entities to an existing TBB Power setup,
and moves to the communication-based status thresholds. Only fills in what is missing: a
device or entity id the admin already set is never changed.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-14 21:40:00
"""
import json

from alembic import op
import sqlalchemy as sa

revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade() -> None:
    from rvcc.modules.tbb_power import devices as dev

    conn = op.get_bind()
    row = conn.execute(sa.text("SELECT settings FROM core_modules WHERE id = 'tbb_power'")).first()
    if row is None or not row[0]:
        return  # not installed yet: the new defaults apply on first start
    settings = row[0] if isinstance(row[0], dict) else json.loads(row[0])
    devices = list(settings.get("devices") or [])
    for d in devices:
        kind = dev.KINDS.get(d.get("kind"))
        if kind is None:
            continue
        entities = dict(d.get("entities") or {})
        for key, entity in kind.defaults.items():
            if key not in entities:
                entities[key] = entity
        d["entities"] = entities
    if not any(d.get("kind") == dev.INVERTER.key for d in devices):
        key = "inverter" if all(d.get("key") != "inverter" for d in devices) else "inverter2"
        devices.append({"key": key, "name": "Inverter", "model": "NH2000L-LV-BYP", "kind": dev.INVERTER.key,
                        "entities": dict(dev.INVERTER.defaults), "rated_power_w": 2000, "enabled": True})
    settings["devices"] = devices
    settings.pop("stale_seconds", None)
    conn.execute(sa.text("UPDATE core_modules SET settings = CAST(:s AS JSONB) WHERE id = 'tbb_power'"),
                 {"s": json.dumps(settings)})


def downgrade() -> None:
    pass
