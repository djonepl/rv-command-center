"""Readings for configured equipment (Control Center > Equipment) from the Home Assistant cache.

An equipment item's "Source key" is its Home Assistant entity id. Values are converted to the
telemetry contract's canonical units (°C, %, W, V; on/off sensors become true/false). This lets
the power and RV sensors modules show any Home Assistant sensor without new code.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.modules.control_center import telemetry
from rvcc.modules.control_center.models import Equipment
from rvcc.modules.control_center.providers import NotConfigured

from . import cache

ON = {"on", "open", "true", "detected", "wet", "home"}
OFF = {"off", "closed", "false", "clear", "dry", "not_home"}


def convert(e: Equipment, v: cache.EntityValue):
    """(value, unit) in canonical units, or (None, unit) when it cannot be used."""
    state = (v.state or "").strip().lower()
    if e.kind in ("leak", "door"):
        return (True if state in ON else False if state in OFF else None), None
    if e.kind == "status":
        return (v.state if v.available else None), None
    n = v.value
    unit = (v.unit or "").strip()
    if n is None:
        return None, unit or None
    if e.kind == "temperature":
        if unit.upper() in ("°F", "F"):
            n = (n - 32) * 5 / 9
        return round(n, 2), "°C"
    if e.kind == "power":
        if unit.lower() == "kw":
            n *= 1000
        return round(n, 1), "W"
    if e.kind == "voltage":
        if unit.lower() == "mv":
            n /= 1000
        return round(n, 3), "V"
    return round(n, 2), telemetry_unit(e)


def telemetry_unit(e: Equipment) -> str | None:
    from rvcc.modules.control_center.schemas import KIND_UNIT

    return KIND_UNIT.get(e.kind)


async def readings_for(session: AsyncSession, equipment: list[Equipment], registry, freshness: int) -> list[telemetry.Reading]:
    if registry is not None and not registry.is_enabled("homeassistant"):
        raise NotConfigured("turn on the Home Assistant module")
    mapped = [e for e in equipment if e.source_key]
    if not mapped:
        raise NotConfigured("give equipment a Home Assistant entity id as its source key")
    values = await cache.values(session, [e.source_key for e in mapped])
    out = []
    for e in mapped:
        v = values[e.source_key]
        value, unit = convert(e, v)
        out.append(telemetry.Reading(
            e.id, value, unit, v.reported_at or v.fetched_at or telemetry.now(),
            quality="good" if value is not None else "bad", source="homeassistant", freshness_seconds=freshness,
            raw={"entity_id": e.source_key, "state": v.state, "unit": v.unit}))
    return out
