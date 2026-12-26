"""Grey tanks whose valve is left open, usually on full hookups.

There is no valve sensor: a person marks the tank. While it is marked open the water runs straight to
the sewer, so its level says nothing about filling up: no "approaching full" alert, and no dumps or
fill times from it. A full reading still raises its alert, because an open tank should never be full.

The mark ends by itself when the stay ends (check-out) or when the RV leaves the place, so a tank is
not left marked open on the road.
"""

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.modules.reservations import timing
from rvcc.modules.reservations.models import Stay
from rvcc.modules.trips.models import TripStop

from .events import Period
from .models import CompassOpenValve


async def open_now(session: AsyncSession) -> dict[str, CompassOpenValve]:
    rows = (await session.execute(select(CompassOpenValve).where(CompassOpenValve.closed_at.is_(None)))).scalars()
    return {r.device_key: r for r in rows}


async def periods(session: AsyncSession, keys: list[str]) -> dict[str, list[Period]]:
    out: dict[str, list[Period]] = {k: [] for k in keys}
    for r in (await session.execute(select(CompassOpenValve).where(CompassOpenValve.device_key.in_(keys or [""]))
                                    .order_by(CompassOpenValve.opened_at))).scalars():
        out[r.device_key].append((r.opened_at, r.closed_at))
    return out


async def mark(session: AsyncSession, key: str, is_open: bool, now: datetime) -> bool:
    """Mark a tank open or closed. False when it already was."""
    row = (await open_now(session)).get(key)
    if is_open == (row is not None):
        return False
    if row is not None:
        row.closed_at, row.closed_by = now, "person"
        return True
    try:
        async with session.begin_nested():
            session.add(CompassOpenValve(device_key=key, opened_at=now))
    except IntegrityError:  # somebody else marked it at the same moment
        return False
    return True


def _check_out(s: Stay) -> datetime:
    return timing.timing(s.arrival_date, s.departure_date, s.timezone, s.check_in_time, s.check_out_time).check_out_at


async def _stays(session: AsyncSession, since: datetime) -> list[Stay]:
    # A day of margin: the dates are the campground's own.
    return list((await session.execute(select(Stay).where(
        Stay.cancelled_at.is_(None), Stay.departure_date >= since.date() - timedelta(days=1)))).scalars())


async def ends_at(session: AsyncSession, registry, now: datetime) -> datetime | None:
    """Check-out of the current stay: when the marks end by themselves."""
    if registry is None or not registry.is_enabled("reservations"):
        return None
    outs = [_check_out(s) for s in await _stays(session, now)
            if timing.timing(s.arrival_date, s.departure_date, s.timezone, s.check_in_time, s.check_out_time, now).phase == "current"]
    return min(outs, default=None)


async def close_after_leaving(session: AsyncSession, registry, now: datetime) -> list[CompassOpenValve]:
    """End the marks set before a check-out or a departure that has passed. The caller commits."""
    marks = list((await open_now(session)).values())
    if not marks or registry is None:
        return []
    first = min(m.opened_at for m in marks)
    left: list[tuple[datetime, str]] = []
    if registry.is_enabled("reservations"):
        left += [(_check_out(s), "check_out") for s in await _stays(session, first)]
    if registry.is_enabled("trips"):
        left += [(at, "departure") for at in (await session.execute(select(TripStop.departed_at).where(
            TripStop.source == "auto", TripStop.departed_at > first))).scalars()]
    closed = []
    for m in marks:
        past = [x for x in left if m.opened_at < x[0] <= now]
        if past:
            m.closed_at, m.closed_by = min(past)
            closed.append(m)
    return closed
