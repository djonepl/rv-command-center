"""Retention and daily rebuilds. Run by the collector about once an hour.

Order matters for "never double count": detail rows are pruned only after the hours built from them
are final, and the device import refuses intervals older than (detail retention - 1 day), so an old
record that the router sends again can never rebuild an hour whose detail is already gone.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from . import devices, wan
from .zones import Timeline, as_zone, day_label, local_day


@dataclass
class Keep:
    wan_samples_days: int = 7
    device_intervals_days: int = 30
    hourly_months: int = 12
    daily_years: int = 0  # 0 = forever


async def prune(session: AsyncSession, now: datetime, keep: Keep) -> dict[str, int]:
    out: dict[str, int] = {}
    hour = now.replace(minute=0, second=0, microsecond=0)
    plan = [
        ("net_wan_samples", "sample_ts", hour - timedelta(days=keep.wan_samples_days)),
        ("net_device_intervals", "interval_ts", hour - timedelta(days=keep.device_intervals_days)),
        ("net_wan_hourly", "hour", hour - timedelta(days=31 * keep.hourly_months)),
        ("net_device_hourly", "hour", hour - timedelta(days=31 * keep.hourly_months)),
    ]
    for table, col, before in plan:
        r = await session.execute(text(f"DELETE FROM {table} WHERE {col} < :b"), {"b": before})
        out[table] = r.rowcount or 0
    if keep.daily_years:
        before_day = (now - timedelta(days=366 * keep.daily_years)).date()
        for table in ("net_wan_daily", "net_device_daily"):
            r = await session.execute(text(f"DELETE FROM {table} WHERE day < :b"), {"b": before_day})
            out[table] = r.rowcount or 0
    await session.commit()
    return out


async def rebuild_days_for_zone(session: AsyncSession, router_id: str, tz: "str | Timeline") -> int:
    """Rebuild daily rows whose stored zone doesn't match the zone timeline (the first time a zone is
    recorded, or after the fixed reporting zone setting changes), as far as hourly detail still covers.
    Older days keep the zone they were built in (their hours are gone)."""
    z = as_zone(tz)
    first = (await session.execute(text(
        "SELECT LEAST((SELECT MIN(hour) FROM net_wan_hourly WHERE router_id = :r), "
        "(SELECT MIN(hour) FROM net_device_hourly WHERE router_id = :r))"), {"r": router_id})).scalar()
    if first is None:
        return 0
    last = local_day(datetime.now(UTC), z)
    d: date = local_day(first, z)
    # If older hours were pruned, the first local day is only partly covered by hourly rows: keep its
    # old row. If tracking simply started that day (no daily rows before it), rebuild it too.
    older = (await session.execute(text(
        "SELECT EXISTS (SELECT 1 FROM net_wan_daily WHERE router_id = :r AND day < :d) OR "
        "EXISTS (SELECT 1 FROM net_device_daily WHERE router_id = :r AND day < :d)"), {"r": router_id, "d": d - timedelta(days=1)})).scalar()
    if older:
        d += timedelta(days=1)
    rows = (await session.execute(text(
        "SELECT day, tz FROM net_wan_daily WHERE router_id = :r AND day >= :d UNION "
        "SELECT day, tz FROM net_device_daily WHERE router_id = :r AND day >= :d"),
        {"r": router_id, "d": d})).all()
    if not any(t != day_label(day, z) for day, t in rows):
        return 0
    # Rows of the old zone are keyed by its days; drop them all in the covered range, then rebuild.
    await session.execute(text("DELETE FROM net_wan_daily WHERE router_id = :r AND day >= :d"), {"r": router_id, "d": d})
    await session.execute(text("DELETE FROM net_device_daily WHERE router_id = :r AND day >= :d"), {"r": router_id, "d": d})
    n = 0
    while d <= last:
        await wan.rebuild_daily(session, router_id, d, z)
        await devices.rebuild_daily(session, router_id, d, z)
        d += timedelta(days=1)
        n += 1
    await session.commit()
    return n
