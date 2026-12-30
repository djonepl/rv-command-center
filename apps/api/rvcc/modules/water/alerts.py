"""Which water alerts apply right now. The Alerts module raises, escalates and clears them; the Announcements
module decides who hears them, with its quiet hours and cool-downs.

Rules that hold for all of them:
- Running water is only judged by readings that are fresh. When contact is lost, an alert that is up stays as it
  is: nobody knows whether the water stopped.
- Water of a running freshwater fill raises no usage alert. A fill has its own: the target is reached, contact is lost, or
  it has been going on for very long. They stay on until the water stopped, also when somebody ended the fill before that.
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

from . import engine, fills, filltalk, report
from .models import WaterDay, WaterEvent, WaterFill, WaterHour, WaterIntake, WaterSession, WaterState

MODULE = "water"
FLOW, NIGHT, SESSION, BATTERY, OFFLINE, FILL = (f"water:{k}" for k in ("flow", "overnight", "session", "battery", "offline", "fill_full"))
HIGH, CYCLES, SLOW, LOST, SILENT, FILL_LOST, FILL_LONG = (f"water:{k}" for k in ("high", "cycles", "slow", "lost", "silent", "fill_lost", "fill_long"))
SHORT = (timedelta(minutes=1), 0.5)  # a run is short below both: time and gallons
FAST_FOR = timedelta(seconds=30)  # a high flow must last this long, one reading proves nothing
HIDDEN = 0.5  # gallons in a day that the counter shows although no flow was ever seen
NEWS = timedelta(hours=24)  # how long an unusual change of the counter is shown
LINGER = timedelta(minutes=10)  # a large session stays up this long after it ended
CONTACT = timedelta(minutes=2)  # older readings are not contact
BATTERY_BACK = 5  # percentage points above the limit before a low battery counts as solved
KEEP = 0.95  # a day's alert does not come and go when an estimate is replaced by a slightly smaller count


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


async def fill_by_day(session: AsyncSession, since, tz: ZoneInfo) -> dict:
    """{local day: gallons that went into the freshwater tank}"""
    fill: dict = {}
    for x in (await session.execute(select(WaterSession).where(
            WaterSession.category == fills.FILL, WaterSession.started_at >= datetime.combine(since, time(0), tz)))).scalars():
        d = x.started_at.astimezone(tz).date()
        fill[d] = fill.get(d, 0.0) + x.fill_gallons
    return fill


async def full_days(session: AsyncSession, today, first_day, tz: ZoneInfo, n: int) -> list[tuple]:
    """(day, direct use in gallons) for the days before today that the meter was read all day."""
    since = max(today - timedelta(days=n), first_day + timedelta(days=1))
    rows = (await session.execute(select(WaterDay).where(WaterDay.day >= since, WaterDay.day < today,
                                                         WaterDay.covered_seconds >= report.FULL_DAY * 86400).order_by(WaterDay.day))).scalars().all()
    if not rows:
        return []
    fill = await fill_by_day(session, since, tz)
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
    filling = await filltalk.watched(session, now)
    if (await w.connection_info(session, registry))["state"] != "connected":  # that has an alert of its own
        lost = _fill_lost(s, filling, filltalk.lost_for(row, None, False, now, s))
        return [*lost, *(_same(a) for a in active.values() if a.key not in {x.key for x in lost})]
    vals = await w._values(session, s)
    flow, stale = w._flow_now(s, vals, now)
    seen = st.last_at is not None and now - st.last_at <= CONTACT
    look = _Look(s, now, await w.local_zone(session, registry, s, row.timezone), st, flow, seen and flow is not None,
                 row.alerts_paused_until is not None and row.alerts_paused_until > now, active)
    fill_lost = _fill_lost(s, filling, filltalk.lost_for(row, flow, stale, now, s))
    lost = [] if filling is not None else await _lost(session, look, row)
    out = [*_battery(look, w._convert("battery", vals["battery"])), *fill_lost, *lost, *await _counter(session, look)]
    if not (fill_lost or lost):
        out += _offline(look, w, vals, row) or _silent(look, w, vals)
    if filling is not None:
        out += await _filling(session, registry, look, filling)
    elif not look.paused:
        out += await _running(session, look)
    if not look.paused:
        out += await _today(session, look, row)
        out += [*await _cycles(session, look), *await _slow(session, look)]
    return out


def _fill_lost(s, f: WaterFill | None, gone: timedelta | None) -> list[AlertCondition]:
    if f is None or f.status != "active" or gone is None or not s.alert_fill:
        return []
    return [AlertCondition(FILL_LOST, "critical", "Contact with the water meter lost during the fill",
                           "Check the tank and close the water. RVCC cannot see how much is running.", MODULE, s.total_entity)]


async def _lost(session: AsyncSession, k: _Look, row: WaterState) -> list[AlertCondition]:
    """Contact went away while water ran. Whether it stopped, nobody knows."""
    if not k.s.alert_lost or k.flow is not None or k.st.flow_at is None:
        return []
    ran = k.st.session is not None and k.st.session.ended_at is None
    if not ran:  # after ten minutes the session was closed at its last reading
        last = (await session.execute(select(WaterSession).order_by(WaterSession.started_at.desc()).limit(1))).scalars().first()
        ran = last is not None and last.ended_at is not None and not last.end_known and last.ended_at >= k.st.flow_at - CONTACT
    if not ran or (LOST not in k.active and k.now - k.st.flow_at < timedelta(minutes=k.s.alert_lost_minutes)):
        return []
    return [AlertCondition(LOST, "warning", "Contact with the water meter lost while water was running",
                           "It is not known whether the water stopped. Have a look.", MODULE, k.s.flow_entity)]


def _silent(k: _Look, w, vals: dict) -> list[AlertCondition]:
    """Home Assistant still shows values, but the meter has not reported for very long. Without water use that can be normal."""
    at = w._reported(vals)
    if not k.s.alert_silent or at is None or k.now - at <= timedelta(hours=k.s.quiet_hours):
        return []
    return [AlertCondition(SILENT, "warning", f"No news from the {k.s.name.lower()} for {k.s.quiet_hours:g} hours",
                           "Its last readings may be out of date. Run a tap for a moment to check.", MODULE, k.s.total_entity)]


async def _counter(session: AsyncSession, k: _Look) -> list[AlertCondition]:
    if not k.s.alert_counter:
        return []
    e = (await session.execute(select(WaterEvent).where(WaterEvent.kind.in_(("reset", "jump_ignored")), WaterEvent.at > k.now - NEWS)
                               .order_by(WaterEvent.at.desc()).limit(1))).scalars().first()
    if e is None:
        return []
    title = "The water meter's counter restarted" if e.kind == "reset" else "The water meter's counter made an impossible jump"
    return [AlertCondition(f"{MODULE}:counter:{e.id}", "info", title,
                           "Totals go on from there. " + ("Normal after new batteries." if e.kind == "reset" else "The jump was not counted."), MODULE, k.s.total_entity)]


async def _cycles(session: AsyncSession, k: _Look) -> list[AlertCondition]:
    s = k.s
    if not s.alert_cycles:
        return []
    rows = (await session.execute(select(WaterSession).where(WaterSession.ended_at > k.now - timedelta(minutes=s.alert_cycles_minutes),
                                                             WaterSession.fill_id.is_(None)))).scalars().all()
    n = sum(1 for x in rows if x.ended_at - x.started_at <= SHORT[0] and (x.gallons or 0.0) <= SHORT[1])
    if n < s.alert_cycles_count * (0.5 if CYCLES in k.active else 1):
        return []
    return [AlertCondition(CYCLES, "warning", "Water keeps starting and stopping",
                           f"At least {s.alert_cycles_count} short runs within {minutes(s.alert_cycles_minutes)}. A toilet valve or a dripping tap can do this.",
                           MODULE, s.flow_entity)]


async def _slow(session: AsyncSession, k: _Look) -> list[AlertCondition]:
    """Water in every single hour, or a counter that rises without any flow seen. The meter misses smaller leaks than these."""
    s = k.s
    if not s.alert_slow:
        return []
    top = engine.hour_of(k.now)
    since = top - timedelta(hours=s.alert_slow_hours)
    rows = {r.hour: r for r in (await session.execute(select(WaterHour).where(WaterHour.hour >= since, WaterHour.hour < top))).scalars()}
    never_quiet = len(rows) == s.alert_slow_hours and all(
        r.covered_seconds >= report.FULL_DAY * 3600 and (r.gallons > engine.EPS or r.flow_seconds > 0) for r in rows.values())
    hidden = (await session.execute(select(WaterIntake.end_at, WaterIntake.gallons).where(
        WaterIntake.kind == "flow", WaterIntake.fill_id.is_(None), WaterIntake.end_at > k.now - timedelta(hours=24)))).all()
    creeping = sum(g for _, g in hidden) >= HIDDEN and len({engine.hour_of(t) for t, _ in hidden}) >= 3
    if not (never_quiet or creeping):
        return []
    detail = (f"Water ran in every one of the last {s.alert_slow_hours} hours." if never_quiet
              else "The meter's counter keeps rising a little although no flow is seen.")
    return [AlertCondition(SLOW, "warning", "Possible slow leak", detail + " Check toilets, taps and connections. Smaller leaks can stay unseen.",
                           MODULE, s.total_entity)]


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
        return _held(k, FLOW, NIGHT, SESSION, HIGH)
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
    if s.alert_high and k.flow >= s.alert_high_gpm and k.st.fast_since is not None and k.now - k.st.fast_since >= FAST_FOR:
        out.append(AlertCondition(HIGH, "warning", f"Very high water flow: {k.flow:.1f} gallons per minute",
                                  "A burst hose or an open connection can do this. Check outside and under the RV.", MODULE, s.flow_entity))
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


def _goal(c: dict, s) -> str:
    return f"fill reached {volume(c['target_gallons'], s.volume_unit)}" if c["target_gallons"] else f"tank reached {c['target_pct'] or 100:.0f}%"


async def _filling(session: AsyncSession, registry, k: _Look, f: WaterFill) -> list[AlertCondition]:
    s = k.s
    if not s.alert_fill:
        return []
    if not k.contact:
        return _held(k, FILL, FILL_LONG)
    if _open(k) is None or (k.flow <= s.min_flow_gpm and not {FILL, FILL_LONG} & k.active.keys()):
        return []
    key = FILL
    if f.status == "done" and k.now - f.ended_at < timedelta(seconds=s.fill_repeat_seconds):
        return []  # a moment to walk to the tap
    t = await fills.tank(session, registry, s)
    c = await fills.current(session, f, t, k.flow, k.now)
    added = f"{volume(c['gallons'], s.volume_unit)} added. "
    if filltalk.full(c):
        title, severity = f"Freshwater {_goal(c, s)}, water still running", "critical"
    elif f.status == "done":
        title, severity = "Freshwater fill finished, water still running", "warning"
    elif k.now - f.started_at >= timedelta(minutes=s.fill_max_minutes):
        key, title, severity = FILL_LONG, f"Freshwater fill running for {minutes(s.fill_max_minutes)}", "warning"
    else:
        return []
    return [AlertCondition(key, severity, title, added + "Close the water at the tank inlet.", MODULE, s.flow_entity)]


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
        if c["target_reached"] and not c["target_gallons"]:
            out["percent"] = words.percent_words(c["target_pct"] or 100)
    return {k: v for k, v in out.items() if v}


async def announcement_override(session: AsyncSession, alert):
    """Water alerts are spoken like any other, unless that is turned off here. A critical one always is."""
    from rvcc.core.models import ModuleState
    from rvcc.modules import water as w
    from rvcc.modules.announcements import Override

    if alert.module != MODULE or alert.severity == "critical":
        return None
    row = await session.get(ModuleState, MODULE)
    return None if w.WaterSettings.model_validate((row.settings if row else None) or {}).announce_alerts else Override("skip")
