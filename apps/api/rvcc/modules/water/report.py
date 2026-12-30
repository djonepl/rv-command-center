"""Totals, averages and graphs from the stored history."""

from calendar import monthrange
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import WaterDay, WaterEvent, WaterFill, WaterHour, WaterIntake, WaterSession, WaterState


FULL_DAY = 0.9  # share of a day the meter must have been read for the day to count in an average


def r1(v: float | None, digits: int = 4) -> float | None:
    return None if v is None else round(v, digits)


async def day_sum(session: AsyncSession, first: date, last: date) -> float:
    return float(await session.scalar(select(func.coalesce(func.sum(WaterDay.gallons + WaterDay.late_gallons), 0.0))
                                      .where(WaterDay.day >= first, WaterDay.day <= last)) or 0.0)


async def average(session: AsyncSession, today: date, first_day: date, n: int) -> dict:
    """Gallons per day over the complete days among the last n. Not complete: today, the day tracking began, and days
    with a long gap in the readings."""
    first = max(today - timedelta(days=n), first_day + timedelta(days=1))
    total, days = (await session.execute(select(func.coalesce(func.sum(WaterDay.gallons + WaterDay.late_gallons), 0.0), func.count())
                                         .where(WaterDay.day >= first, WaterDay.day < today,
                                                WaterDay.covered_seconds >= FULL_DAY * 86400))).one()
    return {"gallons": r1(float(total) / days) if days else None, "days": days}


async def one_day(session: AsyncSession, day: date) -> dict:
    """A day's gallons. None (not 0) when the meter was never read that day."""
    row = await session.get(WaterDay, day)
    if row is None or (row.covered_seconds <= 0 and row.gallons + row.late_gallons <= 0):
        return {"day": day, "gallons": None, "late_gallons": 0.0}
    return {"day": day, "gallons": r1(row.gallons + row.late_gallons), "late_gallons": r1(row.late_gallons)}


def by_day(pending: dict[datetime, float], tz: ZoneInfo) -> dict[date, float]:
    out: dict[date, float] = {}
    for h, gal in pending.items():
        d = h.astimezone(tz).date()
        out[d] = out.get(d, 0.0) + gal
    return out


def with_estimate(day: dict, estimated: float) -> dict:
    gallons = day["gallons"] if not estimated else (day["gallons"] or 0.0) + estimated
    return {**day, "gallons": r1(gallons), "estimated": r1(estimated)}


async def totals(session: AsyncSession, now: datetime, tz: ZoneInfo, since: datetime, pending: dict[datetime, float]) -> dict:
    """Confirmed by the counter, plus `pending` water it has not shown yet. "estimated" is the part that is pending."""
    today, first_day = now.astimezone(tz).date(), since.astimezone(tz).date()
    yesterday, est = today - timedelta(days=1), by_day(pending, tz)
    month = sum(v for d, v in est.items() if d >= today.replace(day=1))
    year = sum(v for d, v in est.items() if d >= today.replace(month=1, day=1))
    return {
        "today": with_estimate(await one_day(session, today), est.get(today, 0.0)),
        "yesterday": with_estimate(await one_day(session, yesterday), est.get(yesterday, 0.0)),
        "estimated": {"month": r1(month), "year": r1(year), "lifetime": r1(sum(est.values()))},
        "avg_7d": await average(session, today, first_day, 7), "avg_30d": await average(session, today, first_day, 30),
        "month": r1(await day_sum(session, today.replace(day=1), today) + month),
        "year": r1(await day_sum(session, today.replace(month=1, day=1), today) + year),
        "lifetime": r1(float(await session.scalar(select(func.coalesce(func.sum(WaterIntake.gallons), 0.0))) or 0.0)
                       + sum(est.values())),
    }


async def stay_window(session: AsyncSession, registry, now: datetime) -> dict | None:
    """Where the RV stands now and since when: the arrival Trips saw, else the current reservation."""
    from rvcc.modules.reservations import timing
    from rvcc.modules.reservations.models import Stay
    from rvcc.modules.trips.models import TripStop

    stop = None
    if registry is None or registry.is_enabled("trips"):
        stop = (await session.execute(select(TripStop).where(
            TripStop.departed_at.is_(None), TripStop.source != "demo", TripStop.arrived_at <= now)
            .order_by(TripStop.arrived_at.desc()).limit(1))).scalars().first()
    if registry is None or registry.is_enabled("reservations"):
        near = now.date()
        for st in (await session.execute(select(Stay).where(
                Stay.cancelled_at.is_(None), Stay.arrival_date <= near + timedelta(days=1),
                Stay.departure_date >= near - timedelta(days=1)).order_by(Stay.arrival_date.desc()))).scalars():
            tm = timing.timing(st.arrival_date, st.departure_date, st.timezone, st.check_in_time, st.check_out_time, now)
            if tm.phase != "current":
                continue
            day = datetime.combine(st.arrival_date, time(0), ZoneInfo(st.timezone))
            if stop is not None and stop.arrived_at >= day - timedelta(days=1):
                return {"name": st.name, "since": stop.arrived_at, "basis": "arrival"}
            if now >= tm.check_in_at:
                return {"name": st.name, "since": tm.check_in_at.astimezone(UTC), "basis": "check_in"}
    return {"name": stop.name, "since": stop.arrived_at, "basis": "arrival"} if stop is not None else None


async def split(session: AsyncSession, start: datetime, end: datetime) -> float:
    """Gallons that went into the freshwater tank in a period. The rest of the intake was used directly."""
    a = await session.scalar(select(func.coalesce(func.sum(
        func.greatest(WaterSession.gallons - WaterSession.before_fill_gallons, 0.0)), 0.0)).where(
        WaterSession.category == "fresh_fill", WaterSession.started_at >= start, WaterSession.started_at < end))
    b = await session.scalar(select(func.coalesce(func.sum(WaterIntake.gallons), 0.0)).join(WaterFill, WaterFill.id == WaterIntake.fill_id)
                             .where(WaterFill.status.in_(("active", "done")), WaterIntake.end_at > start, WaterIntake.end_at <= end))
    return float(a or 0.0) + float(b or 0.0)


async def unclassified(session: AsyncSession, start: datetime, end: datetime) -> float:
    """Gallons nobody can assign: they came in while contact was lost, or in a session that looks like a fill and waits for an answer."""
    a = await session.scalar(select(func.coalesce(func.sum(WaterIntake.gallons), 0.0)).where(
        WaterIntake.session_id.is_(None), WaterIntake.fill_id.is_(None), WaterIntake.kind.in_(("recovered", "reset", "flow")),
        WaterIntake.end_at > start, WaterIntake.end_at <= end))
    b = await session.scalar(select(func.coalesce(func.sum(WaterSession.gallons), 0.0)).join(WaterFill, WaterFill.id == WaterSession.fill_id).where(
        WaterFill.status == "suggested", WaterSession.category.is_(None), WaterSession.started_at >= start, WaterSession.started_at < end))
    return float(a or 0.0) + float(b or 0.0)


def divided(total: float | None, fill: float, unknown: float = 0.0) -> dict:
    """Fill, unclassified and direct use, never more than the total they are parts of."""
    if total is None:
        return {"fill_gallons": None, "direct_gallons": None, "unclassified_gallons": None}
    fill = min(fill, total)
    unknown = min(unknown, total - fill)
    return {"fill_gallons": r1(fill), "direct_gallons": r1(total - fill - unknown), "unclassified_gallons": r1(unknown)}


async def breakdown(session: AsyncSession, total: float | None, start: datetime, end: datetime) -> dict:
    return divided(total, await split(session, start, end), await unclassified(session, start, end))


async def between(session: AsyncSession, start: datetime, end: datetime) -> dict:
    """Intake in a period from the ledger. uncertain: may have been used before the period (an outage across its start)."""
    sums = {}
    for name, cond in (("gallons", WaterIntake.end_at > start), ("uncertain", (WaterIntake.end_at > start)
                                                                 & (WaterIntake.start_at < start)
                                                                 & (WaterIntake.precision != "hour"))):
        sums[name] = r1(float(await session.scalar(select(func.coalesce(func.sum(WaterIntake.gallons), 0.0))
                                                   .where(cond, WaterIntake.end_at <= end)) or 0.0))
    return sums


# ---- graphs --------------------------------------------------------------------------------------
async def hourly(session: AsyncSession, now: datetime, hours: int, since: datetime) -> list[dict]:
    end = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    start = end - timedelta(hours=hours - 1)
    rows = {r.hour: r for r in (await session.execute(select(WaterHour).where(WaterHour.hour >= start))).scalars()}
    first = since.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    out, h = [], start
    while h <= end:
        r = rows.get(h)
        read = r is not None and (r.covered_seconds > 0 or r.gallons > 0)
        out.append({"at": h, "gallons": r1(r.gallons) if read else None, "late_gallons": 0.0,
                    "peak_gpm": r1(r.peak_gpm) if read else None, "before_tracking": h < first,
                    "coverage": min(1.0, round(r.covered_seconds / 3600, 3)) if r else 0.0})
        h += timedelta(hours=1)
    return out


def _bucket(day: date, unit: str) -> date:
    if unit == "week":
        return day - timedelta(days=(day.weekday() + 1) % 7)  # weeks start on Sunday
    return day.replace(day=1) if unit == "month" else day


def _next(b: date, unit: str) -> date:
    return b + timedelta(days=1 if unit == "day" else 7 if unit == "week" else monthrange(b.year, b.month)[1])


async def by_days(session: AsyncSession, today: date, unit: str, count: int, first_day: date) -> list[dict]:
    """Days, weeks or months: gallons, the part recovered after an outage, peak flow and the average per day."""
    last = _bucket(today, unit)
    starts = [last]
    while len(starts) < count:
        starts.append(_bucket(starts[-1] - timedelta(days=1), unit))
    starts.reverse()
    groups: dict[date, list[WaterDay]] = {}
    for r in (await session.execute(select(WaterDay).where(WaterDay.day >= starts[0], WaterDay.day <= today))).scalars():
        groups.setdefault(_bucket(r.day, unit), []).append(r)
    out = []
    for b in starts:
        rows, end = groups.get(b, []), min(_next(b, unit) - timedelta(days=1), today)
        read = [r for r in rows if r.covered_seconds > 0 or r.gallons + r.late_gallons > 0]
        days = max(0, (end - max(b, first_day)).days + 1)
        total = sum(r.gallons + r.late_gallons for r in read)
        out.append({"at": b, "gallons": r1(sum(r.gallons for r in read)) if read else None,
                    "late_gallons": r1(sum(r.late_gallons for r in read)),
                    "peak_gpm": r1(max(r.peak_gpm for r in read)) if read else None,
                    "per_day": r1(total / days) if read and days else None,
                    "coverage": min(1.0, round(sum(r.covered_seconds for r in rows) / 86400 / max(1, days), 3)),
                    "before_tracking": end < first_day})
    return out


def add_pending(points: list[dict], unit: str, pending: dict[datetime, float], tz: ZoneInfo) -> list[dict]:
    """Puts water the counter has not shown yet into the graph, as a part of its own."""
    est: dict = {}
    for h, gal in pending.items():
        key = h if unit == "hour" else _bucket(h.astimezone(tz).date(), unit)
        est[key] = est.get(key, 0.0) + gal
    return [{**p, "estimated_gallons": r1(est.get(p["at"], 0.0))} for p in points]


CATEGORIES = {"general": "General usage", "shower": "Shower", "kitchen": "Kitchen", "laundry": "Laundry",
              "dishwasher": "Dishwasher", "ro": "Reverse osmosis", "fresh_fill": "Freshwater tank filling",
              "maintenance": "Maintenance", "other": "Other"}
ROUGH_SECONDS = 30  # readings come every few seconds: below this the running time, and so the average, is approximate


def average_flow(s: WaterSession) -> tuple[float | None, str | None]:
    """(gal/min while water ran, why there is none or how sure it is)"""
    if s.ended_at is None:
        return None, "running"
    if not s.gallons:
        return None, "no_gallons"
    if s.flow_seconds < 1:
        return None, "too_short"  # the flow was seen in one reading only
    avg = s.gallons / (s.flow_seconds / 60)
    if s.peak_gpm and avg > s.peak_gpm * 1.25 + 0.05:
        return None, "time_unsure"  # faster than the highest flow seen: part of the running time was missed
    return avg, "approximate" if s.flow_seconds < ROUGH_SECONDS else None


def crosscheck(s: WaterSession) -> str | None:
    """Does the meter's own session reading agree with the counter?"""
    if s.basis != "counter" or s.meter_gallons is None or s.gallons is None or s.ended_at is None:
        return None
    return "agrees" if abs(s.gallons - s.meter_gallons) <= max(0.15, 0.1 * s.gallons) else "differs"


def session_out(s: WaterSession) -> dict:
    avg, why = average_flow(s)
    return {"id": s.id, "started_at": s.started_at, "ended_at": s.ended_at, "start_known": s.start_known,
            "end_known": s.end_known, "gallons": r1(s.gallons), "basis": s.basis, "peak_gpm": r1(s.peak_gpm),
            "duration_seconds": round((s.ended_at - s.started_at).total_seconds()) if s.ended_at else None,
            "flow_seconds": round(s.flow_seconds),
            "avg_gpm": r1(avg), "avg_note": why, "meter_gallons": r1(s.meter_gallons), "flow_gallons": r1(s.flow_gallons),
            "check": crosscheck(s), "category": s.category or "general", "classified": s.category is not None, "note": s.note, "fill_id": s.fill_id}


def highest(days: dict[date, float]) -> tuple[date, float] | None:
    """The day with the most water; of days that show the same gallons, the latest."""
    return max(days.items(), key=lambda x: (r1(x[1]) or 0.0, x[0]), default=None)


async def records(session: AsyncSession, start: datetime) -> dict:
    """Peak flow, and the longest and the largest session, since `start`."""
    done = select(WaterSession).where(WaterSession.ended_at.is_not(None), WaterSession.started_at >= start)

    async def first(order):
        s = (await session.execute(done.order_by(order.desc().nulls_last(), WaterSession.started_at.desc()).limit(1))).scalars().first()
        return session_out(s) if s else None

    count = await session.scalar(select(func.count()).select_from(done.subquery()))
    return {"sessions": count or 0, "peak": await first(WaterSession.peak_gpm),
            "longest": await first(WaterSession.ended_at - WaterSession.started_at), "largest": await first(WaterSession.gallons)}


async def accounting(session: AsyncSession, row: WaterState, pending: dict[datetime, float]) -> dict:
    """Does what was counted match what the meter's counter rose by? Only when it ran through without a reset, a glitch or a change of meter."""
    counted = float(await session.scalar(select(func.coalesce(func.sum(WaterIntake.gallons), 0.0))) or 0.0)
    events = (await session.execute(select(WaterEvent).order_by(WaterEvent.at, WaterEvent.id))).scalars().all()
    breaks = [e for e in events if e.kind != "started"]
    first = next((e.detail.get("counter") for e in events if e.kind == "started"), None)
    counter = (row.data or {}).get("counter")
    rose = counter - first if counter is not None and first is not None and not breaks else None
    last = (await session.execute(select(WaterIntake).order_by(WaterIntake.end_at.desc(), WaterIntake.id.desc()).limit(1))).scalars().first()
    recent = (await session.execute(select(WaterSession).where(WaterSession.ended_at.is_not(None)).order_by(WaterSession.started_at.desc())
                                    .limit(50))).scalars().all()
    checks = [c for c in map(crosscheck, recent) if c]
    return {"confirmed": r1(counted), "estimated": r1(sum(pending.values())), "counter_rise": r1(rose),
            "difference": r1(rose - counted) if rose is not None else None, "breaks": len(breaks),
            "reconciled_at": last.end_at if last else None, "reconciled_gallons": r1(last.gallons) if last else None,
            "sessions_checked": len(checks), "sessions_differ": checks.count("differs")}
