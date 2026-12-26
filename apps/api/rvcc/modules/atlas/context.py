"""What Atlas knows about the RV right now.

Only current readings count: anything stale, missing, simulated outside demo mode, or from a module that is off is
left out, never guessed. Nothing here leaves the server.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import words

log = logging.getLogger("rvcc.atlas.context")

# What a template can depend on.
CONDITIONS = {
    "morning": "In the morning (5 to 12)", "afternoon": "In the afternoon (12 to 5)", "evening": "In the evening (5 to 10)",
    "night": "At night (10 to 5)", "parked": "While parked", "traveling": "While driving between places",
    "cold": "Freezing or close to it outside", "hot": "Hot outside (30 °C / 86 °F or more)", "raining": "While it rains",
    "on_battery": "Without shore power", "internet_down": "Without internet", "level_unknown": "When the level isn't known right now",
    "repeated": "When the same alert was already announced lately",
}
COLD_C, HOT_C = 2.0, 30.0
SHORE_ON_V, SHORE_OFF_V = 90.0, 20.0  # AC input voltage; in between says nothing


@dataclass
class Context:
    at: datetime
    local: datetime
    flags: set[str] = field(default_factory=set)
    values: dict[str, str] = field(default_factory=dict)  # the placeholders every template may use
    facts: list[dict] = field(default_factory=list)  # what to show people: {"group", "label", "value"}

    def add(self, group: str, label: str, value: str) -> None:
        self.facts.append({"group": group, "label": label, "value": value})


def part_of_day(local: datetime) -> str:
    h = local.hour
    return "morning" if 5 <= h < 12 else "afternoon" if 12 <= h < 17 else "evening" if 17 <= h < 22 else "night"


def _on(registry, module: str) -> bool:
    return registry is not None and registry.is_enabled(module)


async def shore_power(session: AsyncSession, registry) -> bool | None:
    """Whether external power reaches the inverter. None when no inverter reports it right now."""
    if not _on(registry, "tbb_power"):
        return None
    from rvcc.modules import tbb_power

    seen = None
    for d in (await tbb_power.snapshot(session, registry))["devices"]:
        for m in d["measures"]:
            if m["key"] != "ac_input_voltage" or m["status"] != "ok" or not isinstance(m["value"], int | float):
                continue
            if m["value"] >= SHORE_ON_V:
                return True
            if m["value"] <= SHORE_OFF_V:
                seen = False
    return seen


async def _travel(session, registry, c: Context, full: bool) -> None:
    if not _on(registry, "trips"):
        return
    from rvcc.modules.control_center import telemetry
    from rvcc.modules.trips.models import TripStop

    last = (await session.execute(select(TripStop.departed_at, TripStop.name).where(TripStop.source != "demo")
                                  .order_by(TripStop.arrived_at.desc()).limit(1))).first()
    if last is None:
        return
    if last.departed_at is None:
        c.flags.add("parked")
        c.add("Travel", "Status", "Parked")
        return
    fix = telemetry.view("location.fix", (await telemetry.latest(session, ["location.fix"])).get("location.fix"), c.at)
    if fix.status in ("live", "demo") and c.at - last.departed_at < timedelta(hours=48):
        c.flags.add("traveling")
        c.add("Travel", "Status", "Between places")


async def _weather(session, registry, c: Context, full: bool) -> None:
    from rvcc.modules.control_center import telemetry

    if not _on(registry, "weather"):
        return
    v = telemetry.view("weather.current", (await telemetry.latest(session, ["weather.current"])).get("weather.current"), c.at)
    if v.status not in ("live", "demo") or not isinstance(v.value, dict):
        return
    t = v.value.get("temperature_c")
    if isinstance(t, int | float):
        if t <= COLD_C:
            c.flags.add("cold")
        if t >= HOT_C:
            c.flags.add("hot")
        c.values["outdoor_temperature"] = words.degrees_words(_shown(registry, t))
        c.add("Weather", "Outside", c.values["outdoor_temperature"])
    cond = str(v.value.get("condition") or "")
    if any(w in cond.lower() for w in ("rain", "drizzle", "shower", "thunder")) and "snow" not in cond.lower():
        c.flags.add("raining")
    if cond:
        c.add("Weather", "Conditions", cond)


def _shown(registry, celsius: float) -> float:
    imperial = registry is None or registry.settings_for("control_center").get("units", "imperial") == "imperial"
    return celsius * 9 / 5 + 32 if imperial else celsius


async def _internet(session, registry, c: Context, full: bool) -> None:
    from rvcc.modules.control_center import telemetry

    if not _on(registry, "network"):
        return
    v = telemetry.view("network.status", (await telemetry.latest(session, ["network.status"])).get("network.status"), c.at)
    if v.status not in ("live", "demo") or not isinstance(v.value, dict) or not v.value.get("wans"):
        return
    active = v.value.get("active_wan")
    if active is None:
        c.flags.add("internet_down")
    c.add("Internet", "Connection", str(active) if active else "None")


async def _power(session, registry, c: Context, full: bool) -> None:
    shore = await shore_power(session, registry)
    if shore is not None:
        if not shore:
            c.flags.add("on_battery")
        c.add("Power", "Source", "Shore power" if shore else "Batteries")
    if not full or not _on(registry, "tbb_power"):
        return
    from rvcc.modules import tbb_power

    for d in (await tbb_power.snapshot(session, registry))["devices"]:
        for m in d["measures"]:
            if m["key"] == "battery_voltage" and m["status"] == "ok" and isinstance(m["value"], int | float):
                c.add("Power", "Battery", f"{m['value']:.1f} {m['unit'] or 'V'}")
                return


async def _smart(session, registry, c: Context, full: bool) -> None:
    if not _on(registry, "smart_devices") or not _on(registry, "homeassistant"):
        return
    from rvcc.modules import smart_devices

    snap = await smart_devices.snapshot(session, registry)
    t = (snap.get("average") or {}).get("temperature")
    if isinstance(t, int | float):
        c.values["indoor_temperature"] = words.degrees_words(t)
        c.add("Climate", "Inside", c.values["indoor_temperature"])
    if full:
        is_open = [v["name"] for v in snap["devices"] if (v.get("contact") or {}).get("state") == "open"]
        if any(v.get("contact") for v in snap["devices"]):
            c.add("Doors", "Open", ", ".join(is_open) or "None")


async def _tanks(session, registry, c: Context, full: bool) -> None:
    if not full:
        return
    if _on(registry, "compass") and _on(registry, "homeassistant"):
        from rvcc.modules import compass

        for v in (await compass.snapshot(session, registry, "admin"))["devices"]:
            if v["kind"] == "holding_tank" and v.get("value") is not None:
                c.add("Tanks", v["name"], words.fill_words(v["value"]) + (" (left open)" if v.get("valve_open") else ""))
    if _on(registry, "propane"):
        from rvcc.modules import propane

        snap = await propane.snapshot(session, propane.settings_from(registry), ha_enabled=_on(registry, "homeassistant"))
        for t in snap["tanks"]:
            if t["is_current"] and t["percent"] is not None:
                c.add("Propane", t["name"], words.percent_words(t["percent"]))


# Later sources (campgrounds, briefings, water use) are added here.
SOURCES = (_travel, _weather, _internet, _power, _smart, _tanks)


async def gather(session: AsyncSession, registry, now: datetime, tz: ZoneInfo, *, full: bool = False) -> Context:
    """full: also the facts that only the settings page shows."""
    local = now.astimezone(tz)
    c = Context(now, local)
    part = part_of_day(local)
    c.flags.add(part)
    c.values["time_of_day"] = part
    c.add("Time", "Part of the day", part.capitalize())
    for source in SOURCES:
        try:
            await source(session, registry, c, full)
        except Exception:  # noqa: BLE001  (one missing fact must not cost the announcement)
            log.warning("context source %s failed", source.__name__, exc_info=True)
            await session.rollback()
    return c
