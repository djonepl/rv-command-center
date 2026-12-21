"""Time zone helpers. Storage is UTC; days, months and billing cycles are local to the reporting zone.

The RV crosses time zones, so the reporting zone is a timeline: from each change (floored to the UTC
hour, because totals are kept per UTC hour) the days are those of the zone in effect then. Past days
keep the zone they were lived in; only today and later follow a change. A day that contains a change
is a little shorter or longer (23 or 25 hours, like a DST day); hours are never counted twice or lost:
each hour belongs to exactly one day, and days never go backwards (moving west just after midnight
doesn't reopen yesterday).

Every helper here accepts either a plain ZoneInfo or a Timeline.
"""

import os
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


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


@dataclass
class Timeline:
    """Zones in effect from each moment on: [(from_utc, ZoneInfo)], sorted, the first from EPOCH."""

    segments: list[tuple[datetime, ZoneInfo]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.segments:
            self.segments = [(EPOCH, zone(None))]
        self.segments.sort(key=lambda x: x[0])
        self.segments[0] = (EPOCH, self.segments[0][1])
        self._starts = [a for a, _ in self.segments]

    @classmethod
    def fixed(cls, z: "ZoneInfo | str | None") -> "Timeline":
        return cls([(EPOCH, z if isinstance(z, ZoneInfo) else zone(z))])

    @property
    def key(self) -> str:
        """The zone in effect now (the latest change)."""
        return self.segments[-1][1].key

    def zone_at(self, at: datetime) -> ZoneInfo:
        return self.segments[max(0, bisect_right(self._starts, at) - 1)][1]

    def day_start(self, day: date) -> datetime:
        """The first moment whose local date (in the zone in effect then) is `day` or later."""
        best = None
        for i, (a, z) in enumerate(self.segments):
            b = self._starts[i + 1] if i + 1 < len(self._starts) else None
            t = max(a, datetime.combine(day, time(0), z))
            if b is None or t < b:
                best = t if best is None else min(best, t)
                break  # segments are in order and each one's local date only grows: the first hit is the earliest
        return best.astimezone(UTC)

    def day_bounds(self, day: date) -> tuple[datetime, datetime]:
        start, end = self.day_start(day), self.day_start(day + timedelta(days=1))
        return start, max(start, end)

    def local_day(self, at: datetime) -> date:
        """The day `at` belongs to, consistent with day_bounds (days never go backwards)."""
        d = at.astimezone(self.zone_at(at)).date()
        while self.day_start(d) > at:
            d -= timedelta(days=1)
        while self.day_start(d + timedelta(days=1)) <= at:
            d += timedelta(days=1)
        return d

    def zone_key_for_day(self, day: date) -> str:
        return self.zone_at(self.day_start(day)).key


def local_day(at: datetime, z: "ZoneInfo | Timeline") -> date:
    if isinstance(z, Timeline):
        return z.local_day(at)
    return at.astimezone(z).date()


def day_bounds(day: date, z: "ZoneInfo | Timeline") -> tuple[datetime, datetime]:
    """Start (inclusive) and end (exclusive) of a local day, as aware datetimes (23 or 25 hours on DST days)."""
    if isinstance(z, Timeline):
        return z.day_bounds(day)
    return datetime.combine(day, time(0), z), datetime.combine(day + timedelta(days=1), time(0), z)


def day_label(day: date, z: "ZoneInfo | Timeline | str") -> str:
    """The zone name stored with a daily row."""
    if isinstance(z, Timeline):
        return z.zone_key_for_day(day)
    if isinstance(z, ZoneInfo):
        return z.key
    return zone_name(z)


def as_zone(z: "ZoneInfo | Timeline | str | None") -> "ZoneInfo | Timeline":
    return z if isinstance(z, (ZoneInfo, Timeline)) else zone(z)


def zone_key(z: "ZoneInfo | Timeline | str | None") -> str:
    return as_zone(z).key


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
