"""Pure helpers for smart outlets: states, Wi-Fi diagnostics, energy counters, sun times and schedules.

Nothing here talks to Home Assistant or the database, so it is easy to test.
"""

import math
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

UNAVAILABLE = "unavailable"
UNKNOWN = ("unknown", "none", "")

# ---- outlet state ------------------------------------------------------------------------------------


def outlet_state(present: bool, state: str | None) -> str:
    """on, off, unavailable, unknown or missing (Home Assistant has no such entity)."""
    if not present:
        return "missing"
    s = (state or "").strip().lower()
    if s in ("on", "off"):
        return s
    if s == UNAVAILABLE:
        return "unavailable"
    return "unknown"


# ---- Wi-Fi diagnostics ------------------------------------------------------------------------------
SIGNAL_LEVELS = (("excellent", -50.0), ("good", -67.0), ("fair", -75.0))


def parse_number(value: Any) -> float | None:
    """A number from an attribute that may be a string ("-40", "-40 dBm"). None when it is not one."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else None
    text = str(value).strip().lower().replace("dbm", "").strip()
    try:
        v = float(text)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def parse_rssi(value: Any) -> float | None:
    """Wi-Fi RSSI in dBm. Wyze sends it as a string. Values that cannot be a dBm reading (0 or positive) are None."""
    v = parse_number(value)
    if v is None or v >= 0 or v < -120:
        return None
    return v


def signal_quality(dbm: float | None) -> str | None:
    """Excellent (-50 dBm or better), Good (-51 to -67), Fair (-68 to -75), Weak (below -75)."""
    if dbm is None:
        return None
    for name, floor in SIGNAL_LEVELS:
        if dbm >= floor:
            return name
    return "weak"


def _attr(attrs: dict, name: str | None) -> Any:
    """An attribute by its configured name, also matching other capitalisations (IP / ip)."""
    if not name:
        return None
    if name in attrs:
        return attrs[name]
    low = name.lower()
    for k, v in attrs.items():
        if isinstance(k, str) and k.lower() == low:
            return v
    return None


def diagnostics(attrs: dict, *, ip_attr: str | None, rssi_attr: str | None, ssid_attr: str | None,
                rssi_state: str | None = None) -> dict:
    """Network diagnostics a plug may expose. Every field is optional; missing ones are None, never guessed."""
    raw_rssi = rssi_state if rssi_state is not None else _attr(attrs, rssi_attr)
    rssi = parse_rssi(raw_rssi)
    ip = _attr(attrs, ip_attr)
    ssid = _attr(attrs, ssid_attr)
    return {
        "ip": str(ip) if ip not in (None, "") else None,
        "ssid": str(ssid) if ssid not in (None, "") else None,
        "rssi_dbm": rssi,
        "rssi_raw": None if raw_rssi is None else str(raw_rssi)[:40],
        "signal": signal_quality(rssi),
    }


# ---- energy counters ----------------------------------------------------------------------------------
# Energy sensors are total_increasing counters. A drop means the counter was reset (the daily counter at
# midnight, the total counter by the reset button or a firmware reset): consumption after a reset is the
# new value itself, never a negative number. Small drops (under RESET_TOLERANCE of the previous value) are
# rounding jitter, as Home Assistant also treats them, and count as nothing.
RESET_TOLERANCE = 0.1


def consumption(points: list[tuple[datetime, float | None]]) -> list[tuple[datetime, float]]:
    """Consumption between consecutive counter readings: [(time of reading, kWh since the previous one)].

    Unavailable readings (None) are skipped and do not count as a reset.
    """
    out: list[tuple[datetime, float]] = []
    prev: float | None = None
    for t, v in points:
        if v is None or not math.isfinite(v) or v < 0:
            continue
        if prev is None:
            prev = v
            continue
        if v >= prev:
            d = v - prev
        elif prev - v <= prev * RESET_TOLERANCE:
            continue  # jitter: keep the higher reading as the reference
        else:
            d = v  # reset: everything since the reset
        out.append((t, d))
        prev = v
    return out


def daily_from_points(points: list[tuple[datetime, float | None]], tz: ZoneInfo) -> dict[date, float]:
    """kWh per local day from counter readings (Home Assistant history), reset-aware."""
    days: dict[date, float] = {}
    for t, d in consumption(points):
        day = t.astimezone(tz).date()
        days[day] = days.get(day, 0.0) + d
    return days


def _ts(v: Any) -> datetime | None:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return datetime.fromtimestamp(v / 1000 if v > 1e11 else v, UTC)
    if isinstance(v, str):
        try:
            dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return None
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    return None


def daily_from_statistics(rows: list[dict], tz: ZoneInfo) -> dict[date, float]:
    """kWh per day from recorder statistics (period "day", type "change").

    Home Assistant's days start at midnight in its own time zone; the label is the date at the middle
    of the period in the RV's time zone, so a few hours of difference between the two never shifts a day.
    A negative change (a statistic that was corrected) counts as zero.
    """
    days: dict[date, float] = {}
    for r in rows:
        start = _ts(r.get("start"))
        change = r.get("change")
        if start is None or not isinstance(change, (int, float)) or isinstance(change, bool):
            continue
        day = (start + timedelta(hours=12)).astimezone(tz).date()
        days[day] = days.get(day, 0.0) + max(0.0, float(change))
    return days


def aggregate(days: dict[date, float], today: date) -> dict:
    """Daily list plus weekly (Monday to Sunday) and monthly totals.

    A week or month is complete when every one of its days up to today has data (so the current
    week can be complete so far). Periods with no data at all are left out.
    """
    first = min(days) if days else None
    daily = [{"date": d.isoformat(), "kwh": round(days[d], 3)} for d in sorted(days)]
    weeks: dict[date, list[float]] = {}
    months: dict[date, list[float]] = {}
    for d, v in days.items():
        weeks.setdefault(d - timedelta(days=d.weekday()), []).append(v)
        months.setdefault(d.replace(day=1), []).append(v)

    def period(start: date, end: date, vals: list[float]) -> dict:
        last = min(end, today)
        needed = (last - start).days + 1
        return {"start": start.isoformat(), "end": end.isoformat(), "kwh": round(sum(vals), 3), "days": len(vals),
                "complete": first is not None and first <= start and len(vals) >= needed,
                "current": start <= today <= end}

    def month_end(m: date) -> date:
        nxt = (m.replace(day=28) + timedelta(days=4)).replace(day=1)
        return nxt - timedelta(days=1)

    return {
        "daily": daily,
        "weekly": [period(w, w + timedelta(days=6), weeks[w]) for w in sorted(weeks)],
        "monthly": [period(m, month_end(m), months[m]) for m in sorted(months)],
        "days_with_data": len(days),
        "first_day": first.isoformat() if first else None,
    }


# ---- sun times (NOAA) ------------------------------------------------------------------------------------
def sun_times(lat: float, lon: float, day: date, tz: ZoneInfo) -> tuple[datetime | None, datetime | None]:
    """Sunrise and sunset on a local date at a position, in local time. (None, None) in polar day or night.

    NOAA's general solar position equations; good to about a minute, plenty for switching lights.
    """
    n = day.timetuple().tm_yday

    def event(rising: bool) -> datetime | None:
        lng_hour = lon / 15
        t = n + ((6 if rising else 18) - lng_hour) / 24
        m = 0.9856 * t - 3.289
        sl = (m + 1.916 * math.sin(math.radians(m)) + 0.020 * math.sin(math.radians(2 * m)) + 282.634) % 360
        ra = math.degrees(math.atan(0.91764 * math.tan(math.radians(sl)))) % 360
        ra = (ra + (math.floor(sl / 90) * 90 - math.floor(ra / 90) * 90)) / 15
        sin_dec = 0.39782 * math.sin(math.radians(sl))
        cos_dec = math.cos(math.asin(sin_dec))
        cos_h = (math.cos(math.radians(90.833)) - sin_dec * math.sin(math.radians(lat))) / (cos_dec * math.cos(math.radians(lat)))
        if cos_h > 1 or cos_h < -1:
            return None
        h = (360 - math.degrees(math.acos(cos_h))) if rising else math.degrees(math.acos(cos_h))
        local_t = h / 15 + ra - 0.06571 * t - 6.622
        ut = (local_t - lng_hour) % 24
        base = datetime.combine(day, time(0), UTC) + timedelta(hours=ut)
        # The UTC hour can belong to the previous or next UTC day; pick the one on the requested local date.
        for shift in (0, -1, 1):
            cand = base + timedelta(days=shift)
            if cand.astimezone(tz).date() == day:
                return cand.astimezone(tz)
        return base.astimezone(tz)

    return event(True), event(False)


# ---- schedules -------------------------------------------------------------------------------------------
def fire_time(trigger: str, at_time: str | None, offset_minutes: int, day: date, tz: ZoneInfo,
              position: tuple[float, float] | None) -> tuple[datetime | None, str | None]:
    """When a schedule fires on a local date: (time, None) or (None, reason it cannot)."""
    if trigger == "time":
        if not at_time:
            return None, "No time set"
        hh, mm = (int(x) for x in at_time.split(":"))
        return datetime.combine(day, time(hh, mm), tz), None
    if position is None:
        return None, "No GPS position for sunrise and sunset"
    rise, sset = sun_times(position[0], position[1], day, tz)
    base = rise if trigger == "sunrise" else sset
    if base is None:
        return None, "The sun does not rise or set here today"
    return base + timedelta(minutes=offset_minutes), None


def is_due(fire_at: datetime | None, now: datetime, last_run_on: date | None, day: date, grace_minutes: int) -> bool:
    """Due once per day: at or after its time, within the grace period (a server that was down longer skips it)."""
    if fire_at is None or last_run_on == day:
        return False
    late = (now - fire_at).total_seconds()
    return 0 <= late <= grace_minutes * 60
