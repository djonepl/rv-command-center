"""compass: lighting registry, and the master bathroom's SONOFF light

Lights now carry registry fields (source, manufacturer, model, integration, where they show up,
All lights membership, firmware and power-on entities). Existing Compass lights are marked as
Compass hardware; nothing else about them changes (names, rooms, positions, dimming, scenes).
Adds the Master Bathroom Light (SONOFF MINI-D over Matter, a switch entity treated as a light)
unless that entity is already set up. Settings only: nothing is written to any device.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-16 23:00:00
"""
import json

from alembic import op
import sqlalchemy as sa

revision = '0018'
down_revision = '0017'
branch_labels = None
depends_on = None

LIGHT_KINDS = ("dimmable_light", "switched_light")


def upgrade() -> None:
    from rvcc.modules.compass.kinds import MASTER_BATHROOM_LIGHT as M

    conn = op.get_bind()
    row = conn.execute(sa.text("SELECT settings FROM core_modules WHERE id = 'compass'")).first()
    if row is None or not row[0]:
        return  # not set up yet: the defaults (which include the new light) apply on first start
    settings = row[0] if isinstance(row[0], dict) else json.loads(row[0])
    devices = settings.get("devices")
    if not isinstance(devices, list):
        return  # still on the built-in default list, which already has the light
    for d in devices:
        if isinstance(d, dict) and d.get("kind") in LIGHT_KINDS and "source" not in d:
            d.setdefault("source", "compass")
            if "gd_compass_" in str(d.get("entity_id", "")):
                d.setdefault("manufacturer", "Lippert")
                d.setdefault("integration", "OneControl")
    if not any(isinstance(d, dict) and d.get("entity_id") == M["entity"] for d in devices):
        keys = {d.get("key") for d in devices if isinstance(d, dict)}
        key = M["key"] if M["key"] not in keys else "master_bath_light_2"
        orders = [d.get("order", 0) for d in devices if isinstance(d, dict) and d.get("kind") in LIGHT_KINDS]
        new = {k: v for k, v in M.items() if k != "entity"} | {"key": key, "entity_id": M["entity"],
                                                                "order": (max(orders) if orders else 80) + 5}
        devices.append(new)
    settings["devices"] = devices
    conn.execute(sa.text("UPDATE core_modules SET settings = CAST(:s AS JSONB) WHERE id = 'compass'"),
                 {"s": json.dumps(settings)})


def downgrade() -> None:
    pass
