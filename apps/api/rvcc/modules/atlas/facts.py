"""The values for an event's placeholders, from the module that owns the reading. What isn't known now is left out."""

import re
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.modules.homeassistant import cache as ha_cache

from . import words
from .events import Found, identify


@dataclass(frozen=True)
class AlertInfo:
    """The parts of an alert Atlas looks at (a copy, so no database session is shared)."""

    key: str
    module: str
    severity: str
    title: str
    detail: str
    entity_id: str | None = None
    raised_at: datetime | None = None
    cleared_at: datetime | None = None


async def _compass_tank(session, registry, key: str) -> dict | None:
    if registry is None or not registry.is_enabled("compass"):
        return None
    from rvcc.modules import compass

    snap = await compass.snapshot(session, registry, "admin", include_hidden=True)
    return next((v for v in snap["devices"] if v["key"] == key and v["kind"] == "holding_tank"), None)


async def _smart(session, registry, key: str | None = None, entity: str | None = None) -> dict | None:
    if registry is None or not registry.is_enabled("smart_devices"):
        return None
    from rvcc.modules import smart_devices

    for v in (await smart_devices.snapshot(session, registry, admin=True))["devices"]:
        if (key and v["key"] == key) or (entity and entity in smart_devices.entity_ids(v["entities"])):
            return v
    return None


async def find(session: AsyncSession, registry, a: AlertInfo, *, recovery: bool = False) -> tuple[Found, dict]:
    """The event an alert is, and the values that are known for it right now."""
    p = a.key.split(":")
    tank = device = None
    equipment_kind, on_door = None, False
    if a.key.startswith("compass:tank:"):
        tank = await _compass_tank(session, registry, p[2])
    elif p[0] == "smart" and len(p) == 3:
        device = await _smart(session, registry, key=p[2])
    elif p[0] == "equipment" and len(p) == 2:
        from rvcc.modules.control_center.models import Equipment

        equipment_kind = await session.scalar(select(Equipment.kind).where(Equipment.id == p[1]))
    elif p[0] == "rule" and a.entity_id:
        device = await _smart(session, registry, entity=a.entity_id)
        on_door = await _rule_is_open_door(session, p[1], device, a.entity_id)
    found = identify(a.key, a.module, a.severity, title=a.title, recovery=recovery, tank_type=(tank or {}).get("tank_type"),
                     equipment_kind=equipment_kind, rule_on_door=on_door)
    v: dict[str, str | None] = {}
    if recovery and a.raised_at and a.cleared_at:
        v["alert_duration"] = words.duration_words((a.cleared_at - a.raised_at).total_seconds())
    cat = found.spec.id
    if tank is not None:
        v["tank"] = words.spoken_name(tank["name"])
        if tank.get("value") is not None:
            pct = tank["value"]
            v.update(level=words.share_words(pct), percent=words.percent_words(pct), state=words.fill_words(pct),
                     remaining=words.share_words(100 - pct))
    elif p[0] == "propane" and len(p) == 3:
        await _propane(session, registry, p[1], v)
    elif device is not None:
        _device(device, a, v)
    elif p[0] in ("network", "starlink", "unifi"):
        await _network(session, a, p, v)
    elif p[0] == "equipment":
        name = a.title.rsplit(":", 1)[0]
        v.update(door=words.spoken_name(name), place=words.spoken_name(name))
    elif p[0] == "weather":
        v["warning"] = words.plain(a.title)
    elif p[0] == "maintenance":
        v["job"] = _job(a.title)
    elif p[0] == "water" and len(p) > 1:
        from rvcc.modules.water import alerts as water_alerts

        v.update(await water_alerts.spoken_facts(session, registry, a.key, recovery, ha_cache.now()))
    elif p[0] == "awnings":
        v["message"] = message(a, recovery)  # the plain text says which awning and what weather
    elif p[0] == "cameras":
        v["camera"] = words.spoken_name(re.sub(r"\s*battery low$", "", a.title))
    if cat.startswith("notice."):
        v["message"] = message(a, recovery)
    return found, {k: x for k, x in v.items() if x}


async def _rule_is_open_door(session, rule_id: str, device: dict | None, entity: str) -> bool:
    """A rule that watches whether a known door or hatch is open. Any other rule keeps its own words."""
    if device is None or (device.get("contact") or {}).get("state") != "open" or device["entities"].get("contact") != entity:
        return False
    import uuid

    from rvcc.modules.alerts.models import AlertRule

    try:
        r = await session.get(AlertRule, uuid.UUID(rule_id))
    except ValueError:
        return False
    return r is not None and r.operator == "equals" and r.value.strip().lower() in ("on", "open") and not r.detail


async def _propane(session, registry, key: str, v: dict) -> None:
    from rvcc.modules import propane

    if registry is None:
        return
    s = propane.settings_from(registry)
    snap = await propane.snapshot(session, s, ha_enabled=registry.is_enabled("homeassistant"))
    t = next((t for t in snap["tanks"] if t["key"] == key), None)
    if t is None:
        return
    name = words.spoken_name(t["name"])
    v["tank"] = name if "propane" in name.lower() else re.sub(r"\btank\b", "propane tank", name) if "tank" in name else f"{name} propane tank"
    if t["is_current"] and t["percent"] is not None:
        v["percent"] = words.percent_words(t["percent"])


def _device(d: dict, a: AlertInfo, v: dict) -> None:
    name = words.spoken_name(d["name"])
    cfg = d.get("config") or {}
    v.update(door=name, sensor=name if re.search(r"sensor", name, re.I) else f"{name} sensor", place=name)
    contact = d.get("contact") or {}
    if contact.get("open_seconds"):
        v["duration"] = words.duration_words(contact["open_seconds"])
    if a.key.startswith("smart:leak"):
        v["place"] = cfg.get("spoken_location") or f"at {name}"
    pct = (d.get("battery") or {}).get("percent")
    if pct is not None:
        v["percent"] = words.percent_words(pct)
    climate = d.get("climate") or {}
    if climate.get("temperature") is not None:
        v["temperature"] = words.degrees_words(climate["temperature"])
    if climate.get("humidity") is not None:
        v["humidity"] = words.percent_words(climate["humidity"])


async def _network(session, a: AlertInfo, p: list[str], v: dict) -> None:
    from rvcc.modules.control_center import telemetry

    if p[0] == "starlink":
        v["problem"] = p[1].replace("_", " ")
        return
    if p[0] == "unifi":
        v["device"] = words.spoken_name(a.title.split(":", 1)[-1].strip())
        return
    if p[1] in ("offline", "failover"):
        row = (await telemetry.latest(session, ["network.status"])).get("network.status")
        view = telemetry.view("network.status", row)
        if view.status in ("live", "demo") and isinstance(view.value, dict) and view.value.get("active_wan"):
            v["provider"] = str(view.value["active_wan"])
    elif p[1] == "plan" and (m := re.match(r"(.+): (\d+)% of the data plan used$", a.title)):
        v.update(provider=m[1], percent=words.number_words(int(m[2])) + " percent")
    elif p[1] == "daily" and (m := re.match(r"([\d.]+) GB today", a.detail)):
        v["amount"] = f"{words.number_words(float(m[1]))} gigabytes" if float(m[1]) >= 1 else None


def _job(title: str) -> str:
    t = re.sub(r"^Maintenance:\s*", "", title)
    m = re.match(r"(.+) \(([^()]+)\)$", t)
    return words.plain(f"{m[1]}, {m[2]}" if m else t)


def message(a: AlertInfo, recovery: bool = False) -> str:
    """An alert without words of its own: its title and detail, without the diagnostics."""
    title, detail = words.plain(a.title).rstrip(" .!:"), "" if recovery else words.plain(a.detail).rstrip(" .")
    if not detail or detail.lower() in title.lower():
        return title
    return f"{title}. {detail[0].upper()}{detail[1:]}" if len(title) + len(detail) < 200 else title
