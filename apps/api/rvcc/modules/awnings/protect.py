"""Weather protection: when to say something about an awning that is, or may be, out, and the plain words for it.

The facts, the urgency and the timing are decided here. The notification service delivers (phones, screens, speakers, quiet hours,
history) and Atlas may choose the words of what is not urgent.

- Both awnings confirmed retracted by a person, with nothing moved or missed since: silence.
- A forecast is a "warning" at most. "urgent" and "critical" are for what is happening now.
- An awning whose position is not known is treated as possibly out, and the message says exactly that.
- Old or missing weather never ends a warning and never counts as calm. The Alerts module then says that protection is degraded.
"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core.contract import AlertCondition

from . import risk as rk
from .models import AwningEvent, AwningState

MODULE = "awnings"
CATEGORY = "awnings"
ROW = "weather"
GROUP = "awnings:weather"  # one conversation: a newer message replaces what the last one still says
ALERT = "awnings:weather"
NO_WEATHER = "awnings:no_weather"
SAMPLES = timedelta(minutes=95)
SEVERITY = ("info", "warning", "urgent", "critical")


@dataclass(frozen=True)
class Exposed:
    """One awning as far as the wind is concerned."""

    key: str
    name: str  # "front awning"
    exposure: str  # safe, probably_in, out, unsure
    status: str
    confidence: str
    position: float | None


@dataclass
class Message:
    event_id: str
    severity: str
    title: str
    text: str
    values: dict = field(default_factory=dict)
    written: dict = field(default_factory=dict)


@dataclass
class Decision:
    """What the last look came to."""

    risk: rk.Risk
    exposed: list[Exposed]
    level: int = 0  # 0 while nothing is exposed
    message: Message | None = None
    over: str | None = None  # the warning that was up has ended: cleared, secured


def names(items: list[Exposed], total: int = 2) -> str:
    if len(items) == total and total > 1:
        return "both awnings" if total == 2 else "all awnings"
    parts = [f"the {x.name}" for x in items]
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1] if parts else ""


def cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def hour_text(at: datetime, now: datetime, tz: ZoneInfo) -> str:
    """When, no more exact than an hourly forecast is."""
    if at - now < timedelta(minutes=45):
        return "within the hour"
    t = at.astimezone(tz)
    n = t.hour + (1 if t.minute >= 30 else 0)
    day = "" if t.date() == now.astimezone(tz).date() else " tomorrow"
    clock = "midnight" if n % 24 == 0 else "noon" if n == 12 else f"{(n - 1) % 12 + 1} {'AM' if n % 24 < 12 else 'PM'}"
    return f"around {clock}{day}"


def hour_words(at: datetime, now: datetime, tz: ZoneInfo) -> str:
    from rvcc.modules.atlas import words

    text = hour_text(at, now, tz)
    return " ".join(words.number_words(int(w)) if w.isdigit() else w for w in text.split())


def part_of_day(at: datetime, now: datetime, tz: ZoneInfo) -> str:
    """this afternoon, tonight, tomorrow morning"""
    t, today = at.astimezone(tz), now.astimezone(tz).date()
    part = "morning" if 5 <= t.hour < 12 else "afternoon" if 12 <= t.hour < 17 else "evening" if 17 <= t.hour < 21 else "night"
    night_belongs_to = (t - timedelta(hours=5)).date()
    if part == "night":
        return "tonight" if night_belongs_to <= today else "tomorrow night"
    return f"this {part}" if t.date() == today else f"tomorrow {part}"


def _state(x: list[Exposed], total: int) -> str:
    """Only what is known. "Appears" for everything that is an estimate."""
    many = len(x) > 1
    seen = all(e.confidence == "visual" and e.status != "moving" for e in x)
    if seen:
        verb = "are" if many else "is"
    else:
        verb = "appear to be" if many else "appears to be"
    kinds = {e.status for e in x}
    how = "extended" if kinds == {"extended"} else "partially extended" if kinds == {"partial"} else "out"
    return f"{cap(names(x, total))} {verb} {how}."


def _weather(r: rk.Reason, now: datetime, tz: ZoneInfo) -> str:
    mph = f"{r.mph:.0f} mph" if r.mph is not None else ""
    if r.kind == "alert":
        return f"{r.name} in effect for this area." if r.at is None else f"{r.name} for this area from {hour_text(r.at, now, tz)}."
    if r.kind == "storm":
        return "There is a thunderstorm in the area right now." if r.at is None else f"A thunderstorm is forecast {hour_text(r.at, now, tz)}."
    if r.kind == "rain":
        return f"Heavy rain is forecast {hour_text(r.at or now, now, tz)}."
    if r.kind == "rising":
        return f"The wind is picking up quickly. Gusts are {mph} now."
    what = "Wind gusts" if r.kind == "gust" else "Wind"
    if r.at is None:
        return f"{what} {'are' if r.kind == 'gust' else 'is'} {mph} now."
    return f"{what} up to {mph} {'are' if r.kind == 'gust' else 'is'} forecast {hour_text(r.at, now, tz)}."


def severity_of(r: rk.Reason) -> str:
    return SEVERITY[r.level] if r.at is None else "warning"


def build(d_risk: rk.Risk, exposed: list[Exposed], total: int, now: datetime, tz: ZoneInfo, person: str) -> Message:
    from rvcc.modules.atlas import words

    r = d_risk.main
    out = [e for e in exposed if e.exposure == "out"]
    unsure = [e for e in exposed if e.exposure != "out"]
    severity = severity_of(r)
    said = [_weather(r, now, tz)]
    if out:
        said.append(_state(out, total))
    if unsure:
        probably = all(e.exposure == "probably_in" for e in unsure)
        said.append(f"{cap(names(unsure, total))} should be in, but nobody has confirmed it." if probably
                    else f"I don't know for sure where {names(unsure, total)} {'are' if len(unsure) > 1 else 'is'}.")
    one = len(exposed) == 1
    it = "it" if one else "them"
    if severity == "critical":
        said.append(f"Please check {it} and retract {it} immediately if it is safe to do so.")
    elif severity == "urgent":
        said.append(f"Please bring {it} in now if it is safe to do so." if out else f"Please check {it} now.")
    else:
        said.append(f"Please bring {it} in before the weather picks up." if out and r.at is not None
                    else f"Please bring {it} in." if out else f"Could you check {it}?")
    title = {"critical": "Awnings: act now", "urgent": "Awnings: strong wind" if r.kind != "storm" else "Awnings: thunderstorm",
             "warning": "Awnings: rough weather is forecast" if r.at is not None else "Awnings: wind is picking up"}[severity]
    if not out:
        title = "Awnings: position not certain"
        event = "awning.unknown"
    else:
        event = ("awning.storm" if r.kind == "storm" else "awning.official" if r.kind == "alert" else "awning.rain" if r.kind == "rain"
                 else "awning.wind" if r.at is None else "awning.forecast")
    # Atlas's own words speak about one group of awnings. A mixed situation keeps the complete plain text.
    if out and unsure:
        event = "awning.mixed"
    group = out or unsure
    many = len(group) > 1
    v = {"awnings": names(group, total), "are": "are" if many else "is", "appear": "appear" if many else "appears", "them": "them" if many else "it",
         "their": "their" if many else "its"}
    w = dict(v)
    if r.mph is not None:
        v["speed"], w["speed"] = f"{words.number_words(r.mph)} miles per hour", f"{r.mph:.0f} mph"
    if r.at is not None:
        v["when"] = w["when"] = part_of_day(r.at, now, tz)
    if r.name:
        v["warning"] = w["warning"] = words.plain(r.name)
    text = " ".join(said)
    if event == "awning.mixed":
        v["message"] = w["message"] = text
    if person and severity in ("urgent", "critical"):
        text = f"{person}, {text[0].lower() + text[1:] if not text.startswith(r.name or '|') else text}"
    return Message(event, severity, title, text, v, w)


def cleared(total_out: list[Exposed], total: int, person: str) -> Message:
    v = {"awnings": names(total_out, total) if total_out else "both awnings"}
    return Message("awning.clear", "info", "Awnings: conditions have improved",
                   "The wind and storm warning for the awnings is over. Conditions have improved, but check outside before you extend them again.",
                   v, dict(v))


def exposed_at(items: list[Exposed], level: int) -> list[Exposed]:
    """Which awnings this weather matters for. One that is probably in only matters when it gets serious."""
    return [x for x in items if x.exposure in ("out", "unsure") or (x.exposure == "probably_in" and level >= 2)]


def repeat_after(severity: str, s) -> timedelta:
    return timedelta(minutes={"critical": s.repeat_critical_minutes, "urgent": s.repeat_urgent_minutes}.get(severity, s.repeat_minutes))


def decide(st: dict, r: rk.Risk, items: list[Exposed], s, now: datetime, tz: ZoneInfo) -> Decision:
    """st: what was said before (changed in place): level, severity, now, awnings, at, since, calm_since."""
    total = len(items)
    up = bool(st.get("level"))
    if not r.known:
        return Decision(r, exposed_at(items, 0), st.get("level", 0))  # nothing new to go by, and nothing is over either
    hit = exposed_at(items, r.level) if r.level else []
    if hit:
        st.pop("calm_since", None)
        m = build(r, hit, total, now, tz, s.address_name)
        current = r.main.at is None
        keys = sorted(x.key for x in hit)
        worse = SEVERITY.index(m.severity) > SEVERITY.index(st.get("severity", "info")) or r.level > st.get("level", 0)
        due = (not up or worse or (current and not st.get("now")) or not set(keys) <= set(st.get("awnings", []))
               or now - datetime.fromisoformat(st["at"]) >= repeat_after(m.severity, s))
        if due:
            st.update(level=r.level, severity=m.severity, now=current, awnings=keys, at=now.isoformat(), since=st.get("since") or now.isoformat(),
                      title=m.title, text=m.text)
        return Decision(r, hit, r.level, m if due else None)
    if not up:
        return Decision(r, [], 0)
    if r.level:  # the weather is the same, the awnings are in
        st.clear()
        return Decision(r, [], 0, over="secured")
    calm = datetime.fromisoformat(st["calm_since"]) if st.get("calm_since") else now
    st["calm_since"] = calm.isoformat()
    if now - calm < timedelta(minutes=s.calm_minutes):
        return Decision(r, exposed_at(items, 0), st["level"])
    st.clear()
    left = [x for x in items if x.exposure in ("out", "unsure")]
    return Decision(r, left, 0, cleared(left, total, s.address_name) if left else None, "cleared")


# ---- reading, saving and handing over ------------------------------------------------------------------------------
def limits(s) -> rk.Limits:
    return rk.Limits(s.wind_advisory_mph, s.gust_advisory_mph, s.high_wind_mph, s.severe_wind_mph, s.rise_mph, s.heavy_rain_in,
                     s.lookahead_hours, timedelta(minutes=s.weather_max_age_minutes), s.watch_storms, s.watch_alerts)


async def look(session: AsyncSession, registry, s, now: datetime, data: dict | None) -> rk.Risk:
    """The weather as the Weather module has it right now, judged by the owner's limits."""
    from rvcc.modules.control_center import telemetry

    if registry is None or not registry.is_enabled("weather"):
        return rk.Risk(False, "off")
    row = (await telemetry.latest(session, ["weather.current"])).get("weather.current")
    w = row.value if row is not None and isinstance(row.value, dict) else None
    samples = [(datetime.fromisoformat(t), g) for t, g in (data or {}).get("samples", [])]
    return rk.assess(w, row.observed_at if row else None, limits(s), samples, now, holding=bool((data or {}).get("level")),
                     simulated=row is not None and row.source == telemetry.SIMULATED)


def sample(data: dict, r: rk.Risk, now: datetime) -> bool:
    """Keep the gusts of the last hour and a half, one per weather update. True when there was a new one."""
    old = data.get("samples", [])
    if not r.known or r.gust_mph is None or r.observed_at is None:
        return False
    at = r.observed_at.isoformat()
    if old and old[-1][0] == at:
        return False
    data["samples"] = [x for x in old if now - datetime.fromisoformat(x[0]) <= SAMPLES][-30:] + [[at, round(r.gust_mph, 1)]]
    return True


async def run(session: AsyncSession, registry, s, items: list[Exposed], tz: ZoneInfo, now: datetime) -> Decision:
    """Look, decide, write it down and hand the message over. Commits."""
    row = await session.get(AwningState, ROW, with_for_update=True)
    if row is None:
        row = AwningState(key=ROW, data={})
        session.add(row)
    data = dict(row.data or {})
    r = await look(session, registry, s, now, data)
    sample(data, r, now)
    st = dict(data.get("up") or {})
    d = decide(st, r, items, s, now, tz) if s.protection else Decision(r, [])
    if not s.protection:
        st = {}
    data["up"], data["level"] = st, st.get("level", 0)
    if data != row.data:
        row.data = data
    m = d.message
    if m is not None and m.event_id != "awning.clear":
        session.add(AwningEvent(id=uuid.uuid4(), at=now, awning=None, kind="weather_warning", data={
            "severity": m.severity, "text": m.text, "awnings": [x.key for x in d.exposed], "reasons": [x.out() | {
                "at": x.at.isoformat() if x.at else None, "until": x.until.isoformat() if x.until else None} for x in r.reasons[:4]]}))
    if d.over:
        session.add(AwningEvent(id=uuid.uuid4(), at=now, awning=None, kind="weather_over", data={"why": d.over}))
        await _resolve(session, registry, "The awnings are in." if d.over == "secured" else "The weather calmed down.", now)
    if m is not None and not (await _acknowledged(session, registry, s, m, now)):
        await _send(session, registry, s, m, now)
    await session.commit()
    return d


async def _acknowledged(session: AsyncSession, registry, s, m: Message, now: datetime) -> bool:
    """Somebody has marked the last reminder as seen: the same again can wait. Something worse can't, and neither can danger."""
    if m.severity == "critical" or m.event_id == "awning.clear" or not registry.is_enabled("notifications"):
        return False
    from rvcc.modules.notifications import logic
    from rvcc.modules.notifications.models import Item

    last = (await session.execute(select(Item).where(Item.group_key == GROUP, Item.severity != "info").order_by(Item.created_at.desc()).limit(1))).scalars().first()
    return (last is not None and last.state in ("active", "expired") and last.acknowledged_at is not None
            and now - last.acknowledged_at < timedelta(minutes=s.seen_minutes) and logic.RANK[m.severity] <= logic.RANK[last.severity])


async def _send(session: AsyncSession, registry, s, m: Message, now: datetime) -> None:
    """Without the notification service the speakers still say it: from the alert, like any other."""
    if not registry.is_enabled("notifications"):
        return
    from rvcc.modules import notifications as nt

    wait = repeat_after(m.severity, s) if m.severity != "info" else timedelta(minutes=30)
    await nt.notify(session, registry, nt.Notice(
        module=MODULE, key=f"{GROUP}:{int(now.timestamp())}", severity=m.severity, title=m.title, text=m.text, event_id=m.event_id,
        values=m.values, written=m.written, person=s.address_name or None, category=CATEGORY, group=GROUP,
        expires_at=now + max(wait, timedelta(minutes=10)), url="/awnings"), now=now)


async def _resolve(session: AsyncSession, registry, reason: str, now: datetime) -> None:
    if registry.is_enabled("notifications"):
        from rvcc.modules import notifications as nt

        await nt.resolve(session, GROUP, reason, now=now)


# ---- what the Alerts module shows ----------------------------------------------------------------------------------
PROBLEM = {
    "off": "The Weather module is turned off.", "none": "There is no weather information yet.",
    "old": "The weather information is out of date.",
}


def conditions(s, r: rk.Risk, items: list[Exposed], st: dict, now: datetime, tz: ZoneInfo) -> list[AlertCondition]:
    if not s.protection:
        return []
    out = []
    level = r.level if r.known else st.get("level", 0)
    hit = exposed_at(items, level) if level else []
    if r.known and hit:
        m = build(r, hit, len(items), now, tz, "")
        out.append(AlertCondition(ALERT, {"urgent": "critical"}.get(m.severity, m.severity), m.title, m.text, MODULE, None))
    elif not r.known:
        maybe = [x for x in items if x.exposure in ("out", "unsure")]
        if maybe:
            many = len(maybe) > 1
            if st.get("level"):  # nobody knows whether that is over
                out.append(AlertCondition(ALERT, {"urgent": "critical"}.get(st["severity"], st["severity"]), st["title"], st["text"], MODULE, None))
            out.append(AlertCondition(NO_WEATHER, "warning", "Awning weather protection is degraded",
                                      f"{PROBLEM.get(r.problem, PROBLEM['none'])} {cap(names(maybe, len(items)))} may be out, and RVCC cannot warn about "
                                      f"wind right now. Watch the weather yourself, or bring {'them' if many else 'it'} in.", MODULE, None))
    return out
