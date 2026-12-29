"""Totals, averages and graphs from the stored history."""

from calendar import monthrange
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import WaterDay, WaterHour, WaterIntake, WaterSession


def r1(v: float | None, digits: int = 2) -> float | None:
    return None if v is None else round(v, digits)


async def day_sum(session: AsyncSession, first: date, last: date) -> float:
    return float(await session.scalar(select(func.coalesce(func.sum(WaterDay.gallons + WaterDay.late_gallons), 0.0))
                                      .where(WaterDay.day >= first, WaterDay.day <= last)) or 0.0)


async def average(session: AsyncSession, today: date, first_day: date, n: int) -> dict:
    """Gallons per day over the last n complete days. Today and the day tracking began are not complete."""
    first = max(today - timedelta(days=n), first_day + timedelta(days=1))
    days = (today - first).days
    if days < 1:
        return {"gallons": None, "days": 0}
    return {"gallons": r1(await day_sum(session, first, today - timedelta(days=1)) / days, 1), "days": days}


async def one_day(session: AsyncSession, day: date) -> dict:
    """A day's gallons. None (not 0) when the meter was never read that day."""
    row = await session.get(WaterDay, day)
    if row is None or (row.covered_seconds <= 0 and row.gallons + row.late_gallons <= 0):
        return {"day": day, "gallons": None, "late_gallons": 0.0}
    return {"day": day, "gallons": r1(row.gallons + row.late_gallons), "late_gallons": r1(row.late_gallons)}


async def totals(session: AsyncSession, now: datetime, tz: ZoneInfo, since: datetime) -> dict:
    today, first_day = now.astimezone(tz).date(), since.astimezone(tz).date()
    return {
        "today": await one_day(session, today),
        "yesterday": await one_day(session, today - timedelta(days=1)),
        "avg_7d": await average(session, today, first_day, 7), "avg_30d": await average(session, today, first_day, 30),
        "month": r1(await day_sum(session, today.replace(day=1), today)),
        "year": r1(await day_sum(session, today.replace(month=1, day=1), today)),
        "lifetime": r1(float(await session.scalar(select(func.coalesce(func.sum(WaterIntake.gallons), 0.0))) or 0.0)),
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
                    "per_day": r1(total / days, 1) if read and days else None,
                    "coverage": min(1.0, round(sum(r.covered_seconds for r in rows) / 86400 / max(1, days), 3)),
                    "before_tracking": end < first_day})
    return out


def session_out(s: WaterSession) -> dict:
    return {"id": s.id, "started_at": s.started_at, "ended_at": s.ended_at, "start_known": s.start_known,
            "end_known": s.end_known, "gallons": r1(s.gallons), "basis": s.basis, "peak_gpm": r1(s.peak_gpm),
            "duration_seconds": round((s.ended_at - s.started_at).total_seconds()) if s.ended_at else None,
            "flow_seconds": round(s.flow_seconds),
            "avg_gpm": r1(s.gallons / (s.flow_seconds / 60)) if s.gallons and s.flow_seconds >= 10 else None}


async def records(session: AsyncSession, start: datetime) -> dict:
    """Peak flow, and the longest and the largest session, since `start`."""
    done = select(WaterSession).where(WaterSession.ended_at.is_not(None), WaterSession.started_at >= start)

    async def first(order):
        s = (await session.execute(done.order_by(order.desc().nulls_last()).limit(1))).scalars().first()
        return session_out(s) if s else None

    count = await session.scalar(select(func.count()).select_from(done.subquery()))
    return {"sessions": count or 0, "peak": await first(WaterSession.peak_gpm),
            "longest": await first(WaterSession.ended_at - WaterSession.started_at), "largest": await first(WaterSession.gallons)}
