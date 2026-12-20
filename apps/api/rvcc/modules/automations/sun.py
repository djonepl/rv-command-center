"""Sunrise and sunset from the RV's own position, computed locally (works offline, follows the RV).

The standard sunrise equation (NOAA's simplified form): good to about a minute away from the poles,
which is far closer than anyone needs for "turn the porch light on when it's dark".
"""

import math
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

J2000 = 2451545.0
_EPOCH = datetime(2000, 1, 1, 12, tzinfo=UTC)  # JD 2451545.0
HORIZON = -0.833  # sun's centre this far below the horizon = sunrise/sunset (refraction + disc)


def _jd_to_dt(jd: float) -> datetime:
    return _EPOCH + timedelta(days=jd - J2000)


@dataclass(frozen=True)
class SunDay:
    """One solar day near `day`. rise/set are None in polar night (polar=night) or midnight sun (polar=day)."""

    day: date
    sunrise: datetime | None
    sunset: datetime | None
    polar: str | None = None  # None | "night" | "day"


def sun_day(day: date, lat: float, lon: float) -> SunDay:
    jd0 = day.toordinal() + 1721424.5  # Julian date at 00:00 UTC
    n = math.ceil(jd0 - J2000 + 0.0008)
    jstar = n - lon / 360.0
    m = math.radians((357.5291 + 0.98560028 * jstar) % 360)
    c = 1.9148 * math.sin(m) + 0.02 * math.sin(2 * m) + 0.0003 * math.sin(3 * m)
    lam = math.radians((math.degrees(m) + c + 180 + 102.9372) % 360)
    transit = J2000 + jstar + 0.0053 * math.sin(m) - 0.0069 * math.sin(2 * lam)
    sin_d = math.sin(lam) * math.sin(math.radians(23.4397))
    cos_d = math.cos(math.asin(sin_d))
    phi = math.radians(lat)
    cos_w = (math.sin(math.radians(HORIZON)) - math.sin(phi) * sin_d) / (math.cos(phi) * cos_d)
    if cos_w > 1:
        return SunDay(day, None, None, "night")
    if cos_w < -1:
        return SunDay(day, None, None, "day")
    w = math.degrees(math.acos(cos_w))
    return SunDay(day, _jd_to_dt(transit - w / 360), _jd_to_dt(transit + w / 360))


def events(now: datetime, lat: float, lon: float, sunset_offset_min: float = 0, sunrise_offset_min: float = 0,
           days: int = 1) -> list[tuple[datetime, str]]:
    """Sunrise and sunset (with offsets) from `days` days before to after now, in time order."""
    out: list[tuple[datetime, str]] = []
    base = now.astimezone(UTC).date()
    for k in range(-days - 1, days + 2):
        sd = sun_day(base + timedelta(days=k), lat, lon)
        if sd.sunrise:
            out.append((sd.sunrise + timedelta(minutes=sunrise_offset_min), "sunrise"))
        if sd.sunset:
            out.append((sd.sunset + timedelta(minutes=sunset_offset_min), "sunset"))
    out.sort()
    # Offsets can make neighbouring days overlap; keep the order strictly alternating by time only.
    return out


def is_dark(now: datetime, lat: float, lon: float, sunset_offset_min: float = 0, sunrise_offset_min: float = 0) -> bool:
    """Between sunset (+ offset) and the next sunrise (+ offset)."""
    past = [e for e in events(now, lat, lon, sunset_offset_min, sunrise_offset_min) if e[0] <= now]
    if not past:
        return sun_day(now.astimezone(UTC).date(), lat, lon).polar == "night"
    # In polar night / midnight sun there may be no event for a while: the last one still decides.
    last_t, last = past[-1]
    polar = sun_day(now.astimezone(UTC).date(), lat, lon).polar
    if polar is not None and now - last_t > timedelta(hours=36):
        return polar == "night"
    return last == "sunset"


def today(now: datetime, lat: float, lon: float, tz) -> dict:
    """Sunrise and sunset of the local day, for the screens."""
    local = now.astimezone(tz).date()
    rise = sett = None
    for t, kind in events(now, lat, lon, days=1):
        if t.astimezone(tz).date() != local:
            continue
        if kind == "sunrise":
            rise = t
        else:
            sett = t
    return {"sunrise": rise, "sunset": sett, "dark": is_dark(now, lat, lon)}
