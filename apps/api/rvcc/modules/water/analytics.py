"""Patterns in the recorded history: when water is used, for what, and compared with before.

Direct use leaves out water that filled the freshwater tank; every figure can also be had with it. A baseline
(average, per person) is made of days the meter was read all day: a day with a gap says too little.
"""

from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import fills, report
from .models import WaterDay, WaterFill, WaterHour, WaterIntake, WaterSession


def midnight(day: date, tz: ZoneInfo) -> datetime:
    return datetime.combine(day, time(0), tz)


async def _ledger(session: AsyncSession, start: datetime) -> list[tuple[WaterIntake, float, str]]:
    """(entry, the part of it that filled the tank, category) for all intake since start."""
    kept = set((await session.execute(select(WaterFill.id).where(WaterFill.status.in_(("active", "done"))))).scalars())
    runs = {x.id: x for x in (await session.execute(select(WaterSession).where(
        (WaterSession.ended_at.is_(None)) | (WaterSession.ended_at >= start - timedelta(days=1))))).scalars()}
    out = []
    for x in (await session.execute(select(WaterIntake).where(WaterIntake.end_at > start).order_by(WaterIntake.end_at))).scalars():
        s = runs.get(x.session_id)
        if s is not None and s.category == fills.FILL:
            share = s.fill_gallons / s.gallons if s.gallons else 1.0  # water may have run before the fill began
            out.append((x, x.gallons * min(1.0, share), fills.FILL))
        elif x.fill_id in kept:
            out.append((x, x.gallons, fills.FILL))
        else:
            out.append((x, 0.0, (s.category or "general") if s is not None else "unknown"))
    return out


def _fill_parts(ledger: list, tz: ZoneInfo) -> tuple[dict[date, float], dict[datetime, float]]:
    """Tank fills per day and per hour. The ledger keeps one entry for a run, so it is spread evenly over its time."""
    by_day: dict[date, float] = defaultdict(float)
    by_hour: dict[datetime, float] = defaultdict(float)
    for x, part, _ in ledger:
        if not part:
            continue
        if x.precision != "hour":
            by_day[x.end_at.astimezone(tz).date()] += part
            continue
        length = (x.end_at - x.start_at).total_seconds()
        h = x.start_at.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
        while h <= x.end_at:
            inside = (min(x.end_at, h + timedelta(hours=1)) - max(x.start_at, h)).total_seconds()
            gal = part * inside / length if length > 0 else part
            by_hour[h] += gal
            by_day[h.astimezone(tz).date()] += gal
            h += timedelta(hours=1)
    return by_day, by_hour


async def analytics(session: AsyncSession, now: datetime, tz: ZoneInfo, since: datetime, days: int, with_fills: bool,
                    people: int | None,
                    pending: dict[datetime, float]) -> dict:
    today, first_day = now.astimezone(tz).date(), since.astimezone(tz).date()
    first = max(today - timedelta(days=days - 1), first_day)
    # Averages look back 30 days from each day shown, and "last month" can begin 61 days ago.
    back = min(first - timedelta(days=30), today - timedelta(days=62))
    start = midnight(first, tz)
    ledger = await _ledger(session, midnight(back, tz))
    fill_day, fill_hour = _fill_parts(ledger, tz)

    def used(total: float, fill: float) -> float:
        return total if with_fills else max(0.0, total - fill)

    rows = {r.day: r for r in (await session.execute(select(WaterDay).where(WaterDay.day >= back, WaterDay.day <= today))).scalars()}
    daily = {d: used(r.gallons + r.late_gallons, fill_day.get(d, 0.0)) for d, r in rows.items()}
    total = report.with_estimate(await report.one_day(session, today), report.by_day(pending, tz).get(today, 0.0))["gallons"]
    if total is not None:  # as on the page: with water the counter has not shown yet
        daily[today] = used(total, await report.split(session, midnight(today, tz), now + timedelta(seconds=1)))
    full = {d for d, r in rows.items() if first_day < d < today and r.covered_seconds >= report.FULL_DAY * 86400}

    def average(until: date, n: int) -> tuple[float | None, int]:
        """Over the full days among the n days before `until`."""
        v = [daily[d] for i in range(1, n + 1) if (d := until - timedelta(days=i)) in full]
        return (sum(v) / len(v) if v else None), len(v)

    series = []
    d = first
    while d <= today:
        a7, a30 = average(d + timedelta(days=1), 7), average(d + timedelta(days=1), 30)
        series.append({"day": d, "gallons": report.r1(daily.get(d)), "full": d in full,
                       "avg_7d": report.r1(a7[0]), "avg_30d": report.r1(a30[0])})
        d += timedelta(days=1)

    period = [(x, part, cat) for x, part, cat in ledger if x.end_at > start]
    cats: dict[str, float] = defaultdict(float)
    for x, part, cat in period:
        cats[cat] += part if cat == fills.FILL else x.gallons
        if cat == fills.FILL and x.gallons - part > 1e-6:
            cats["general"] += x.gallons - part
    if not with_fills:
        cats.pop(fills.FILL, None)
    done = (await session.execute(select(WaterSession).where(WaterSession.ended_at.is_not(None), WaterSession.started_at >= start,
                                                             WaterSession.gallons.is_not(None)))).scalars().all()
    done = [x for x in done if with_fills or x.category != fills.FILL]
    known = [x for x in done if x.start_known and x.end_known]
    shown = {d: v for d, v in daily.items() if first <= d <= today}
    top = max(shown.items(), key=lambda x: x[1], default=None)
    base, n = average(today, (today - first).days)
    return {
        "days": days, "from": first, "to": today, "timezone": tz.key, "with_fills": with_fills,
        "heatmap": await _heatmap(session, start, now, tz, fill_hour, with_fills),
        "compare": _compare(ledger, daily, now, tz, first_day, with_fills),
        "daily": series,
        **{f"avg_{k}d": {"gallons": report.r1(average(today, k)[0]), "days": average(today, k)[1]} for k in (7, 30)},
        "categories": [{"category": c, "gallons": report.r1(g)} for c, g in sorted(cats.items(), key=lambda x: -x[1]) if g > 1e-6],
        "highest_day": {"day": top[0], "gallons": report.r1(top[1])} if top and top[1] > 0 else None,
        "sessions": {"count": len(done), "avg_gallons": report.r1(sum(x.gallons for x in done) / len(done)) if done else None,
                     "avg_seconds": round(sum((x.ended_at - x.started_at).total_seconds() for x in known) / len(known)) if known else None},
        "per_day": {"gallons": report.r1(base), "days": n, "left_out": max(0, (today - max(first, first_day + timedelta(days=1))).days - n)},
        "per_person": report.r1(base / people) if base is not None and people else None, "people": people,
    }


async def _heatmap(session: AsyncSession, start: datetime, now: datetime, tz: ZoneInfo, fill_hour: dict, with_fills: bool) -> list[dict]:
    """Average gallons in each hour of the week (0 = Sunday). Only hours that were mostly read count, so a gap is no zero."""
    total: dict[tuple[int, int], list[float]] = defaultdict(list)
    end = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    for r in (await session.execute(select(WaterHour).where(WaterHour.hour >= start, WaterHour.hour < end))).scalars():
        if r.covered_seconds < 1800 and r.gallons <= 0:
            continue
        local = r.hour.astimezone(tz)
        total[((local.weekday() + 1) % 7, local.hour)].append(r.gallons if with_fills else max(0.0, r.gallons - fill_hour.get(r.hour.astimezone(UTC), 0.0)))
    return [{"weekday": k[0], "hour": k[1], "gallons": report.r1(sum(v) / len(v)), "samples": len(v)} for k, v in sorted(total.items())]


def _compare(ledger: list, daily: dict[date, float], now: datetime, tz: ZoneInfo, first_day: date, with_fills: bool) -> list[dict]:
    """This day, week and month so far, against the one before up to the same moment and as a whole."""
    today = now.astimezone(tz).date()
    week = today - timedelta(days=(today.weekday() + 1) % 7)
    month = today.replace(day=1)
    before = (month - timedelta(days=1)).replace(day=1)

    def total(a: date, b: date) -> float:
        return sum(v for d, v in daily.items() if a <= d < b)

    out = []
    for unit, cur, prev in (("day", today, today - timedelta(days=1)), ("week", week, week - timedelta(days=7)), ("month", month, before)):
        # The same day and time of day in the period before, but never past its end (a shorter month).
        day = prev + (today - cur)
        same = total(prev, min(day, cur))
        if day < cur:
            a, b = midnight(day, tz), datetime.combine(day, now.astimezone(tz).time(), tz)
            same += sum((x.gallons if with_fills else x.gallons - part) for x, part, _ in ledger if a < x.end_at <= b)
        known = prev > first_day
        out.append({"unit": unit, "current": report.r1(total(cur, today + timedelta(days=1))), "before_same": report.r1(same) if known else None,
                    "before": report.r1(total(prev, cur)) if known else None})
    return out


# ---- export ----
def _safe(text: str) -> str:
    """A note that a spreadsheet would take for a formula stays text."""
    return f"'{text}" if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


async def session_rows(session: AsyncSession, start: datetime, end: datetime, tz: ZoneInfo) -> list[list]:
    out = [["started", "ended", "start_seen", "end_seen", "gallons", "liters", "basis", "running_seconds", "average_gpm", "peak_gpm",
            "category", "note"]]
    for x in (await session.execute(select(WaterSession).where(WaterSession.ended_at.is_not(None), WaterSession.started_at >= start,
                                                               WaterSession.started_at < end).order_by(WaterSession.started_at))).scalars():
        s = report.session_out(x)
        out.append([x.started_at.astimezone(tz).isoformat(timespec="seconds"), x.ended_at.astimezone(tz).isoformat(timespec="seconds"),
                    x.start_known, x.end_known, s["gallons"], None if x.gallons is None else round(x.gallons * 3.785411784, 3),
                    {"counter": "confirmed"}.get(x.basis, "estimated"), s["flow_seconds"], s["avg_gpm"], s["peak_gpm"],
                    report.CATEGORIES[s["category"]], _safe(x.note or "")])
    return out


async def day_rows(session: AsyncSession, first: date, last: date, tz: ZoneInfo) -> list[list]:
    fill, _ = _fill_parts(await _ledger(session, midnight(first, tz)), tz)
    out = [["day", "gallons", "liters", "direct_gallons", "tank_fill_gallons", "recovered_after_outage_gallons", "peak_gpm", "monitored_percent"]]
    for r in (await session.execute(select(WaterDay).where(WaterDay.day >= first, WaterDay.day <= last).order_by(WaterDay.day))).scalars():
        total = r.gallons + r.late_gallons
        part = report.divided(total, fill.get(r.day, 0.0))
        out.append([r.day.isoformat(), report.r1(total), round(total * 3.785411784, 3), part["direct_gallons"], part["fill_gallons"],
                    report.r1(r.late_gallons), report.r1(r.peak_gpm), min(100, round(r.covered_seconds / 864))])
    return out
