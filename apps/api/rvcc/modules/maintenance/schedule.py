"""When is a maintenance item due? Pure functions, no database.

An item is due by time, distance or engine hours, whichever comes first. It is "due soon"
within the reminder lead (for example 14 days or 500 miles) and "overdue" once past.
Distance and hour based items also get an estimated date from the vehicle's recent use.
"""

import calendar
from dataclasses import dataclass, field
from datetime import date, timedelta

STATUS_RANK = {"inactive": -2, "unknown": -1, "ok": 0, "due_soon": 1, "overdue": 2}
TIME_UNITS = ("days", "weeks", "months", "years")


@dataclass(frozen=True)
class Done:
    """When an item was last done (from the service log, or what the owner entered)."""

    on: date | None = None
    odometer: float | None = None
    hours: float | None = None


@dataclass(frozen=True)
class Meters:
    odometer: float | None = None
    hours: float | None = None
    distance_per_day: float | None = None  # recent average, None when not enough readings
    hours_per_day: float | None = None


@dataclass(frozen=True)
class Rule:
    every_time: int | None = None
    time_unit: str = "months"
    every_distance: float | None = None
    every_hours: float | None = None
    remind_days: int = 14
    remind_distance: float = 500
    remind_hours: float = 10
    active: bool = True


@dataclass
class Due:
    status: str = "unknown"
    due_on: date | None = None  # by time
    days_left: int | None = None
    due_odometer: float | None = None
    distance_left: float | None = None
    due_hours: float | None = None
    hours_left: float | None = None
    estimated_on: date | None = None  # earliest of the time due date and the dates projected from use
    reasons: list[str] = field(default_factory=list)  # which limits are due or overdue: time, distance, hours
    missing: list[str] = field(default_factory=list)  # limits that cannot be worked out yet, and why


def add_interval(start: date, n: int, unit: str) -> date:
    if unit == "days":
        return start + timedelta(days=n)
    if unit == "weeks":
        return start + timedelta(weeks=n)
    months = n * 12 if unit == "years" else n
    if unit not in ("months", "years"):
        raise ValueError(f"unknown time unit {unit}")
    y, m = divmod(start.month - 1 + months, 12)
    year, month = start.year + y, m + 1
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))


def _state(left: float, lead: float) -> str:
    return "overdue" if left < 0 else "due_soon" if left <= lead else "ok"


def evaluate(rule: Rule, done: Done, meters: Meters, today: date) -> Due:
    d = Due()
    if not rule.active:
        d.status = "inactive"
        return d
    states: list[tuple[str, str]] = []
    estimates: list[date] = []

    if rule.every_time:
        if done.on is None:
            d.missing.append("time: set when it was last done")
        else:
            d.due_on = add_interval(done.on, rule.every_time, rule.time_unit)
            d.days_left = (d.due_on - today).days
            states.append(("time", _state(d.days_left, rule.remind_days)))
            estimates.append(d.due_on)

    for kind, every, last, now, rate, lead in (
        ("distance", rule.every_distance, done.odometer, meters.odometer, meters.distance_per_day, rule.remind_distance),
        ("hours", rule.every_hours, done.hours, meters.hours, meters.hours_per_day, rule.remind_hours),
    ):
        if not every:
            continue
        if last is None:
            d.missing.append(f"{kind}: set the reading when it was last done")
            continue
        target = last + every
        if kind == "distance":
            d.due_odometer = target
        else:
            d.due_hours = target
        if now is None:
            d.missing.append(f"{kind}: enter a current reading")
            continue
        left = round(target - now, 1)
        if kind == "distance":
            d.distance_left = left
        else:
            d.hours_left = left
        states.append((kind, _state(left, lead)))
        if left <= 0:
            estimates.append(today)
        elif rate and rate > 0:
            estimates.append(today + timedelta(days=int(left / rate)))

    if not states:
        d.status = "unknown"
        return d
    d.status = max((s for _, s in states), key=STATUS_RANK.__getitem__)
    d.reasons = [k for k, s in states if s in ("due_soon", "overdue")]
    d.estimated_on = min(estimates) if estimates else None
    return d


def usage_rate(readings: list[tuple[date, float]], min_days: int = 7) -> float | None:
    """Average use per day between the first and last reading, or None if they are too close together."""
    pts = sorted(readings)
    if len(pts) < 2:
        return None
    (d0, v0), (d1, v1) = pts[0], pts[-1]
    span = (d1 - d0).days
    if span < min_days or v1 <= v0:
        return None
    return (v1 - v0) / span
