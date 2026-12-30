"""What is left in the freshwater tank, and for how long. Always an estimate.

The meter sees water going into the tank, never water the pump takes out. The tank sensor only knows steps, but the moment it
changes the level is known well: it just passed that mark. So the estimate starts from the last such moment (or from the end of
the last fill), subtracts what the household usually takes from the tank per day, and stays inside what the sensor says now.

How much is usual comes from earlier falls of the level. Days on which water was used directly from the city connection are
left out of the time: the pump was idle then. Nothing here is added to the water that came in, and city water is never
subtracted from the tank.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import fills
from .models import WaterDay, WaterFill

LOOK_BACK = timedelta(days=90)
CITY_DAY = 3.0  # gallons used directly in a day from which the RV counts as connected to city water
GAP = timedelta(hours=1)  # a change across a longer silence of the sensor has no known moment
DRAIN_GPH = 20.0  # gallons per hour: faster is draining the tank, not using it
MIN_PUMP = timedelta(hours=6)  # shorter falls say nothing about a day
ENOUGH = timedelta(days=1)  # pump time needed before an average is shown
RECENT = timedelta(hours=12)


@dataclass(frozen=True)
class Anchor:
    """A moment at which the level was known."""

    at: datetime
    pct: float
    kind: str  # sensor, fill


def crossings(samples: list[tuple[datetime, float | None]]) -> list[Anchor]:
    """When the stepped sensor changed, the water was at the higher of the two marks."""
    out: list[Anchor] = []
    prev = lost = None
    for at, v in samples:
        if v is None:
            lost = lost or at
            continue
        fresh_enough = lost is None or at - lost <= GAP
        if prev is not None and abs(v - prev) >= fills.SAME_LEVEL and fresh_enough and v - prev > -fills.SENSOR_STEP - fills.SAME_LEVEL:
            out.append(Anchor(at, max(v, prev), "sensor"))
        prev, lost = v, None
    return out


def pump_time(start: datetime, end: datetime, city: set[date], tz: ZoneInfo) -> timedelta:
    """The time between two moments, without the days on city water."""
    total, t = timedelta(0), start
    while t < end:
        day = t.astimezone(tz).date()
        stop = min(end, datetime.combine(day + timedelta(days=1), time(0), tz))
        if day not in city:
            total += stop - t
        t = stop
    return total


def usual(anchors: list[Anchor], filled: list[tuple[datetime, datetime]], capacity: float, city: set[date], tz: ZoneInfo) -> tuple[float | None, timedelta]:
    """(gallons per day from the tank, the pump time it is based on), from falls of the level without a fill in between."""
    gallons, spent = 0.0, timedelta(0)
    for a, b in zip(anchors, anchors[1:]):
        if b.pct > a.pct - fills.SAME_LEVEL or any(s < b.at and e > a.at for s, e in filled):
            continue
        used, took = (a.pct - b.pct) / 100 * capacity, pump_time(a.at, b.at, city, tz)
        if took < MIN_PUMP or used / (took.total_seconds() / 3600) > DRAIN_GPH:
            continue
        gallons, spent = gallons + used, spent + took
    return (gallons / (spent.total_seconds() / 86400) if spent >= ENOUGH else None), spent


def judge(anchor: Anchor | None, now_pct: float | None, rate: float | None, pumped: timedelta, capacity: float | None, now: datetime) -> dict:
    """The level now. low/high: what the sensor allows."""
    if anchor is None and now_pct is None:
        return {"pct": None, "low_pct": None, "high_pct": None, "confidence": None}
    pct = anchor.pct if anchor is not None else now_pct
    if anchor is not None and rate and capacity:
        pct = max(0.0, pct - rate * pumped.total_seconds() / 86400 / capacity * 100)
    low, high, off = None, None, 0.0
    if now_pct is not None:
        low, high = now_pct, min(100.0, now_pct + fills.SENSOR_STEP) if now_pct < 100 else 100.0
        inside = min(max(pct, low), high)
        off, pct = abs(inside - pct), inside
    if anchor is None or off > fills.MISMATCH:
        confidence = "low"
    elif now_pct is None:
        confidence = "low" if pumped > RECENT else "medium"
    elif pumped <= RECENT and now - anchor.at <= timedelta(days=2):
        confidence = "high"
    else:
        confidence = "medium" if rate else "low"
    return {"pct": pct, "low_pct": low, "high_pct": high, "confidence": confidence}


async def _city_days(session: AsyncSession, since: date, tz: ZoneInfo, today: date, today_direct: float) -> set[date]:
    from .alerts import fill_by_day

    fill = await fill_by_day(session, since, tz)
    rows = (await session.execute(select(WaterDay).where(WaterDay.day >= since))).scalars()
    out = {r.day for r in rows if r.gallons + r.late_gallons - fill.get(r.day, 0.0) >= CITY_DAY}
    return out | {today} if today_direct >= CITY_DAY else out


async def stock(session: AsyncSession, t: fills.Tank, now: datetime, tz: ZoneInfo, filling: dict | None, today_direct: float) -> dict | None:
    """The tank for the page. None without a tank sensor and without a single fill: then nothing is known."""
    since = now - LOOK_BACK
    done = (await session.execute(select(WaterFill).where(WaterFill.status == "done", WaterFill.ended_at > since)
                                  .order_by(WaterFill.ended_at))).scalars().all()
    if t.pct is None and not done and filling is None:
        return None
    samples: list = []
    if t.key is not None:
        from rvcc.modules.compass.models import CompassSample

        samples = [tuple(x) for x in (await session.execute(select(CompassSample.at, CompassSample.value).where(
            CompassSample.device_key == t.key, CompassSample.at > since, CompassSample.at <= now).order_by(CompassSample.at))).all()]
    ended = [Anchor(f.ended_at, f.est_end_pct, "fill") for f in done if f.est_end_pct is not None]
    anchors = sorted([*crossings(samples), *ended], key=lambda a: a.at)
    city = await _city_days(session, since.astimezone(tz).date(), tz, now.astimezone(tz).date(), today_direct)
    rate, based = usual(anchors, [(f.started_at, f.ended_at) for f in done], t.capacity, city, tz) if t.capacity else (None, timedelta(0))
    last = done[-1] if done else None
    anchor = anchors[-1] if anchors else None
    if filling is not None:
        level = {"pct": filling["est_pct"], "low_pct": filling["low_pct"], "high_pct": filling["high_pct"], "confidence": filling["confidence"]}
    else:
        level = judge(anchor, t.pct, rate, pump_time(anchor.at, now, city, tz) if anchor else timedelta(0), t.capacity, now)
    gal = (lambda p: round(p / 100 * t.capacity, 2) if p is not None and t.capacity else None)
    left = gal(level["pct"])
    out = {"gallons": left, "low_gallons": gal(level["low_pct"]), "high_gallons": gal(level["high_pct"]),
           "pct": round(level["pct"], 1) if level["pct"] is not None else None, "confidence": level["confidence"],
           "since": anchor.at if anchor else None, "since_kind": anchor.kind if anchor else None,
           "per_day": round(rate, 2) if rate else None, "per_day_from_days": round(based.total_seconds() / 86400, 1),
           "days_left": round(left / rate, 1) if rate and left is not None and filling is None else None,
           "on_city_water": now.astimezone(tz).date() in city, "last_fill": None}
    if last is not None:
        m = (await fills.measured(session, [last.id]))[last.id]
        out["last_fill"] = {"ended_at": last.ended_at, "gallons": round(m["gallons"], 4), "estimated": m["estimated"]}
    return out
