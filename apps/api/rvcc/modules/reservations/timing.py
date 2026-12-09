"""Pure date maths for stays. Everything is computed in the campground's own time zone."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

DEFAULT_CHECK_IN = time(14, 0)
DEFAULT_CHECK_OUT = time(11, 0)


@dataclass(frozen=True)
class StayTiming:
    nights: int
    check_in_at: datetime  # aware, campground time zone
    check_out_at: datetime
    phase: str  # upcoming, current, past
    nights_remaining: int | None  # while current: nights left, counting tonight; 0 on departure day
    seconds_to_check_out: int | None  # while current
    seconds_to_check_in: int | None  # while upcoming


def timing(arrival: date, departure: date, tz: str, check_in: time | None, check_out: time | None,
           at: datetime | None = None) -> StayTiming:
    zone = ZoneInfo(tz)
    at = (at or datetime.now(UTC)).astimezone(zone)
    cin = datetime.combine(arrival, check_in or DEFAULT_CHECK_IN, zone)
    cout = datetime.combine(departure, check_out or DEFAULT_CHECK_OUT, zone)
    nights = (departure - arrival).days
    # A stay is "current" from arrival day (local) until check-out time.
    start = datetime.combine(arrival, time(0, 0), zone)
    if at < start:
        phase = "upcoming"
    elif at < cout:
        phase = "current"
    else:
        phase = "past"
    nights_remaining = seconds_out = seconds_in = None
    # Subtract in UTC: Python subtracts same-zone datetimes by wall clock, which is wrong
    # across a daylight saving change.
    now_utc = at.astimezone(UTC)
    if phase == "current":
        nights_remaining = max(0, (departure - at.date()).days)
        seconds_out = int((cout.astimezone(UTC) - now_utc).total_seconds())
    if phase == "upcoming" or (phase == "current" and at < cin):
        seconds_in = int((cin.astimezone(UTC) - now_utc).total_seconds())
    return StayTiming(nights, cin, cout, phase, nights_remaining, seconds_out, seconds_in)


def local_today(tz: str, at: datetime | None = None) -> date:
    return (at or datetime.now(UTC)).astimezone(ZoneInfo(tz)).date()


def days_until(d: date, tz: str, at: datetime | None = None) -> int:
    return (d - local_today(tz, at)).days


