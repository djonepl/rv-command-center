"""Which water alerts apply right now. The Alerts module raises, escalates and clears them; the Announcements
module decides who hears them, with its quiet hours and cool-downs.

Rules that hold for all of them:
- Running water is only judged by readings that are fresh. When contact is lost, an alert that is up stays as it
  is: nobody knows whether the water stopped.
- Water of a running freshwater fill raises no usage alert. A fill has its own: the tank reached its target, or
  the fill has been going on for very long.
- A pause silences usage alerts, not the ones about the meter or about a tank that is full.
- The meter can miss small flows, so nothing here is called a leak.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core.contract import AlertCondition

from . import engine, fills, report
from .models import WaterDay, WaterFill, WaterSession, WaterState

MODULE = "water"
FLOW, NIGHT, SESSION, BATTERY, OFFLINE, FILL = (f"water:{k}" for k in ("flow", "overnight", "session", "battery", "offline", "fill_full"))
RUNNING = (FLOW, NIGHT, SESSION, FILL)  # say something about water that runs
LINGER = timedelta(minutes=10)  # a large session stays up this long after it ended
CONTACT = timedelta(minutes=2)  # older readings are not contact
BATTERY_BACK = 5  # percentage points above the limit before a low battery counts as solved
KEEP = 0.95  # a day's alert does not come and go when an estimate is replaced by a slightly smaller count
FULL_DAY = 0.9  # share of a day the meter must have been read for the day to count in a baseline


def volume(gallons: float, unit: str) -> str:
    v = gallons if unit == "gal" else gallons * 3.785411784
    return f"{v:.0f} {'gallons' if unit == 'gal' else 'liters'}" if v >= 1.5 else f"{v:.1f} {'gallons' if unit == 'gal' else 'liters'}"


def minutes(n: float) -> str:
    return f"{n:g} minute{'' if n == 1 else 's'}"


def night_since(start: datetime, now: datetime, begin: str, end: str, need: timedelta, tz: ZoneInfo) -> datetime | None:
    """When water that has run since `start` had been running for `need` inside the night hours."""
    if begin == end:
        return None
    b, e = time.fromisoformat(begin), time.fromisoformat(end)
    day = start.astimezone(tz).date() - timedelta(days=1)
    while day <= now.astimezone(tz).date():
        lo = datetime.combine(day, b, tz)
        hi = datetime.combine(day if e > b else day + timedelta(days=1), e, tz)
        at = max(start, lo) + need
        if at <= hi and at <= now:
            return at
        day += timedelta(days=1)
    return None


async def full_days(session: AsyncSession, today, first_day, tz: ZoneInfo, n: int) -> list[tuple]:
    """(day, direct use in gallons) for the days before today that the meter was read all day."""
    since = max(today - timedelta(days=n), first_day + timedelta(days=1))
    rows = (await session.execute(select(WaterDay).where(WaterDay.day >= since, WaterDay.day < today,
                                                         WaterDay.covered_seconds >= FULL_DAY * 86400).order_by(WaterDay.day))).scalars().all()
    if not rows:
        return []
    fill: dict = {}
    for x in (await session.execute(select(WaterSession).where(
            WaterSession.category == fills.FILL, WaterSession.started_at >= datetime.combine(since, time(0), tz)))).scalars():
        d = x.started_at.astimezone(tz).date()
        fill[d] = fill.get(d, 0.0) + x.fill_gallons
    return [(r.day, max(0.0, r.gallons + r.late_gallons - fill.get(r.day, 0.0))) for r in rows]


@dataclass
class _Look:
    """What the checks look at, read once."""

    s: object
    now: datetime
    tz: ZoneInfo
    st: engine.State
    flow: float | None  # None: not known right now
    contact: bool
    paused: bool
    active: dict  # key -> the alert that is up


async def conditions(session: AsyncSession, registry, now: datetime) -> list[AlertCondition]:
    from rvcc.modules import water as w
    from rvcc.modules.control_center.models import Alert

    s = w.settings_from(registry)
    active = {a.key: a for a in (await session.execute(select(Alert).where(
        Alert.cleared_at.is_(None), Alert.key.like(f"{MODULE}:%")))).scalars()}
    row = await session.get(WaterState, 1)
    if row is None:
        return []
    st = engine.State.load(row.data)
    if (await w.connection_info(session, registry))["state"] != "connected":  # that has an alert of its own
        return [_same(a) for a in active.values()]
    vals = await w._values(session, s)
    flow, _ = w._flow_now(s, vals, now)
    seen = st.last_at is not None and now - st.last_at <= CONTACT
    look = _Look(s, now, await w.local_zone(session, registry, s, row.timezone), st, flow, seen and flow is not None,
                 row.alerts_paused_until is not None and row.alerts_paused_until > now, active)
    filling = await fills.active(session)
    out = [*_battery(look, w._convert("battery", vals["battery"])), *_offline(look, w, vals, row)]
    if filling is not None:
        out += await _filling(session, registry, look, filling)
    elif not look.paused:
        out += await _running(session, look)
    if not look.paused:
        out += await _today(session, look, row)
    return out


def _same(a) -> AlertCondition:
    return AlertCondition(a.key, a.severity, a.title, a.detail, a.module, a.entity_id)


def _held(k: _Look, *keys: str) -> list[AlertCondition]:
    return [_same(k.active[x]) for x in keys if x in k.active]


def _battery(k: _Look, pct: float | None) -> list[AlertCondition]:
    if not k.s.alert_battery:
        return []
    if pct is None:  # not reported: neither a reason to warn nor to say it is solved
        return _held(k, BATTERY)
    if pct > k.s.battery_low_pct + (BATTERY_BACK if BATTERY in k.active else 0):
        return []
    return [AlertCondition(BATTERY, "warning", f"{k.s.name} battery low: {pct:.0f}%",
                           "Replace the batteries soon. Without the meter no water use is counted.", MODULE, k.s.battery_entity)]


def _offline(k: _Look, w, vals: dict, row: WaterState) -> list[AlertCondition]:
    problem = w._problem("total", k.s.total_entity, vals["total"])
    if not k.s.alert_offline or problem in (None, "not_set"):
        return []
    v = vals["total"]
    since = (v.last_changed if v is not None and v.found and v.last_changed else None) or k.st.confirmed_at or row.tracking_since
    if OFFLINE not in k.active and k.now - since < timedelta(minutes=k.s.alert_offline_minutes):
        return []
    return [AlertCondition(OFFLINE, "warning", f"{k.s.name} disconnected",
                           "Home Assistant gets no readings from it. Water used now is not shown until it is back. "
                           "Check the meter's batteries and its Bluetooth connection.", MODULE, k.s.total_entity)]


def _open(k: _Look) -> engine.Session | None:
    """The running session. A stop that may still turn out to be a short pause has not ended it."""
    x = k.st.session
    if x is None or (x.ended_at is not None and k.now - x.ended_at > timedelta(seconds=k.s.merge_seconds)):
        return None
    return x


async def _running(session: AsyncSession, k: _Look) -> list[AlertCondition]:
    s, out = k.s, []
    if not k.contact:
        return _held(k, FLOW, NIGHT, SESSION)
    x = _open(k)
    last_fill = await session.scalar(select(WaterFill.ended_at).where(WaterFill.status == "done").order_by(WaterFill.ended_at.desc()).limit(1))
    stored = await session.scalar(select(WaterSession).where(WaterSession.id == uuid.UUID(x.id))) if x is not None else None
    if x is not None:
        start = max(x.started_at, last_fill) if last_fill else x.started_at
        gallons = x.gallons()[0]
        ran = k.now - start
        # A short pause inside a session raises nothing new, but doesn't end what is up either.
        judge = k.flow > s.min_flow_gpm or bool({FLOW, NIGHT} & k.active.keys())
        day_at = start + timedelta(minutes=s.alert_flow_minutes) if s.alert_flow else None
        night_at = night_since(start, k.now, s.night_start, s.night_end, timedelta(minutes=s.alert_night_minutes), k.tz) if s.alert_night else None
        long = s.alert_long and ran >= timedelta(minutes=s.alert_long_minutes)
        if judge:
            at_night = night_at is not None and (day_at is None or night_at <= day_at)
            due = at_night or (day_at is not None and k.now >= day_at)
            so_far = "" if start > x.started_at else f"About {volume(gallons, s.volume_unit)} so far. "
            if long:
                out.append(AlertCondition(NIGHT if at_night else FLOW, "critical", f"Water still running after {minutes(s.alert_long_minutes)}",
                                          so_far + "Check taps, toilets, hoses and appliances. Close the city water if nobody is using it.",
                                          MODULE, s.flow_entity))
            elif due:
                title = (f"Water running at night for {minutes(s.alert_night_minutes)}" if at_night
                         else f"Water running for {minutes(s.alert_flow_minutes)}")
                out.append(AlertCondition(NIGHT if at_night else FLOW, "warning", title, so_far + "Is somebody using it?", MODULE, s.flow_entity))
    if s.alert_session:
        size = None
        if x is not None and (stored is None or stored.category != fills.FILL):
            size = gallons
        if size is None or size < s.alert_session_gallons:
            done = (await session.execute(select(WaterSession).where(WaterSession.ended_at > k.now - LINGER)
                                          .order_by(WaterSession.gallons.desc().nulls_last()))).scalars().all()
            size = next((d.gallons for d in done if d.category != fills.FILL and d.gallons), None)
        if size is not None and size >= s.alert_session_gallons:
            out.append(AlertCondition(SESSION, "warning", f"More than {volume(s.alert_session_gallons, s.volume_unit)} in one go",
                                      f"{volume(size, s.volume_unit)} so far." if x is not None else f"It was {volume(size, s.volume_unit)}.",
                                      MODULE, s.total_entity))
    return out


async def _filling(session: AsyncSession, registry, k: _Look, f: WaterFill) -> list[AlertCondition]:
    s = k.s
    if not s.alert_fill:
        return []
    if not k.contact:
        return _held(k, FILL)
    if _open(k) is None or (k.flow <= s.min_flow_gpm and FILL not in k.active):
        return []
    t = await fills.tank(session, registry, s)
    c = await fills.current(session, f, t, k.flow, k.now)
    added = f"{volume(c['gallons'], s.volume_unit)} added. "
    if c["target_reached"] or (c["capacity_gal"] and c["gallons"] >= c["capacity_gal"]):
        title = f"Freshwater tank reached {c['target_pct'] or 100:.0f}%, water still running"
    elif k.now - f.started_at >= timedelta(minutes=s.fill_max_minutes):
        title = f"Freshwater fill running for {minutes(s.fill_max_minutes)}"
    else:
        return []
    return [AlertCondition(FILL, "warning", title, added + "Close the water at the tank inlet.", MODULE, s.flow_entity)]


async def _today(session: AsyncSession, k: _Look, row: WaterState) -> list[AlertCondition]:
    """Direct use today against the limit and against the usual day. Filling the tank is not use."""
    s = k.s
    if not (s.alert_day or s.alert_unusual):
        return []
    today = k.now.astimezone(k.tz).date()
    pending = report.by_day(engine.pending(k.st, k.now), k.tz).get(today, 0.0)
    total = report.with_estimate(await report.one_day(session, today), pending)["gallons"]
    if not total:
        return []
    begin = datetime.combine(today, time(0), k.tz)
    used = report.divided(total, await report.split(session, begin, k.now + timedelta(seconds=1)))["direct_gallons"]
    out = []

    def over(key: str, limit: float) -> bool:
        return used >= limit * (KEEP if key in k.active else 1)

    key = f"{MODULE}:daily:{today}"
    if s.alert_day and over(key, s.alert_day_gallons):
        out.append(AlertCondition(key, "warning", f"More than {volume(s.alert_day_gallons, s.volume_unit)} of water today",
                                  f"{volume(used, s.volume_unit)} used so far.", MODULE, s.total_entity))
    if s.alert_unusual:
        days = await full_days(session, today, row.tracking_since.astimezone(k.tz).date(), k.tz, 30)
        key = f"{MODULE}:unusual:{today}"
        if len(days) >= s.alert_unusual_days:
            usual = sum(g for _, g in days) / len(days)
            if over(key, max(usual * (1 + s.alert_unusual_pct / 100), s.alert_unusual_min_gallons)):
                out.append(AlertCondition(key, "warning", "More water than usual today",
                                          f"{volume(used, s.volume_unit)} used so far. A usual day is {volume(usual, s.volume_unit)}.",
                                          MODULE, s.total_entity))
    return out


# ---- what Atlas can say about them -------------------------------------------------------------------------
async def spoken_facts(session: AsyncSession, registry, key: str, recovery: bool, now: datetime) -> dict[str, str]:
    """The placeholders of the water events (atlas/events.py). Only what is known right now."""
    from rvcc.modules import water as w
    from rvcc.modules.atlas import words

    s = w.settings_from(registry)
    out = {"person": s.address_name}
    row = await session.get(WaterState, 1)
    if row is None:
        return out

    def amount(gallons: float | None) -> str | None:
        if gallons is None:
            return None
        v = gallons if s.volume_unit == "gal" else gallons * 3.785411784
        n, unit = round(v), "gallon" if s.volume_unit == "gal" else "liter"
        return f"{words.number_words(n)} {unit}{'' if n == 1 else 's'}" if n >= 1 else None

    st = engine.State.load(row.data)
    x = st.session if st.session is not None and st.session.ended_at is None else None
    kind = key.split(":")[1]
    if kind in ("flow", "overnight", "session"):
        if x is not None and not recovery:
            out["gallons"] = amount(x.gallons()[0])
            out["duration"] = words.duration_words((now - x.started_at).total_seconds())
        elif x is None:
            last = (await session.execute(select(WaterSession).where(WaterSession.ended_at > now - LINGER)
                                          .order_by(WaterSession.ended_at.desc()).limit(1))).scalars().first()
            if last is not None:
                out["gallons"] = amount(last.gallons)
                out["duration"] = words.duration_words((last.ended_at - last.started_at).total_seconds())
    elif kind in ("daily", "unusual") and not recovery:
        tz = await w.local_zone(session, registry, s, row.timezone)
        today = now.astimezone(tz).date()
        total = report.with_estimate(await report.one_day(session, today), report.by_day(engine.pending(st, now), tz).get(today, 0.0))["gallons"]
        fill = await report.split(session, datetime.combine(today, time(0), tz), now + timedelta(seconds=1))
        out["gallons"] = amount(report.divided(total, fill)["direct_gallons"])
    elif kind == "fill_full" and not recovery and (f := await fills.active(session)) is not None:
        c = await fills.current(session, f, await fills.tank(session, registry, s), None, now)
        out["gallons"] = amount(c["gallons"])
        if c["target_reached"]:
            out["percent"] = words.percent_words(c["target_pct"] or 100)
    return {k: v for k, v in out.items() if v}


# ---- announcements about a fill ------------------------------------------------------------------------------
@dataclass(frozen=True)
class Notice:
    event_id: str
    text: str
    values: dict


async def fill_progress(session: AsyncSession, registry, s, now: datetime, flow: float | None) -> list[Notice]:
    """What a running fill has to say: once at the set level, once when it has what it needs and the water is off."""
    f = await fills.active(session)
    if f is None or not s.announce_fill:
        return []
    c = await fills.current(session, f, await fills.tank(session, registry, s), flow, now)
    low, goal, said = c["low_pct"], c["target_pct"] or 100.0, set(f.notices or [])
    if low is None:
        return []
    mark = s.fill_notice_pct
    if mark and mark < goal and "level" not in said and low >= mark:
        f.notices = [*said, "level"]
        if (f.start_pct is None or f.start_pct < mark) and not c["target_reached"]:
            return [_level(s, low)]
        said = set(f.notices)
    if c["target_reached"] and flow is not None and flow <= s.min_flow_gpm and "complete" not in said and c["gallons"] >= 1:
        f.notices = [*said, "complete"]
        return [_complete(s, c["gallons"])]
    return []


def _level(s, pct: float) -> Notice:
    from rvcc.modules.atlas import words

    return Notice("water.fill_level", f"The freshwater tank is about {pct:.0f} percent full.",
                  {"percent": words.percent_words(pct), "person": s.address_name})


def _complete(s, gallons: float) -> Notice:
    from rvcc.modules.atlas import words

    said = volume(gallons, s.volume_unit)
    return Notice("water.fill_complete", f"Freshwater filling complete. {said} added.",
                  {"gallons": words.digits_to_words(said) if "." not in said else None, "person": s.address_name})


async def fill_finished(session: AsyncSession, s, f: WaterFill) -> list[Notice]:
    """A person ended the fill."""
    gallons = (await fills.measured(session, [f.id]))[f.id]["gallons"]
    if not s.announce_fill or "complete" in (f.notices or []) or gallons < 1:
        return []
    f.notices = [*(f.notices or []), "complete"]
    return [_complete(s, gallons)]


async def speak(session: AsyncSession, registry, notices: list[Notice], now: datetime) -> None:
    """Into the announcement queue: its speakers, quiet hours and voices apply. Commits."""
    from rvcc.modules import announcements as ann

    if registry is None or not registry.is_enabled(ann.MODULE):
        return
    for n in notices:
        await ann.queue_text(session, n.text, None, kind="manual", severity="info", event_id=n.event_id, now=now,
                             values={k: v for k, v in n.values.items() if v})


async def announcement_override(session: AsyncSession, alert):
    """Water alerts are spoken like any other, unless that is turned off here. A critical one always is."""
    from rvcc.core.models import ModuleState
    from rvcc.modules import water as w
    from rvcc.modules.announcements import Override

    if alert.module != MODULE or alert.severity == "critical":
        return None
    row = await session.get(ModuleState, MODULE)
    return None if w.WaterSettings.model_validate((row.settings if row else None) or {}).announce_alerts else Override("skip")
