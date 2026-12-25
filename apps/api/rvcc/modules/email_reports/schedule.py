"""When reports are due and when a failed send is tried again. Pure functions (no database, no clock)."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
LATE = timedelta(hours=48)  # a report missed while the server was off is still made within this time
GIVE_UP = timedelta(days=3)  # stop trying to send (a travel day without internet must fit)


def at_time(day: date, hhmm: str, tz: ZoneInfo) -> datetime:
    return datetime.combine(day, time.fromisoformat(hhmm), tz)


def last_weekly(now: datetime, weekday: str, hhmm: str, tz: ZoneInfo) -> datetime:
    """The newest weekly due time that is not in the future."""
    today = now.astimezone(tz).date()
    day = today - timedelta(days=(today.weekday() - WEEKDAYS.index(weekday)) % 7)
    due = at_time(day, hhmm, tz)
    return due if due <= now else at_time(day - timedelta(days=7), hhmm, tz)


def next_weekly(now: datetime, weekday: str, hhmm: str, tz: ZoneInfo) -> datetime:
    return at_time(last_weekly(now, weekday, hhmm, tz).date() + timedelta(days=7), hhmm, tz)


def week_before(due: datetime, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """The seven full local days before the day a weekly report is due."""
    day = due.astimezone(tz).date()
    return datetime.combine(day - timedelta(days=7), time(0), tz), datetime.combine(day, time(0), tz)


def is_due(due: datetime, now: datetime, active_since: datetime) -> bool:
    return active_since <= due <= now and now - due <= LATE


def retry_delay(attempts: int) -> timedelta:
    """5, 10, 20, 40, 80, then every 120 minutes."""
    return timedelta(minutes=min(120, 5 * 2 ** min(max(attempts - 1, 0), 10)))
