"""Water per campground stay: from the arrival Trips saw (else check-in) to the departure (else check-out)."""

from collections import defaultdict
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import engine, report
from .models import WaterFill, WaterIntake, WaterSession, WaterState

MAX_STAYS = 200


async def windows(session: AsyncSession, registry, now: datetime) -> list[tuple]:
    """[(stay, start, end)] of current and past stays, newest first."""
    if registry is None or not registry.is_enabled("reservations"):
        return []
    from rvcc.modules.reservations import timing
    from rvcc.modules.reservations.models import Stay
    from rvcc.modules.trips.models import TripStop

    stops = []
    if registry.is_enabled("trips"):
        stops = (await session.execute(select(TripStop).where(TripStop.source != "demo").order_by(TripStop.arrived_at))).scalars().all()
    out = []
    for st in (await session.execute(select(Stay).where(Stay.cancelled_at.is_(None), Stay.arrival_date <= now.date() + timedelta(days=1))
                                     .order_by(Stay.arrival_date.desc()).limit(MAX_STAYS))).scalars():
        tm = timing.timing(st.arrival_date, st.departure_date, st.timezone, st.check_in_time, st.check_out_time, now)
        if tm.phase == "upcoming":
            continue
        zone = ZoneInfo(st.timezone)
        first = datetime.combine(st.arrival_date, time(0), zone) - timedelta(days=1)
        last = datetime.combine(st.departure_date, time(0), zone) + timedelta(days=1)
        # The place Trips saw during this stay, with the most time inside it. Lunch stops on the way lose.
        best, most = None, timedelta(hours=1)
        for x in stops:
            inside = min(x.departed_at or now, last) - max(x.arrived_at, first)
            if x.arrived_at >= first and inside > most:
                best, most = x, inside
        start, end = tm.check_in_at.astimezone(UTC), tm.check_out_at.astimezone(UTC)
        if best is not None:
            start, end = best.arrived_at, best.departed_at or end
        if tm.phase == "current" and (best is None or best.departed_at is None):
            end = max(end, now)
        if start < now and start < end:
            out.append((st, start, min(end, now)))
    # Two stays never share water: the earlier one ends where the next begins.
    for i in range(1, len(out)):
        st, start, end = out[i]
        out[i] = (st, start, min(end, out[i - 1][1]))
    return [w for w in out if w[1] < w[2]]


async def places(session: AsyncSession, registry, now: datetime) -> list[dict]:
    """Water per place Trips saw the RV stop at, newest first, reservation or not, and what came in on the way between them."""
    if registry is None or not registry.is_enabled("trips"):
        return []
    from rvcc.modules.trips.models import TripStop

    stops = (await session.execute(select(TripStop).where(TripStop.source != "demo", TripStop.arrived_at <= now)
                                   .order_by(TripStop.arrived_at.desc()).limit(MAX_STAYS))).scalars().all()
    spans, later = [], now
    for x in stops:
        end = min(x.departed_at or later, later)
        if x.arrived_at < end:
            spans.append((x.id, "UTC", x.arrived_at, end))
        later = x.arrived_at
    got = await over(session, spans, now)
    return [{"id": x.id, "name": x.name, **got[str(x.id)]} for x in stops if str(x.id) in got]


async def stats(session: AsyncSession, registry, now: datetime) -> dict:
    return await over(session, [(st.id, st.timezone, start, end) for st, start, end in await windows(session, registry, now)], now)


async def over(session: AsyncSession, spans: list[tuple], now: datetime) -> dict:
    """{id: water} for periods (id, time zone, start, end)."""
    row = await session.get(WaterState, 1)
    spans = [w for w in spans if row is not None and w[3] > row.tracking_since]
    if not spans:
        return {}
    begin = min(w[2] for w in spans)
    ledger = (await session.execute(select(WaterIntake).where(WaterIntake.end_at > begin).order_by(WaterIntake.end_at))).scalars().all()
    runs = (await session.execute(select(WaterSession).where(WaterSession.started_at >= begin))).scalars().all()
    kept = set((await session.execute(select(WaterFill.id).where(WaterFill.status.in_(("active", "done"))))).scalars())
    asked = set((await session.execute(select(WaterFill.id).where(WaterFill.status == "suggested"))).scalars())
    pending = engine.pending(engine.State.load(row.data), now)
    out = {}
    for sid, zone_name, start, end in spans:
        zone = ZoneInfo(zone_name)
        rows = [x for x in ledger if start < x.end_at <= end]
        mine = [x for x in runs if start <= x.started_at < end]
        est = sum(v for h, v in pending.items() if start < h + timedelta(hours=1) and h < end) if end >= now else 0.0
        total = sum(x.gallons for x in rows) + est
        fill = sum(x.fill_gallons for x in mine) + sum(x.gallons for x in rows if x.fill_id in kept)
        unsure = sum(x.gallons for x in rows if x.session_id is None and x.fill_id is None and x.kind in ("recovered", "reset", "flow"))
        unsure += sum(x.gallons or 0.0 for x in mine if x.category is None and x.fill_id in asked)
        days: dict = defaultdict(float)
        for x in rows:
            if x.precision != "late":  # used over several days: no single day can claim it
                days[x.start_at.astimezone(zone).date()] += x.gallons
        since = max(start, row.tracking_since)
        length = (end - since).total_seconds() / 86400
        top = report.highest(days)
        done = [x for x in mine if x.ended_at is not None]
        longest = max(done, key=lambda x: (x.ended_at - x.started_at, x.started_at), default=None)
        out[str(sid)] = {
            "from": since, "to": end, "days": round(length, 2), "partial": row.tracking_since > start + timedelta(hours=1),
            "current": end >= now, "gallons": report.r1(total), "estimated": report.r1(est), **report.divided(total, fill, unsure),
            "fills": len({x.fill_id for x in mine if x.category == "fresh_fill"} - {None}),
            # Less than a day says little about a day.
            "per_day": report.r1(total / length) if length >= 1 else None,
            "highest_day": {"day": top[0], "gallons": report.r1(top[1])} if top else None,
            "sessions": len(done), "peak_gpm": report.r1(max((x.peak_gpm for x in mine), default=None)),
            "longest_seconds": round((longest.ended_at - longest.started_at).total_seconds()) if longest else None,
            "longest_gallons": report.r1(longest.gallons) if longest else None,
            "uncertain": report.r1(sum(x.gallons for x in rows if x.start_at < start and x.precision != "hour")),
        }
    return out
