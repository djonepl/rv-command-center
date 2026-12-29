"""Writes the engine's effects to PostgreSQL: the ledger, sessions, and the hourly and daily totals.

Everything one reading leads to goes into one transaction together with the engine's state, so a
crash can neither lose nor repeat gallons.
"""

import uuid
from collections import defaultdict
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from . import engine as e
from .models import WaterDay, WaterEvent, WaterHour, WaterIntake, WaterSession

HOUR_FIELDS = ("gallons", "flow_seconds", "covered_seconds")
DAY_FIELDS = ("gallons", "late_gallons", "covered_seconds")


async def _save_sessions(session: AsyncSession, sessions: list[e.Session]) -> None:
    for s in {s.id: s for s in sessions}.values():
        gallons, basis = s.gallons()
        v = dict(started_at=s.started_at, ended_at=s.ended_at, start_known=s.start_known, end_known=s.end_known,
                 gallons=gallons, basis=basis, peak_gpm=s.peak, flow_seconds=s.flow_seconds,
                 meter_gallons=s.meter(), flow_gallons=s.estimate)
        await session.execute(insert(WaterSession).values(id=uuid.UUID(s.id), **v)
                              .on_conflict_do_update(index_elements=["id"], set_=v))


async def _book(session: AsyncSession, b: e.Book, precision: str) -> None:
    sid = uuid.UUID(b.session_id) if b.session_id else None
    if sid is not None:  # a counter that moves while water runs: one ledger row per session, not hundreds
        row = (await session.execute(select(WaterIntake).where(
            WaterIntake.session_id == sid, WaterIntake.precision == precision,
            WaterIntake.counter_to == b.counter_from))).scalars().first()
        if row is not None:
            row.gallons += b.gallons
            row.end_at, row.counter_to = max(row.end_at, b.end), b.counter_to
            await session.flush()
            return
    session.add(WaterIntake(start_at=b.start, end_at=b.end, gallons=b.gallons, kind=b.kind, precision=precision,
                            session_id=sid, counter_from=b.counter_from, counter_to=b.counter_to))
    await session.flush()


async def _add(session: AsyncSession, model, key: str, rows: dict, fields: tuple[str, ...], extra: dict) -> None:
    for k in sorted(rows):
        v = rows[k]
        stmt = insert(model).values(**{key: k, "peak_gpm": v["peak"], **{f: v[f] for f in fields}, **extra})
        await session.execute(stmt.on_conflict_do_update(index_elements=[key], set_={
            **{f: getattr(model, f) + getattr(stmt.excluded, f) for f in fields},
            "peak_gpm": func.greatest(model.peak_gpm, stmt.excluded.peak_gpm)}))


async def apply(session: AsyncSession, effects: list[e.Effect], tz: ZoneInfo) -> None:
    """Store effects. Days are those of `tz`, the RV's zone now; days already stored keep the zone they were lived in."""
    hours: dict[datetime, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    days: dict[date, dict[str, float]] = defaultdict(lambda: defaultdict(float))

    def day(t: datetime) -> date:
        return t.astimezone(tz).date()

    await _save_sessions(session, [x.session for x in effects if isinstance(x, e.SaveSession)])
    for x in effects:
        if isinstance(x, e.Covered):
            for h, sec in e.by_hour(x.start, x.end):
                hours[h]["covered_seconds"] += sec
                days[day(h)]["covered_seconds"] += sec
        elif isinstance(x, e.Flowed):
            hours[x.hour]["flow_seconds"] += x.seconds
            for d in (hours[x.hour], days[day(x.hour)]):
                d["peak"] = max(d["peak"], x.peak)
        elif isinstance(x, e.Note):
            session.add(WaterEvent(at=x.at, kind=x.kind, detail=x.detail))
        elif isinstance(x, e.Book):
            if x.hours is not None:
                precision = "hour"
                for h, gal in x.hours.items():
                    hours[h]["gallons"] += gal
                    days[day(h)]["gallons"] += gal
            elif day(x.start) == day(x.end):
                precision = "day"
                days[day(x.end)]["gallons"] += x.gallons
            else:
                precision = "late"
                days[day(x.end)]["late_gallons"] += x.gallons
            await _book(session, x, precision)
    await _add(session, WaterHour, "hour", hours, HOUR_FIELDS, {})
    await _add(session, WaterDay, "day", days, DAY_FIELDS, {"timezone": tz.key})
