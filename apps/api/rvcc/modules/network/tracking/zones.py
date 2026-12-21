"""Time zone helpers. Storage is UTC; days, months and billing cycles are local to the reporting zone."""

import os
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def zone(tz: str | None) -> ZoneInfo:
    for name in (tz, os.environ.get("TZ"), "UTC"):
        if not name:
            continue
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            continue
    return ZoneInfo("UTC")


def zone_name(tz: str | None) -> str:
    return zone(tz).key


def local_day(at: datetime, z: ZoneInfo) -> date:
    return at.astimezone(z).date()


def day_bounds(day: date, z: ZoneInfo) -> tuple[datetime, datetime]:
    """Start (inclusive) and end (exclusive) of a local day, as aware datetimes (23 or 25 hours on DST days)."""
    return datetime.combine(day, time(0), z), datetime.combine(day + timedelta(days=1), time(0), z)


def cycle_start(today: date, day: int) -> date:
    """First day of the billing cycle containing `today`, for cycles that reset on `day` (1..31).
    A reset day past the end of a short month resets on its last day."""
    def on(y: int, m: int) -> date:
        last = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)).day
        return date(y, m, min(day, last))

    this = on(today.year, today.month)
    if today >= this:
        return this
    y, m = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
    return on(y, m)


def next_cycle_start(start: date, day: int) -> date:
    y, m = (start.year + 1, 1) if start.month == 12 else (start.year, start.month + 1)
    last = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)).day
    return date(y, m, min(day, last))
