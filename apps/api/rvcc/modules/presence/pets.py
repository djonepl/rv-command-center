"""Pet Mode: while an animal is alone in the RV, watch what keeps it alive, and don't let go until somebody reacts.

Switched on and off by a person, never by presence or by itself. Every minute it looks at the temperature inside, shore power, the
inverter, the batteries and, when there is one to look at, the air conditioner. It only reads: it can't start an air conditioner.

It is not a safety device. Everything it knows comes from Home Assistant, and phones are reached through Home Assistant and the
internet too, so when the RV loses power, Home Assistant or its internet connection, nothing arrives. That is why the
page and the documentation ask for an independent temperature alarm with a connection of its own.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core.models import User
from rvcc.modules import announcements as ann
from rvcc.modules import notifications as nt
from rvcc.modules.atlas import context as ctx
from rvcc.modules.homeassistant import cache as ha_cache
from rvcc.modules.homeassistant import connection_info
from rvcc.modules.notifications import delivery, logic
from rvcc.modules.notifications.models import Item

from . import core
from .away import degrees, listed, to_f
from .settings import PresenceSettings, settings_from

log = logging.getLogger("rvcc.presence")

RANK = logic.RANK
CLIMB_F, CLIMB_TIME = 4.0, timedelta(minutes=30)
EASE_F = 2.0  # a limit is only over when the temperature is this far back


@dataclass(frozen=True)
class Problem:
    kind: str  # hot, cold, climbing, blind, shore, shore_blind, inverter, battery, ac
    severity: str
    text: str  # part of a sentence, starts lower case


@dataclass
class Readings:
    imperial: bool = True
    rooms: list[tuple[str, float]] = None  # current temperatures, °F
    sensors: int = 0  # how many could report one
    shore: bool | None = None
    has_inverter: bool = False
    output_lost: bool = False
    battery_v: float | None = None
    ac: str | None = None  # state of the air conditioner, "unavailable", or None when there is none to look at


async def read(session: AsyncSession, registry, s: PresenceSettings, now: datetime) -> Readings:
    r = Readings(rooms=[])
    if registry.is_enabled("smart_devices"):
        from rvcc.modules import smart_devices

        r.imperial = smart_devices.imperial(registry)
        for v in (await smart_devices.snapshot(session, registry))["devices"]:
            c = v.get("climate")
            if not c or not v["enabled"] or not (v["key"] in s.pet_sensors if s.pet_sensors else c["include_in_average"]):
                continue
            r.sensors += 1
            at = c["temperature_reported"]
            if c["temperature"] is not None and (at is None or now - at <= timedelta(minutes=s.pet_stale_minutes)):
                r.rooms.append((v["room"] or v["name"], to_f(c["temperature"], c["unit"])))
    if (await connection_info(session, registry))["state"] != "connected":
        r.rooms = []  # what is in the cache may be hours old
    if registry.is_enabled("tbb_power"):
        from rvcc.modules import tbb_power

        r.shore = await ctx.shore_power(session, registry)
        volts = []
        for d in (await tbb_power.snapshot(session, registry))["devices"]:
            m = {x["key"]: x["value"] for x in d["measures"] if x["status"] == "ok" and isinstance(x["value"], int | float)}
            keys = {x["key"] for x in d["measures"]}
            r.has_inverter |= "ac_input_voltage" in keys
            if m.get("ac_output_voltage") is not None and m["ac_output_voltage"] <= ctx.SHORE_OFF_V:
                r.output_lost = True
            if m.get("battery_voltage"):
                volts.append(m["battery_voltage"])
        r.battery_v = min(volts, default=None)
    if s.pet_ac_entity:
        v = (await ha_cache.values(session, [s.pet_ac_entity])).get(s.pet_ac_entity)
        r.ac = v.state if v is not None and v.found and v.available else "unavailable"
    return r


def judge(r: Readings, s: PresenceSettings, mem: dict, now: datetime) -> list[Problem]:
    """mem: what was seen before (changed in place): temps, blind_since, shore_blind_since, ac_since, kinds."""
    out: list[Problem] = []
    before = set(mem.get("kinds") or [])
    deg = lambda f: degrees(f, r.imperial)  # noqa: E731
    hot = max(r.rooms, key=lambda x: x[1], default=None)
    cold = min(r.rooms, key=lambda x: x[1], default=None)
    dead = r.shore is False or r.output_lost
    temps = [t for t in mem.get("temps", []) if now - datetime.fromisoformat(t[0]) <= CLIMB_TIME]
    if hot:
        temps.append([now.isoformat(), round(hot[1], 1)])
    mem["temps"] = temps
    climbing = bool(hot) and hot[1] - min(t for _, t in temps) >= CLIMB_F
    ease = EASE_F if "hot" in before else 0
    ease_cold = EASE_F if "cold" in before else 0
    if hot and hot[1] >= s.pet_high_f - ease:
        how = "is climbing and has reached" if climbing else "is"
        out.append(Problem("hot", "critical" if hot[1] >= s.pet_danger_high_f - (EASE_F if mem.get("danger") else 0) or dead else "urgent",
                           f"the temperature inside the RV {how} {deg(hot[1])} in {hot[0]}"))
    elif cold and cold[1] <= s.pet_low_f + ease_cold:
        out.append(Problem("cold", "critical" if cold[1] <= s.pet_danger_low_f + (EASE_F if mem.get("danger") else 0) else "urgent",
                           f"it is only {deg(cold[1])} in {cold[0]}"))
    elif climbing and hot[1] >= s.pet_high_f - 6:
        out.append(Problem("climbing", "critical" if dead else "warning",
                           f"the temperature inside the RV is climbing, now {deg(hot[1])} in {hot[0]}"))
    mem["danger"] = any(p.kind in ("hot", "cold") and p.severity == "critical" for p in out)

    def lasting(key: str, wrong: bool, minutes: int) -> bool:
        if not wrong:
            mem.pop(key, None)
            return False
        return now - datetime.fromisoformat(mem.setdefault(key, now.isoformat())) >= timedelta(minutes=minutes)

    if lasting("blind_since", not r.rooms, s.pet_blind_minutes):
        out.append(Problem("blind", "critical" if dead else "urgent", "I can't read the temperature inside the RV anymore"))
    if r.shore is False:
        out.append(Problem("shore", "urgent", "shore power is offline"))
    if lasting("shore_blind_since", r.has_inverter and r.shore is None, s.pet_blind_minutes):
        out.append(Problem("shore_blind", "warning", "I can't see whether shore power is there"))
    if r.output_lost:
        out.append(Problem("inverter", "urgent", "the inverter gives no power to the outlets"))
    if s.pet_battery_v and r.battery_v is not None and r.battery_v <= s.pet_battery_v + (0.2 if "battery" in before else 0):
        out.append(Problem("battery", "urgent", f"the battery is low, {r.battery_v:.1f} volts"))
    warm = bool(hot) and hot[1] >= s.pet_high_f - 3
    if lasting("ac_since", r.ac in ("off", "unavailable", "unknown") and (warm or r.ac != "off"), s.pet_blind_minutes):
        out.append(Problem("ac", "urgent" if warm else "warning", "the air conditioner is off" if r.ac == "off" else "the air conditioner is not reporting"))
    return out


def message(problems: list[Problem], severity: str, s: PresenceSettings) -> str:
    text = listed([p.text for p in problems[:4]])
    text = f"{s.address_name}, {text}" if s.address_name else text[0].upper() + text[1:]
    pet = s.pet_names or "the dog"
    ask = f"Please check on {pet} immediately." if severity in ("urgent", "critical") else f"Please keep an eye on {pet}."
    return f"{text}. Pet Mode is active. {ask}"


async def check(session: AsyncSession, registry, now: datetime | None = None) -> list[Problem]:
    """One look, and whatever has to be said. Commits."""
    now = now or ha_cache.now()
    row = await session.get(core.PresenceState, 1, populate_existing=True)
    if row is None or not (row.data.get("pet") or {}).get("on"):
        return []
    s = settings_from(registry)
    r = await read(session, registry, s, now)
    row = await core.locked(session)
    data = dict(row.data)
    pet = dict(data.get("pet") or {})
    if not pet.get("on"):  # switched off just now
        await session.commit()
        return []
    mem = dict(pet.get("mem") or {})
    problems = judge(r, s, mem, now)
    kinds = sorted(p.kind for p in problems)
    severity = max((p.severity for p in problems), key=RANK.get, default=None)
    told = dict(pet.get("told") or {})
    if problems and severity == "urgent" and told.get("since"):
        item = (await session.execute(select(Item).where(Item.key == told["key"], Item.state == "active"))).scalars().first()
        seen = item is not None and item.acknowledged_at is not None
        if told.get("raised") or not seen and now - datetime.fromisoformat(told["since"]) >= timedelta(minutes=s.pet_escalate_minutes):
            severity = "critical"
            told["raised"] = True
    if problems:
        text = message(problems, severity, s)
        new = not told or not set(kinds) <= set(told["kinds"])
        if new:
            if told:
                await nt.resolve(session, told["key"], "A newer Pet Mode alert took over.", now)
            told = {"key": f"pet:{'+'.join(kinds)}:{int(now.timestamp())}", "kinds": kinds, "raised": told.get("raised", False)}
        if severity != "warning":
            told["since"] = told.get("since") or now.isoformat()
        else:
            told["since"], told["raised"] = None, False
        repeat = {"critical": s.pet_critical_repeat_minutes, "urgent": s.pet_repeat_minutes}.get(severity)
        news = new or RANK[severity] > RANK[told.get("severity", "info")]
        if news:
            core.note(session, "pet", text, now, severity=severity, kinds=kinds)
        told["severity"], told["kinds"] = severity, kinds  # what went away and comes back is news again
        pet["last"] = await nt.notify(session, registry, nt.Notice(
            module=core.MODULE, key=told["key"], severity=severity, title="Pet Mode", text=text, category="pets", url="/presence",
            repeat_seconds=repeat * 60 if repeat else None, ack_stops=severity != "critical", cooldown_seconds=0,
            expires_at=now + timedelta(minutes=30)), now)
    elif told:
        await nt.resolve(session, told["key"], "Everything Pet Mode watches is fine again.", now)
        warmest = max(r.rooms, key=lambda x: x[1], default=None)
        fine = f"Everything Pet Mode watches looks fine again.{f' It is {degrees(warmest[1], r.imperial)} in {warmest[0]}.' if warmest else ''}"
        await nt.notify(session, registry, nt.Notice(module=core.MODULE, key="pet:fine", severity="info", title="Pet Mode", text=fine, category="pets",
                                                     url="/presence", cooldown_seconds=0), now)
        core.note(session, "pet", fine, now)
        told = {}
    mem["kinds"] = kinds
    pet.update(mem=mem, told=told, checked_at=now.isoformat(), problems=[{"kind": p.kind, "severity": p.severity, "text": p.text[0].upper() + p.text[1:] + "."}
                                                                       for p in problems],
               readings={"rooms": [[n, round(t, 1)] for n, t in r.rooms], "sensors": r.sensors, "shore": r.shore, "has_inverter": r.has_inverter,
                         "output_lost": r.output_lost, "battery_v": r.battery_v, "ac": r.ac, "imperial": r.imperial})
    data["pet"] = pet
    row.data = data
    await session.commit()
    if problems and news and pet["last"] == "off" and registry.is_enabled(ann.MODULE):  # no notification service: at least say it
        await ann.queue_text(session, text, None, kind="manual", severity=logic.SEVERITY[severity], urgency=severity, authored=True, now=now)
    await core.changed()
    return problems


async def switch(session: AsyncSession, registry, on: bool, user: User, now: datetime | None = None) -> None:
    now = now or ha_cache.now()
    row = await core.locked(session)
    data = dict(row.data)
    old = data.get("pet") or {}
    if bool(old.get("on")) != on:
        if old.get("told"):
            await nt.resolve(session, old["told"]["key"], f"{user.display_name} turned Pet Mode off.", now)
        data["pet"] = {"on": True, "since": now.isoformat(), "by": user.display_name} if on else {"on": False}
        row.data = data
        core.note(session, "pet", f"{user.display_name} turned Pet Mode {'on' if on else 'off'}.", now)
    await session.commit()
    if on:
        await check(session, registry, now)
    await core.changed()


async def gaps(session: AsyncSession, registry, r: dict | None) -> list[str]:
    """Why Pet Mode could fail to do its job, in plain words."""
    out = []
    s = settings_from(registry)
    n = await nt.service.settings_db(session)
    phones = [d for p in await delivery.recipients(session) if p.enabled and p.push and (p.categories or {}).get("pets") != "off"
              for d in p.devices or [] if d.get("enabled", True)]
    if n is None or not n.push or n.categories.get("pets") == "off" or not phones:
        out.append("No phone gets Pet Mode alerts. Set one up under Settings › Notifications.")
    elif not any(d.get("critical_alerts") for d in phones):
        out.append("No phone allows critical alerts, so a silenced iPhone stays silent. Allow them under Settings › Notifications.")
    elif await delivery.no_internet(session):
        out.append("The RV has no internet connection right now, so alerts can't reach a phone.")
    if (await connection_info(session, registry))["state"] != "connected":
        out.append("RVCC has no connection to Home Assistant: it can't read the temperature and can't reach phones.")
    if r is not None:
        if not r["sensors"]:
            out.append("No temperature sensor is watched. Add one under Settings › Smart devices.")
        if not r["has_inverter"]:
            out.append("RVCC can't see shore power without the TBB inverter.")
    if not s.pet_ac_entity:
        out.append("The air conditioner itself is not watched. Only the temperature shows whether it cools.")
    return out


async def out(session: AsyncSession, registry, row) -> dict:
    s = settings_from(registry)
    pet = (row.data.get("pet") if row else None) or {}
    readings = pet.get("readings")
    on = bool(pet.get("on"))
    limits = [degrees(x, True if readings is None else readings["imperial"]) for x in (s.pet_low_f, s.pet_high_f)]
    rooms = [{"name": n, "temperature": degrees(t, readings["imperial"])} for n, t in readings["rooms"]] if on and readings else []
    return {"on": on, "since": pet.get("since"), "by": pet.get("by"), "checked_at": pet.get("checked_at") if on else None,
            "problems": pet.get("problems", []) if on else [], "rooms": rooms, "limits": limits,
            "shore": readings["shore"] if on and readings else None, "battery_v": readings["battery_v"] if on and readings else None,
            "ac": readings["ac"] if on and readings else None, "gaps": await gaps(session, registry, readings if on else None)}


