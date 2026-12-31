"""Answers to questions, from what RV Central's modules report right now.

Every function reads the module that owns the reading and returns a Part. The rules:
- Nothing is guessed. A reading that is missing, old or from a module that is off is said to be exactly that.
- An old reading is only mentioned together with its age.
- Everything goes through the module's own view of the data, with the role of the person who asks.
- Nothing here can operate equipment, except the stair lights (stairs.py), which Luke asked for.

The words are for the voice, so numbers are spelled out; Part.facts holds the same values for the screen.
"""

import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core.models import User

from . import context as ctx
from . import words
from .intents import Intent, area_words, vocabulary

log = logging.getLogger("rvcc.atlas.answers")

HA_DOWN = "I can't reach Home Assistant right now, so {what} unknown."


@dataclass
class Part:
    """The answer to one topic."""

    text: str
    facts: list[dict] = field(default_factory=list)  # {"label", "value"} for the screen
    event: str | None = None  # library event for an optional remark that fits
    known: bool = True  # False when the reading asked for isn't available
    brief: str | None = None  # shorter, for the status report; "" leaves the topic out
    room: tuple[str, float] | None = None  # (area, temperature), to compare with the next room


@dataclass
class Ask:
    """One question's surroundings."""

    session: AsyncSession
    registry: object
    user: User
    now: datetime
    tz: ZoneInfo
    previous_room: tuple[str, float] | None = None

    def on(self, *modules: str) -> bool:
        return all(self.registry.is_enabled(m) for m in modules)

    @property
    def today(self) -> date:
        return self.now.astimezone(self.tz).date()


def _fact(label: str, value: str) -> dict:
    return {"label": label, "value": value}


def _off(name: str) -> Part:
    return Part(f"The {name} module is turned off, so I don't know.", known=False, brief="")


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def _list(items: list[str], more: int = 0) -> str:
    items = items + ([f"{words.number_words(more)} more"] if more else [])
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else ""


def _count(n: int, one: str, many: str | None = None) -> str:
    return f"{words.number_words(n)} {one if n == 1 else many or one + 's'}"


def _ago(at: datetime | str | None, now: datetime) -> str | None:
    if isinstance(at, str):
        try:
            at = datetime.fromisoformat(at)
        except ValueError:
            return None
    if at is None:
        return None
    if at.tzinfo is None:
        at = at.replace(tzinfo=UTC)
    return f"{words.duration_words(max(0.0, (now - at).total_seconds()))} ago"


def _pick(items: list[dict], area: tuple[str, ...], names: Callable[[dict], str]) -> list[dict]:
    """The items an area means: those that share the most words with it. None shared = no such place."""
    if not area:
        return items
    known = vocabulary([names(i) for i in items])
    scored = [(len(set(area) & set(area_words(names(i), known))), i) for i in items]
    best = max((s for s, _ in scored), default=0)
    return [i for s, i in scored if s == best] if best else []


# ---- water ----------------------------------------------------------------------------------------------------------
async def _tanks(a: Ask, kinds: tuple[str, ...], number: int | None = None) -> Part:
    what = {"fresh": "fresh water", "grey": "gray tank", "black": "black tank"}[kinds[0]] if len(kinds) == 1 else "tank"
    if not a.on("compass"):
        return _off("Compass Connect")
    from rvcc.modules import compass

    snap = await compass.snapshot(a.session, a.registry, a.user.role)
    tanks = [v for v in snap["devices"] if v["kind"] == "holding_tank" and v.get("tank_type") in kinds]
    if not tanks:
        return Part(f"I have no {what} sensor to look at.", known=False, brief="")
    if number:
        chosen = [v for v in tanks if re.search(rf"\b{number}\b", v["name"])]
        if not chosen:
            return Part(f"I don't know a {what} {words.number_words(number)}.", known=False)
        tanks = chosen
    if snap["connection"]["state"] != "connected":
        return Part(HA_DOWN.format(what=f"the {what} level is" if len(tanks) == 1 else "the tank levels are"), known=False)
    said, facts, worst, known = [], [], None, 0
    for v in tanks:
        name = "fresh water" if v["tank_type"] == "fresh" and len([t for t in tanks if t["tank_type"] == "fresh"]) == 1 else words.spoken_name(v["name"])
        name = re.sub(r"\bgrey\b", "gray", name)
        pct = v.get("value")
        if pct is None:
            said.append(f"{_cap(name)} sensor is not reporting")
            facts.append(_fact(v["name"], "Not reporting"))
            continue
        known += 1
        about = "about " if 1 < pct < 99 else ""
        left_open = ", with its valve left open" if v.get("valve_open") else ""
        said.append(f"{_cap(name)} is {about}{words.fill_words(pct)}{left_open}")
        facts.append(_fact(v["name"], f"{round(pct)}%" + (" (left open)" if left_open else "")))
        if v.get("severity") == "critical" or v.get("severity") and worst is None:
            worst = v["severity"]
    levels = [v["value"] for v in tanks if v.get("value") is not None]
    brief = None
    if len(tanks) > 2 and len(levels) == len(tanks) and sum(p <= 1 for p in levels) > 1:  # for the status report: the empty ones together
        rest = [t for t, p in zip(said, levels, strict=True) if p > 1]
        brief = ". ".join([*rest, f"{'The other' if rest else 'All'} {words.number_words(len(levels) - len(rest))} tanks are empty"]) + "."
    event = None
    if known and worst != "critical":  # nothing light about a critical level
        event = ("answer.fresh_low" if kinds == ("fresh",) else "answer.attention") if worst else \
            "answer.fresh_good" if kinds == ("fresh",) and tanks[0]["value"] and tanks[0]["value"] >= 60 else \
            "answer.good" if "fresh" not in kinds and max(levels) < 60 else None
    return Part(". ".join(said) + ".", facts, event, known > 0, brief=brief)


async def fresh_water(a: Ask, i: Intent) -> Part:
    return await _tanks(a, ("fresh",))


async def gray_tanks(a: Ask, i: Intent) -> Part:
    return await _tanks(a, ("grey",), i.number)


async def black_tanks(a: Ask, i: Intent) -> Part:
    return await _tanks(a, ("black",), i.number)


async def tanks(a: Ask, i: Intent) -> Part:
    return await _tanks(a, ("fresh", "grey", "black"))


# ---- propane --------------------------------------------------------------------------------------------------------
async def propane(a: Ask, i: Intent) -> Part:
    if not a.on("propane"):
        return _off("Propane")
    from rvcc.modules import propane as pr

    s = pr.settings_from(a.registry)
    snap = await pr.snapshot(a.session, s, a.now, ha_enabled=a.on("homeassistant"))
    spares = await pr.spare_views(a.session, s)
    items = [{**t, "spare": False} for t in snap["tanks"]] + [{**t, "spare": True} for t in spares]

    def name_of(t: dict) -> str:
        return words.spoken_name(t["name"])

    wanted = tuple(w for w in i.area if w not in ("inside", "outside"))
    chosen = _pick(items, wanted, name_of) if wanted else [t for t in items if not t["spare"]]
    if not chosen:
        return Part("I don't know that propane tank." if wanted else "No propane tank is set up.", known=False, brief="")
    said, facts, levels, known = [], [], [], 0
    for t in chosen:
        name = name_of(t)
        if t["spare"]:
            state = {"full": "full", "partial": "partly used", "empty": "empty"}.get(t["state"] or "")
            said.append(f"{_cap(name)} has no sensor. " + (f"Humans marked it {state}" if state else "Nobody has entered its level"))
            facts.append(_fact(t["name"], f"{_cap(state)} (entered by hand)" if state else "Not entered"))
            known += bool(state)
            continue
        if not said:
            name = re.sub(r"\btank$", "propane tank", name) if "propane" not in name else name
        else:
            name = re.sub(r"\s+tank$", "", name)
        pct = t["percent"]
        if t["is_current"] and pct is not None:
            known += 1
            levels.append(t["level_status"])
            fill = "completely full" if pct >= 99 else "empty" if pct <= 1 else f"{words.percent_words(pct)} full"
            said.append(f"{_cap(name)} {fill}")
            facts.append(_fact(t["name"], f"{round(pct)}%" + (f" · {t['remaining_lb']:.0f} lb" if t["remaining_lb"] is not None else "")))
        elif pct is not None and (ago := _ago(t["reported_at"], a.now)):
            said.append(f"{_cap(name)} sensor is not reporting. Last reading was {words.percent_words(pct)}, {ago}")
            facts.append(_fact(t["name"], f"Last known {round(pct)}%"))
        else:
            said.append(f"{_cap(name)} sensor is not reporting")
            facts.append(_fact(t["name"], "Not reporting"))
    low = any(x in ("warning", "critical") for x in levels)
    good = levels and not low and len(levels) == len(chosen) and all((t["percent"] or 0) >= 50 for t in chosen)
    if "critical" in levels:
        return Part(". ".join(said) + ".", facts)
    return Part(". ".join(said) + ".", facts, "answer.propane_low" if low else "answer.propane_good" if good else None, known > 0)


# ---- power ----------------------------------------------------------------------------------------------------------
async def battery(a: Ask, i: Intent) -> Part:
    found = None
    if a.on("tbb_power"):
        from rvcc.modules import tbb_power

        for d in (await tbb_power.snapshot(a.session, a.registry, at=a.now))["devices"]:
            m = next((m for m in d["measures"] if m["key"] == "battery_voltage"), None)
            if m and m["status"] == "ok" and isinstance(m["value"], int | float):
                found = (m["value"], d["name"])
                break
    if found is None and a.on("compass"):
        from rvcc.modules import compass

        snap = await compass.snapshot(a.session, a.registry, a.user.role)
        v = next((v for v in snap["devices"] if v["kind"] == "dc_voltage" and v.get("value") is not None), None)
        if v and snap["connection"]["state"] == "connected":
            found = (v["value"], v["name"])
    if found is None:
        return Part("No battery voltage is being reported right now.", known=False, brief=None if a.on("tbb_power") or a.on("compass") else "")
    volts, source = found
    text = f"Battery is at {words.decimal_words(volts)} volts."
    if i.detail == "percent":
        text += " I only see the voltage. The charge in percent I do not know."
    return Part(text, [_fact("Battery", f"{volts:.1f} V"), _fact("Measured by", source)])


async def shore(a: Ask, i: Intent) -> Part:
    on = await ctx.shore_power(a.session, a.registry)
    if on is None:
        return Part("The inverter is not reporting its input right now, so I can't tell whether shore power is connected.", known=False,
                    brief=None if a.on("tbb_power") else "")
    if on:
        return Part("Shore power is connected.", [_fact("Shore power", "Connected")], "answer.good", brief="Shore power connected.")
    return Part("No shore power. We are running on batteries.", [_fact("Shore power", "Not connected")], brief="No shore power.")


# ---- climate --------------------------------------------------------------------------------------------------------
async def _weather_view(a: Ask):
    if not a.on("weather"):
        return None
    from rvcc.modules.control_center import telemetry

    v = telemetry.view("weather.current", (await telemetry.latest(a.session, ["weather.current"])).get("weather.current"), a.now)
    return v if v.status in ("live", "demo", "stale") and isinstance(v.value, dict) else None


def _shown(a: Ask, celsius: float) -> float:
    return ctx._shown(a.registry, celsius)


def _place(d: dict) -> str:
    return " ".join(dict.fromkeys(f"{d['room']} {d['name']}".split()))


def _room_name(d: dict) -> str:
    n = re.sub(r"\b(temperature|humidity|climate|sensor)\b", "", d["name"], flags=re.I).strip() or d["room"] or d["name"]
    return words.spoken_name(n)


async def _climate(a: Ask, i: Intent, what: str) -> Part:
    """what: temperature or humidity."""
    unit = " degrees" if what == "temperature" else " percent"
    rooms: list[dict] = []
    connected = True
    if a.on("smart_devices", "homeassistant"):
        from rvcc.modules import smart_devices

        snap = await smart_devices.snapshot(a.session, a.registry)
        connected = snap["ha"] == "connected"
        rooms = [d for d in snap["devices"] if d.get("climate") and d["climate"].get(f"{what}_available") is not None]
    area = tuple(w for w in i.area if w != "inside")
    chosen = _pick(rooms, area, _place) if area else rooms
    if "outside" in area and not chosen:
        v = await _weather_view(a)
        value = v.value.get("temperature_c" if what == "temperature" else "humidity_pct") if v else None
        if v is None or v.status == "stale" or not isinstance(value, int | float):
            return Part(f"I have no current outside {what}.", known=False, brief=None if a.on("weather") else "")
        n = _shown(a, value) if what == "temperature" else value
        return Part(f"Outside it is {words.degrees_words(n)}." if what == "temperature" else f"Outside humidity is {words.percent_words(n)}.",
                    [_fact("Outside", f"{round(n)}{'°' if what == 'temperature' else '%'}")], brief=f"Outside {words.number_words(n)}.")
    if not rooms:
        return Part(f"I have no {what} sensor to look at.", known=False, brief="")
    if not chosen:
        return Part(f"I have no {what} sensor there. I know {_list([_room_name(d) for d in rooms][:4])}.", known=False)
    if not connected:
        return Part(HA_DOWN.format(what=f"the {what} is"), known=False)
    said, facts, values = [], [], []
    for d in chosen:
        value, name = d["climate"][what], _room_name(d)
        if value is None:
            said.append(f"{_cap(name)} sensor is not reporting")
            facts.append(_fact(d["name"], "Not reporting"))
            continue
        values.append(value)
        n = words.number_words(value)
        said.append(f"{_cap(name)} {'is ' if not said else ''}{n}{unit if not said else ''}")
        facts.append(_fact(d["name"], f"{round(value)}{'°' if what == 'temperature' else '%'}"))
    part = Part(". ".join(said) + ".", facts, known=bool(values))
    if what == "humidity" and len(chosen) == 1 and values:
        part.text = f"{_cap(_room_name(chosen[0]))} humidity is {words.percent_words(values[0])}."
    if what == "temperature" and values:
        part.brief = f"Inside {words.number_words(sum(values) / len(values))} degrees."
        if len(chosen) == 1:
            part.room = (_place(chosen[0]).lower(), values[0])
            prev = a.previous_room
            if prev and prev[0] != part.room[0] and round(prev[1]) != round(values[0]):
                cooler = values[0] < prev[1]
                bunk = "bunkroom" in area_words(part.room[0])
                part.event = "answer.bunk_cooler" if cooler and bunk else "answer.room_cooler" if cooler else "answer.room_warmer"
    return part


async def temperature(a: Ask, i: Intent) -> Part:
    return await _climate(a, i, "temperature")


async def humidity(a: Ask, i: Intent) -> Part:
    return await _climate(a, i, "humidity")


async def weather(a: Ask, i: Intent) -> Part:
    if not a.on("weather"):
        return _off("Weather")
    if i.detail == "route":
        return await _route_weather(a)
    v = await _weather_view(a)
    if v is None:
        return Part("I have no weather information right now.", known=False)
    w = v.value
    old = f"This is from {_ago(v.observed_at, a.now)}. " if v.status == "stale" else ""
    today = a.today
    days = [d for d in [w.get("today"), *(w.get("forecast") or [])] if isinstance(d, dict)]
    want = None
    if i.when and i.when != "today":
        want = next((today + timedelta(days=n) for n in range(1, 8)
                     if (i.when == "tomorrow" and n == 1) or f"{today + timedelta(days=n):%A}".lower() == i.when), None)
        day = next((d for d in days if d.get("date") == want.isoformat()), None) if want else None
        if day is None:
            return Part(f"{old}My forecast does not reach that far.", known=False)
        return _day(a, day, _cap(words.date_words(want, today)), old, i)
    day = next((d for d in days if d.get("date") == today.isoformat()), None)
    if v.status == "stale" and (i.detail == "rain" or not isinstance(w.get("temperature_c"), int | float)):
        return Part(f"My weather information is old. It is from {_ago(v.observed_at, a.now)}.", known=False, brief="")
    if i.detail == "rain" and day:
        return _day(a, day, "Today", old, i)
    said, facts = [], []
    if isinstance(w.get("temperature_c"), int | float):
        n = _shown(a, w["temperature_c"])
        cond = str(w.get("condition") or "").lower()
        said.append(f"Outside it {'was' if old else 'is'} {words.degrees_words(n)}" + (f", {cond}" if cond else ""))
        facts.append(_fact("Now", f"{round(n)}°" + (f", {cond}" if cond else "")))
    if isinstance(w.get("wind_kph"), int | float) and (i.detail == "wind" or w["wind_kph"] >= 30):
        imperial = _shown(a, 0) == 32
        speed, unit = (w["wind_kph"] * 0.621371, "miles") if imperial else (w["wind_kph"], "kilometers")
        said.append(f"Wind {words.number_words(speed)} {unit} per hour")
        facts.append(_fact("Wind", f"{round(speed)} {'mph' if imperial else 'km/h'}"))
    if day and not old:
        p = _day(a, day, "Today", "", i)
        said.append(p.text.rstrip("."))
        facts += p.facts
    warnings = [str(x.get("event")) for x in w.get("alerts") or [] if isinstance(x, dict) and x.get("event")]
    if warnings and not old:
        said.append(f"Weather warning: {words.plain(_list(warnings[:2]))}")
        facts.append(_fact("Warning", ", ".join(warnings[:2])))
    if not old and i.detail in ("wind", "worry") and a.on("awnings"):
        more = await _awning_weather(a)
        said += [x.rstrip(".") for x in more.text.split(". ") if x] if more.text else []
        facts += more.facts
    if not said:
        return Part("I have no weather information right now.", known=False)
    first = said[0] + "."
    return Part(old + ". ".join(said) + ".", facts, "answer.attention" if warnings and not old else None, brief=first if not old else "")


async def _route_weather(a: Ask) -> Part:
    """The report the Trips module keeps for the drive to the next stay."""
    if not a.on("trips"):
        return _off("Trips")
    from rvcc.modules.trips import TripSettings, route_weather

    v = await route_weather.view(a.session, a.registry, TripSettings.model_validate(a.registry.settings_for("trips")), a.now)
    r = v["report"]
    if r is None:
        return Part({"none": "No next stop is planned, so I have no route to look at.",
                     "no_coordinates": "The next stay has no place on the map, so I can't work out the route."}.get(
            v["state"], "I have no weather report for the route yet. You can ask for one on the Trips page."), known=False)
    old = f"This report is from {_ago(r['built_at'], a.now)}. " if r["old"] else ""
    when = "" if r["travel_day"] else f"For {words.date_words(date.fromisoformat(r['on']), a.today)}: "
    facts = [_fact(f"To {r['name']}", r["summary"])] + [_fact("On the way", h["text"]) for h in r["hazards"] if h["level"]][:3]
    return Part(old + when + _spoken(route_weather.telling(r)), facts, "answer.attention" if r["level"] and not old else None, brief="")


def _day(a: Ask, d: dict, label: str, old: str, i: Intent) -> Part:
    said, facts = [], []
    cond, hi, lo, rain = str(d.get("condition") or "").lower(), d.get("high_c"), d.get("low_c"), d.get("precip_pct")
    if i.detail != "rain" and isinstance(hi, int | float) and isinstance(lo, int | float):
        hi, lo = _shown(a, hi), _shown(a, lo)
        said.append(f"{label}{' ' + cond + ',' if cond else ''} high {words.number_words(hi)}, low {words.number_words(lo)}")
        facts.append(_fact(label, f"{round(hi)}° / {round(lo)}°" + (f", {cond}" if cond else "")))
    if isinstance(rain, int | float) and (rain >= 20 or i.detail == "rain"):
        said.append(f"{'Chance' if said else label + ' chance'} of rain {words.percent_words(rain)}")
        facts.append(_fact(f"Rain {label.lower()}" if i.detail == "rain" else "Rain", f"{round(rain)}%"))
    return Part(old + ". ".join(said) + ".", facts) if said else Part(f"{old}I have no forecast for that day.", known=False)


# ---- awnings. Atlas tells and advises. A person moves them ------------------------------------------------------------
def _spoken(text: str) -> str:
    return words.digits_to_words(re.sub(r"(\d)%", r"\1 percent", text)).replace(" mph", " miles per hour")


def _awning_words(a: Ask, p, key: str) -> tuple[str, str]:
    """(for the voice, for the screen). An estimate is called one, and "stopped" is never called retracted."""
    name, v, st = words.spoken_name(p.s.awning(key).name), p.views[key], p.states[key]
    seen = _ago(st.confirmed_at, a.now) if st.confirmed_at else None
    pct = None if v.position is None else round(v.position)
    if v.status == "moving":
        way = "extending" if v.motor == "opening" else "retracting"
        text, shown = f"The {name} is {way} right now", "Moving"
        if v.past_end:
            text, shown = f"The {name} is still {way}. It has run longer than its calibration says, so only a look can tell how far it is", f"Still {way}"
    elif v.status == "confirmed_retracted":
        text, shown = f"The {name} is retracted. Somebody confirmed that {seen}", f"Retracted, confirmed {seen}"
    elif v.doubtful:
        text, shown = (f"The {name} may not be fully retracted. By my estimate it is, but it has been slower than its calibration lately",
                       "Retracted by estimate, please check")
    elif v.status == "estimated_retracted":
        text, shown = f"The {name} should be retracted, but that is only my estimate", "Probably retracted"
    elif v.status in ("extended", "partial"):
        how = "fully extended" if v.status == "extended" else f"about {words.percent_words(pct)} extended"
        text = f"The {name} is {how}. Somebody confirmed that {seen}" if v.confidence == "visual" else f"The {name} appears to be {how}"
        shown = f"{pct}% extended" + ("" if v.confidence == "visual" else " (estimate)")
    else:
        text, shown = f"I don't know for sure where the {name} is", "Not certain"
        if v.position is not None:
            text += f". My last estimate was {words.percent_words(pct)} extended"
            shown += f", last estimate {pct}%"
    if not v.contact:
        text += ". I have no contact with its motor right now"
    return text + ".", shown


async def _awning_weather(a: Ask, night: bool = False, always: bool = True) -> Part:
    """What the wind means for the awnings. Never says that a wind is safe."""
    from dataclasses import replace

    from rvcc.modules import awnings as aw
    from rvcc.modules.awnings import protect

    p = await aw.picture(a.session, a.registry, a.now)
    s, items = p.s, p.exposed()
    if night:  # until eight in the morning
        local = a.now.astimezone(a.tz)
        until = (local + timedelta(days=1 if local.hour >= 8 else 0)).replace(hour=8, minute=0, second=0, microsecond=0)
        s = s.model_copy(update={"lookahead_hours": max(s.lookahead_hours, (until - local).total_seconds() / 3600)})
    r = await protect.look(a.session, a.registry, s, a.now, {})
    maybe = [x for x in items if x.exposure in ("out", "unsure")]
    if not r.known:
        return Part("I have no current weather information, so please look at the sky yourself.", known=False)
    said, facts = [], []
    if r.gust_mph is not None:
        facts.append(_fact("Gusts now", f"{r.gust_mph:.0f} mph"))
    if r.next_gust_mph is not None:
        facts.append(_fact(f"Strongest gusts, next {s.lookahead_hours:.0f} hours", f"{r.next_gust_mph:.0f} mph"))
    for x in r.reasons[:2]:
        said.append(_spoken(protect._weather(x, a.now, a.tz)))
    if not r.reasons:
        if r.next_gust_mph is not None:
            said.append(f"The strongest gusts I see {'until the morning' if night else 'in the next ' + _count(round(s.lookahead_hours), 'hour')} are about "
                        f"{words.number_words(r.next_gust_mph)} miles per hour, below your warning limits.")
        else:
            said.append("I have no hourly forecast right now, only the wind at this moment.")
    if maybe:
        them, which = "them" if len(maybe) > 1 else "it", protect.names(maybe, len(items))
        out = all(x.exposure == "out" for x in maybe)
        if r.reasons:
            said.append(f"I would bring {which} in." if out else f"Please check {which} and bring {them} in.")
        elif night:
            said.append(f"Still, weather can change while everybody sleeps. Bringing {which} in is the safer choice.")
        elif always:
            said.append("I keep watching, but no wind is guaranteed to be safe for an awning.")
    return Part(" ".join(said), facts, "answer.attention" if r.reasons and maybe else None)


async def awnings(a: Ask, i: Intent) -> Part:
    if not a.on("awnings"):
        return _off("Awnings")
    from rvcc.modules import awnings as aw

    p = await aw.picture(a.session, a.registry, a.now)
    keys = [k for k in aw.KEYS if p.s.awning(k).entity_id and (not i.area or k in i.area)]
    if not keys:
        return Part("I have no awning sensor to look at.", known=False, brief="")
    told = [_awning_words(a, p, k) for k in keys]
    facts = [_fact(p.s.awning(k).name, shown) for k, (_, shown) in zip(keys, told, strict=True)]
    if i.detail == "last":
        said = []
        for k in keys:
            st, name = p.states[k], words.spoken_name(p.s.awning(k).name)
            if st.last_retracted_at is None and st.confirmed_kind != "retracted":
                said.append(f"I have not seen the {name} being retracted.")
                continue
            at = max(x for x in (st.last_retracted_at, st.confirmed_at if st.confirmed_kind == "retracted" else None) if x)
            how = "was confirmed retracted" if at == st.confirmed_at else "was last retracted, by my estimate,"
            said.append(f"The {name} {how} {_ago(at, a.now)}.")
            facts.append(_fact(f"{p.s.awning(k).name}, last retracted", at.astimezone(a.tz).strftime("%b %-d, %-I:%M %p")))
        return Part(" ".join(said), facts)
    text = " ".join(t for t, _ in told)
    known = any(p.views[k].confidence != "unknown" for k in keys)
    maybe = any(p.views[k].exposure in ("out", "unsure") for k in keys)
    wants = i.detail in ("advice", "night")
    if wants or maybe:
        w = await _awning_weather(a, i.detail == "night", always=wants)
        if wants or w.event:
            return Part(f"{text} {w.text}".strip(), facts + w.facts, w.event, known=known or wants, brief=text)
    return Part(text, facts, known=known, brief=text if maybe else "")


async def departure(a: Ask, i: Intent) -> Part:
    """Ready to travel? Only what RVCC can see. The checklist and the people decide."""
    said, facts, open_things = [], [], False
    if a.on("awnings"):
        from rvcc.modules import awnings as aw

        r = await aw.departure(a.session, a.registry, a.now)
        for x in r["items"]:
            facts.append(_fact(x["name"], x["text"]))
        left = [x for x in r["items"] if not x["ok"]]
        if left:
            open_things = True
            for x in left:
                said.append(f"The {words.spoken_name(x['name'])}: {_spoken(x['text'][0].lower() + x['text'][1:])}.")
            said.append("Before we travel, somebody has to look at the awnings and confirm that they are fully retracted.")
        elif r["items"]:
            said.append("Both awnings were confirmed retracted." if len(r["items"]) == 2 else "The awning was confirmed retracted.")
    if a.on("checklist"):
        from rvcc.modules.checklist import service as cl
        from rvcc.modules.checklist.models import Cycle

        c = (await a.session.execute(select(Cycle).where(Cycle.status == "active"))).scalars().first()
        if c is not None:
            sm = (await cl.summaries(a.session, [c]))[0]
            left = sm.tasks_total - sm.tasks_done
            facts.append(_fact("Checklist", f"{sm.tasks_done} of {sm.tasks_total} done"))
            open_things = open_things or left > 0
            said.append(f"The checklist has {_count(left, 'open task')}." if left else "Every checklist task is done.")
        else:
            said.append("No travel checklist is running.")
    if not said:
        return Part("I have nothing to check for travel. The checklist and awnings modules are turned off.", known=False)
    if not open_things:
        said.append("Please do your own walk around the RV before we go.")
    return Part(" ".join(said), facts, "answer.attention" if open_things else None)


# ---- the inside -----------------------------------------------------------------------------------------------------
async def _contacts(a: Ask, i: Intent, key: str) -> tuple[list[dict], Part | None]:
    what = "door or hatch" if key == "contact" else "leak"
    if not a.on("smart_devices", "homeassistant"):
        return [], _off("Smart devices")
    from rvcc.modules import smart_devices

    snap = await smart_devices.snapshot(a.session, a.registry)
    every = [d for d in snap["devices"] if d.get(key)]
    if not every:
        return [], Part(f"I have no {what} sensor to look at.", known=False, brief="")
    chosen = _pick(every, i.area, _place)
    if not chosen:
        return [], Part(f"I have no {what} sensor there.", known=False)
    if snap["ha"] != "connected":
        return [], Part(HA_DOWN.format(what="that is"), known=False)
    return chosen, None


async def doors(a: Ask, i: Intent) -> Part:
    items, problem = await _contacts(a, i, "contact")
    if problem:
        return problem
    by = {s: [d for d in items if d["contact"]["state"] == s] for s in ("open", "closed")}
    lost = [d for d in items if d["contact"]["state"] not in by]
    said = []
    for d in by["open"][:4]:
        secs = d["contact"].get("open_seconds")
        said.append(f"{_cap(words.spoken_name(d['name']))} is open" + (f", for {words.duration_words(secs)}" if secs and secs >= 60 else ""))
    if len(by["open"]) > 4:
        said.append(f"And {words.number_words(len(by['open']) - 4)} more are open")
    if by["closed"]:
        if len(by["closed"]) <= 3:
            said.append(f"{_cap(_list([words.spoken_name(d['name']) for d in by['closed']]))} {'is' if len(by['closed']) == 1 else 'are'} closed")
        else:
            said.append(f"{'The other' if by['open'] else 'All'} {words.number_words(len(by['closed']))} with sensors are closed")
    if lost:
        said.append(f"{_cap(_list([words.spoken_name(d['name']) for d in lost[:3]], max(0, len(lost) - 3)))} {'is' if len(lost) == 1 else 'are'} "
                    "not reporting, so I don't know")
    event = "answer.good" if not by["open"] and not lost else None
    if by["open"]:
        brief = f"{_cap(_list([words.spoken_name(d['name']) for d in by['open'][:3]]))} open."
    else:
        brief = f"{_cap(_count(len(lost), 'door sensor'))} not reporting." if lost else "No open doors or hatches that I can see."
    return Part(". ".join(said) + ".", [_fact(d["name"], d["contact"]["label"]) for d in items], event, bool(by["open"] or by["closed"]), brief=brief)


async def leaks(a: Ask, i: Intent) -> Part:
    items, problem = await _contacts(a, i, "leak")
    if problem:
        return problem
    wet = [d for d in items if d["leak"]["active"] or d["leak"]["state"] == "wet"]
    dry = [d for d in items if d not in wet and d["leak"]["state"] == "dry"]
    lost = [d for d in items if d not in wet and d not in dry]
    said = [f"Water detected: {words.spoken_name(d['name'])}" for d in wet]
    if dry:
        said.append(f"{_cap(_count(len(dry), 'leak sensor'))} {'is' if len(dry) == 1 else 'are'} dry")
    if lost:
        said.append(f"{_cap(_list([words.spoken_name(d['name']) for d in lost[:3]]))} {'is' if len(lost) == 1 else 'are'} not reporting, so I don't know")
    return Part(". ".join(said) + ".", [_fact(d["name"], d["leak"]["label"]) for d in items], "answer.good" if dry and not wet and not lost else None,
                bool(wet or dry), brief=". ".join(said[:len(wet)]) + "." if wet else "")


async def alerts(a: Ask, i: Intent) -> Part:
    if not a.on("alerts"):
        return _off("Alerts")
    from rvcc.modules.control_center.models import Alert

    rank = {"critical": 0, "warning": 1, "info": 2}
    rows = sorted((await a.session.execute(select(Alert).where(Alert.cleared_at.is_(None)).order_by(Alert.raised_at.desc()))).scalars(),
                  key=lambda x: rank.get(x.severity, 3))
    if not rows:
        return Part("No active alerts.", [_fact("Active alerts", "None")], "answer.good")
    titles = [re.sub(r"\s*\(([^)]*)\)", r", \1", words.digits_to_words(words.plain(r.title))).rstrip(".") for r in rows]
    said = [f"{_cap(_count(len(rows), 'active alert'))}"]
    said += [("Critical: " if r.severity == "critical" else "") + _cap(t) for r, t in list(zip(rows, titles, strict=True))[:3]]
    if len(rows) > 3:
        said.append(f"And {words.number_words(len(rows) - 3)} more")
    event = "answer.attention" if rows[0].severity == "warning" else None  # nothing funny about a critical one
    return Part(". ".join(said) + ".", [_fact(_cap(r.severity), r.title) for r in rows[:8]], event, brief=". ".join(said[:2]) + ".")


async def lights(a: Ask, i: Intent) -> Part:
    if not a.on("compass"):
        return _off("Compass Connect")
    from rvcc.modules import compass

    snap = await compass.snapshot(a.session, a.registry, a.user.role)
    every = [v for v in snap["devices"] if v["submodule"] == "lighting" and "is_on" in v]
    if not every:
        return Part("I have no lights to look at.", known=False, brief="")
    area = tuple(w for w in i.area if w != "inside")
    items = _pick(every, area, _place)
    if not items:
        return Part("I don't know a light there.", known=False)
    if snap["connection"]["state"] != "connected":
        return Part(HA_DOWN.format(what="the lights are"), known=False)
    on, lost = [v for v in items if v["is_on"]], [v for v in items if v["is_on"] is None]
    names = [words.spoken_name(v["name"]) for v in on]
    if len(items) == 1 and not lost:
        text = f"{_cap(words.spoken_name(items[0]['name']))} is {'on' if on else 'off'}."
    elif on:
        text = f"{_cap(_count(len(on), 'light'))} on: {_list(names[:6], max(0, len(names) - 6))}."
    else:
        text = "No lights are on." if not lost else "No lights that I can see are on."
    if lost:
        text += f" {_cap(_count(len(lost), 'light'))} {'is' if len(lost) == 1 else 'are'} not reporting."
    facts = [_fact(v["name"], "On" + (f", {v['brightness_pct']}%" if v.get("brightness_pct") else "")) for v in on] or [_fact("Lights on", "None")]
    return Part(text, facts, "answer.lights_many" if len(on) >= 5 else None, len(lost) < len(items), brief="")


# ---- travel and the world -------------------------------------------------------------------------------------------
async def internet(a: Ask, i: Intent) -> Part:
    if not a.on("network"):
        return _off("Network")
    from rvcc.modules.control_center import telemetry

    v = telemetry.view("network.status", (await telemetry.latest(a.session, ["network.status"])).get("network.status"), a.now)
    if v.status not in ("live", "demo") or not isinstance(v.value, dict) or not v.value.get("wans"):
        return Part("The router is not reporting right now, so I can't tell.", known=False)
    active = v.value.get("active_wan")
    if not active:
        return Part("No internet connection right now.", [_fact("Internet", "Offline")], brief="No internet.")
    facts = [_fact("Connection", str(active))]
    wan = next((w for w in v.value["wans"] if w.get("name") == active), {})
    if isinstance(wan.get("latency_ms"), int | float):
        facts.append(_fact("Response time", f"{round(wan['latency_ms'])} ms"))
    backup = " That is a backup connection." if v.value.get("failover_active") else ""
    return Part(f"Internet is working, through {active}.{backup}", facts, None if backup else "answer.good", brief=f"Internet through {active}.")


async def location(a: Ask, i: Intent) -> Part:
    if not a.on("location"):
        return _off("Location")
    from rvcc.modules.control_center import telemetry

    v = telemetry.view("location.fix", (await telemetry.latest(a.session, ["location.fix"])).get("location.fix"), a.now)
    fix = v.value if isinstance(v.value, dict) and v.status in ("live", "demo", "stale") else None
    if fix is None:
        return Part("I have no position right now.", known=False, brief="")
    addr = fix.get("address") or {}
    town = ", ".join(x for x in (addr.get("locality") or addr.get("county"), addr.get("state")) if x)
    place = fix.get("place") or ""
    if town and town.lower() not in place.lower():
        place = f"{place}, {town}" if place and place != addr.get("locality") else town
    if not place:
        return Part("I have a position, but no name for the place.", [_fact("Place", "Unknown")], known=False, brief="")
    if v.status == "stale":
        return Part(f"I have no current position. {_cap(_ago(v.observed_at, a.now) or 'earlier')} we were at {place}.", [_fact("Last known", place)], known=False, brief="")
    near = "near" if fix.get("place_near") or fix.get("moving") else "at"
    return Part(f"We are {'driving, ' if fix.get('moving') else ''}{near} {words.digits_to_words(place)}.", [_fact("Place", place)], brief="")


async def trips(a: Ask, i: Intent) -> Part:
    if not a.on("reservations"):
        return _off("Reservations")
    from rvcc.modules.reservations import timing
    from rvcc.modules.reservations.models import Stay

    rows = (await a.session.execute(select(Stay).where(Stay.cancelled_at.is_(None), Stay.departure_date >= a.today - timedelta(days=1))
                                    .order_by(Stay.arrival_date))).scalars().all()
    timed = [(s, timing.timing(s.arrival_date, s.departure_date, s.timezone, s.check_in_time, s.check_out_time, a.now)) for s in rows]
    here = next(((s, t) for s, t in timed if t.phase == "current"), None)
    ahead = [(s, t) for s, t in timed if t.phase == "upcoming"]
    said, facts = [], []
    if here:
        s, t = here
        said.append(f"We stay at {words.digits_to_words(s.name)} until {words.date_words(s.departure_date, a.today)}"
                    + (f", {_count(t.nights_remaining, 'more night')}" if t.nights_remaining else ""))
        facts.append(_fact("Now", f"{s.name}, until {s.departure_date:%b} {s.departure_date.day}"))
    if ahead and not (here and i.detail == "leave"):
        s, t = ahead[0]
        said.append(f"Next stop is {words.digits_to_words(s.name)}. We arrive {words.date_words(s.arrival_date, a.today)}, for {_count(t.nights, 'night')}")
        facts.append(_fact("Next", f"{s.name}, {s.arrival_date:%b} {s.arrival_date.day} to {s.departure_date:%b} {s.departure_date.day}"))
        if len(ahead) > 1:
            said.append(f"{_cap(_count(len(ahead) - 1, 'more stay'))} planned after that")
            facts += [_fact("Later", f"{x.name}, {x.arrival_date:%b} {x.arrival_date.day}") for x, _t in ahead[1:4]]
    elif not ahead and i.detail != "leave":
        said.append("No next stop is planned" if here else "No trips are planned")
    if not said:
        return Part("No stay is entered, so I don't know.", known=False, brief="")
    return Part(". ".join(said) + ".", facts, "answer.trip" if ahead else None, brief="")


async def maintenance(a: Ask, i: Intent) -> Part:
    if not a.on("maintenance"):
        return _off("Maintenance")
    from rvcc.modules.maintenance import service

    s = service.MaintenanceSettings.model_validate(a.registry.settings_for("maintenance"))
    snap = await service.snapshot(a.session, s, a.today)
    if not snap.all():
        return Part("No maintenance items are entered yet.", known=False, brief="")
    if i.detail:
        from .rig_answers import job

        return await job(a, i, snap)
    due = service.attention(snap)
    if not due:
        return Part("No maintenance is due.", [_fact("Due", "Nothing")], "answer.good", brief="")
    said = [f"{_cap(_count(len(due), 'maintenance job'))} {'needs' if len(due) == 1 else 'need'} attention"]
    said += [f"{_cap(words.digits_to_words(words.plain(d.item.name)))}, {words.digits_to_words(d.detail[:1].lower() + d.detail[1:])}" for d in due[:3]]
    if len(due) > 3:
        said.append(f"And {words.number_words(len(due) - 3)} more")
    late = sum(d.due.status == "overdue" for d in due)
    return Part(". ".join(said) + ".", [_fact(d.item.name, d.detail) for d in due[:8]], "answer.attention",
                brief=f"{_cap(_count(late, 'maintenance job'))} overdue." if late else "")


# ---- everything -----------------------------------------------------------------------------------------------------
REPORT = (("Temperature", "temperature", ()), ("Outside temperature", "temperature", ("outside",)), ("Water and tanks", "tanks", ()),
          ("Propane", "propane", ()), ("Shore power", "shore", ()), ("Battery", "battery", ()), ("Internet", "internet", ()),
          ("Doors", "doors", ()), ("Leaks", "leaks", ()), ("Awnings", "awnings", ()), ("Maintenance", "maintenance", ()), ("Alerts", "alerts", ()))


async def status(a: Ask, i: Intent) -> Part:
    said, facts, unknown, events = ["Status report."], [], [], []
    for label, kind, area in REPORT:
        p = await answer(a, Intent(kind, area))
        if not p.known:
            if p.brief is None:
                unknown.append(label.lower())
            continue
        facts += [f for f in p.facts if f["label"] not in ("Measured by", "Response time")]
        events.append(p.event)
        text = p.text if p.brief is None else p.brief
        if text:
            said.append(text)
    if not facts:
        return Part("No module is reporting anything right now, so I have no status report.", known=False)
    if unknown:
        said.append(f"No current reading for {_list(unknown)}.")
    bad = any(e in ("answer.attention", "answer.fresh_low", "answer.propane_low") for e in events)
    return Part(" ".join(said), facts, None if bad or unknown else "answer.good")


async def rig(a: Ask, i: Intent) -> Part:
    from .rig_answers import rig as answer_rig

    return await answer_rig(a, i)


async def stair_lights(a: Ask, i: Intent) -> Part:
    from .stairs import respond

    return await respond(a, i)


ANSWERS: dict[str, Callable[[Ask, Intent], Awaitable[Part]]] = {
    "status": status, "fresh_water": fresh_water, "gray_tanks": gray_tanks, "black_tanks": black_tanks, "tanks": tanks, "propane": propane,
    "battery": battery, "shore": shore, "temperature": temperature, "humidity": humidity, "weather": weather, "doors": doors, "leaks": leaks,
    "alerts": alerts, "lights": lights, "internet": internet, "location": location, "trips": trips, "maintenance": maintenance,
    "awnings": awnings, "departure": departure, "rig": rig, "stairs": stair_lights,
}


async def answer(a: Ask, i: Intent) -> Part:
    """The answer to one topic. A module that fails costs only its own answer."""
    try:
        return await ANSWERS[i.kind](a, i)
    except Exception as exc:  # noqa: BLE001  (the type only: messages could hold readings or names)
        log.error("answering %s failed: %s", i.kind, type(exc).__name__)
        log.debug("details", exc_info=True)
        await a.session.rollback()
        return Part("I could not read that just now.", known=False, brief="")


async def equipment_names(session: AsyncSession, registry) -> list[str]:
    """Names and rooms of what questions can be about, so any room in this RV is understood."""
    out: list[str] = []
    if registry.is_enabled("smart_devices"):
        from rvcc.modules.smart_devices.models import SmartDevice

        out += [f"{r or ''} {n}" for n, r in (await session.execute(select(SmartDevice.name, SmartDevice.room).where(SmartDevice.enabled.is_(True)))).all()]
    if registry.is_enabled("compass"):
        from rvcc.modules import compass

        out += [f"{d.room} {d.name}" for d in compass.settings_from(registry).devices if d.enabled]
    return out
