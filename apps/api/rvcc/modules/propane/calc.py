"""Propane calculations. Pure functions (no database, no clock), so they are easy to test.

Fill percentage comes from Home Assistant's template sensors (the source of truth). Only if a
tank has no usable percentage entity is it calculated here from the liquid height, with the
same provisional linear calibration: clamp(height / full_height * 100, 0, 100).

Remaining pounds are estimates: percentage / 100 x rated capacity.
An unavailable sensor is never treated as an empty tank.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from statistics import median
from typing import Any
from zoneinfo import ZoneInfo

LEVELS = ("normal", "warning", "critical", "offline")
RANK = {"normal": 0, "warning": 1, "critical": 2, "offline": 3}

_LENGTH_TO_IN = {"in": 1.0, '"': 1.0, "inch": 1.0, "mm": 1 / 25.4, "cm": 1 / 2.54, "m": 100 / 2.54, "ft": 12.0}


def to_inches(value: float | None, unit: str | None) -> float | None:
    if value is None:
        return None
    factor = _LENGTH_TO_IN.get((unit or "in").strip().lower())
    return None if factor is None else value * factor


def to_celsius(value: float | None, unit: str | None) -> float | None:
    if value is None:
        return None
    u = (unit or "°C").strip().upper().replace("º", "°")
    if u in ("°F", "F"):
        return (value - 32) * 5 / 9
    if u in ("K",):
        return value - 273.15
    return value


def clamp_pct(v: float) -> float:
    return max(0.0, min(100.0, v))


def pct_from_height(height_in: float | None, full_height_in: float) -> float | None:
    if height_in is None or full_height_in <= 0:
        return None
    return clamp_pct(height_in / full_height_in * 100)


@dataclass
class Thresholds:
    low_pct: float = 20
    critical_pct: float = 10
    battery_low_pct: float = 20
    battery_critical_pct: float = 10
    quality_poor_pct: float = 50
    stale_minutes: float = 120


def level_status(pct: float | None, t: Thresholds) -> str:
    if pct is None:
        return "offline"
    if pct <= t.critical_pct:
        return "critical"
    if pct <= t.low_pct:
        return "warning"
    return "normal"


def battery_status(v: float | None, t: Thresholds) -> str | None:
    if v is None:
        return None
    return "critical" if v <= t.battery_critical_pct else "warning" if v <= t.battery_low_pct else "normal"


def quality_status(v: float | None, t: Thresholds) -> str | None:
    if v is None:
        return None
    return "warning" if v < t.quality_poor_pct else "normal"


def worst(states: list[str | None]) -> str:
    present = [s for s in states if s]
    return max(present, key=lambda s: RANK[s]) if present else "offline"


@dataclass
class Measure:
    """One input value as read from the Home Assistant cache."""

    value: float | None = None
    unit: str | None = None
    available: bool = False
    found: bool = False
    reported_at: datetime | None = None


@dataclass
class TankInput:
    key: str
    location: str
    name: str
    capacity_lb: float
    percent: Measure = field(default_factory=Measure)
    height: Measure = field(default_factory=Measure)
    temperature: Measure = field(default_factory=Measure)
    battery: Measure = field(default_factory=Measure)
    quality: Measure = field(default_factory=Measure)
    last_known: dict | None = None  # newest stored sample: {"percent", "lb", "at"}


def tank_view(t: TankInput, th: Thresholds, at: datetime, *, full_height_in: float = 15,
              height_fallback: bool = True) -> dict[str, Any]:
    pct, source = None, None
    if t.percent.available and t.percent.value is not None:
        pct, source = clamp_pct(t.percent.value), "homeassistant"
    height_in = to_inches(t.height.value, t.height.unit) if t.height.available else None
    if pct is None and height_fallback and height_in is not None:
        pct, source = pct_from_height(height_in, full_height_in), "calculated"

    # Freshness: the Mopeka sensor's own report time is the best signal (a template sensor
    # only updates when its value changes). Fall back to the percentage entity.
    candidates = [m.reported_at for m in (t.height, t.percent) if m.available and m.reported_at]
    reported_at = max(candidates) if candidates else None
    age = (at - reported_at).total_seconds() if reported_at else None
    available = pct is not None
    stale = available and (age is None or age > th.stale_minutes * 60)

    if available:
        availability = "stale" if stale else "ok"
        shown_pct, shown_at = pct, reported_at
    else:
        found = t.percent.found or (height_fallback and t.height.found)
        availability = "unavailable" if found else "not_found"
        lk = t.last_known or {}
        shown_pct, shown_at = lk.get("percent"), lk.get("at")
    lb = None if shown_pct is None else shown_pct / 100 * t.capacity_lb

    battery = t.battery.value if t.battery.available else None
    quality = t.quality.value if t.quality.available else None
    temp_c = to_celsius(t.temperature.value, t.temperature.unit) if t.temperature.available else None
    lvl = level_status(shown_pct, th) if availability == "ok" else "offline"
    b, q = battery_status(battery, th), quality_status(quality, th)
    return {
        "key": t.key, "location": t.location, "name": t.name, "capacity_lb": t.capacity_lb,
        "percent": _r(shown_pct, 1), "remaining_lb": _r(lb, 1), "remaining_lb_exact": lb, "percent_source": source if available else "last_known",
        "height_in": _r(height_in, 2), "temp_c": _r(temp_c, 1), "battery_pct": _r(battery, 1),
        "quality_pct": _r(quality, 1), "availability": availability, "is_current": availability == "ok",
        "reported_at": shown_at, "age_seconds": None if age is None or not available else round(age),
        "level_status": lvl, "battery_status": b, "quality_status": q,
        "status": worst([lvl, b, q]) if availability == "ok" else "offline",
    }


def combined_view(tanks: list[dict[str, Any]]) -> dict[str, Any]:
    """Totals across tanks. A tank with no reading makes the total incomplete, never zero."""
    capacity = sum(t["capacity_lb"] for t in tanks)
    missing = [t["location"] for t in tanks if t["remaining_lb"] is None]
    stale = [t["location"] for t in tanks if t["remaining_lb"] is not None and not t["is_current"]]
    known_lb = sum(t.get("remaining_lb_exact", t["remaining_lb"]) for t in tanks if t["remaining_lb"] is not None)
    complete = not missing and bool(tanks)
    total_pct = known_lb / capacity * 100 if complete and capacity else None
    statuses = [t["status"] for t in tanks]
    if not tanks:
        status = "offline"
    elif all(s == "offline" for s in statuses):
        status = "offline"
    else:
        status = worst([s for s in statuses if s != "offline"] + (["warning"] if missing or stale else []))
    return {
        "capacity_lb": capacity, "remaining_lb": _r(known_lb, 1) if tanks and len(missing) < len(tanks) else None,
        "percent": _r(total_pct, 1), "complete": complete, "missing": missing, "stale": stale,
        "status": status,
    }


def _r(v: float | None, n: int) -> float | None:
    return None if v is None else round(v, n)


# ---- history and consumption -----------------------------------------------------------------
Point = tuple[datetime, float]


def hourly(points: list[Point]) -> list[Point]:
    """Median per hour: smooths ultrasonic noise and short temperature wobble."""
    buckets: dict[datetime, list[float]] = defaultdict(list)
    for at, v in points:
        buckets[at.replace(minute=0, second=0, microsecond=0)].append(v)
    return [(h, median(vs)) for h, vs in sorted(buckets.items())]


def find_refills(series: list[Point], min_rise_pct: float) -> list[int]:
    """Indexes in an hourly series where the level jumped up by at least min_rise_pct (a refill or swap)."""
    out = []
    for i in range(1, len(series)):
        before = median(v for _, v in series[max(0, i - 3):i])
        after = median(v for _, v in series[i:i + 3])
        if after - before >= min_rise_pct and series[i][1] - series[i - 1][1] >= min_rise_pct / 2:
            if not out or i - out[-1] > 3:
                out.append(i)
    return out


def _segments(series: list[Point], refills: list[int]) -> list[list[Point]]:
    cuts = [0, *refills, len(series)]
    return [series[a:b] for a, b in zip(cuts, cuts[1:]) if b > a]


def _drop(seg: list[Point]) -> float:
    """Level used in a segment: start minus end, each the median of up to 3 hourly points."""
    if len(seg) < 2:
        return 0.0
    k = min(3, len(seg) // 2) or 1
    return max(0.0, median(v for _, v in seg[:k]) - median(v for _, v in seg[-k:]))


@dataclass
class TankHistory:
    key: str
    location: str
    capacity_lb: float
    points: list[Point]  # (time, percent), only current (not stale, not unavailable) readings


def consumption(tanks: list[TankHistory], *, now: datetime, refill_min_pct: float = 15,
                min_days: float = 3, min_total_lb: float = 1.0, tz: str = "UTC",
                window_days: int = 30) -> dict[str, Any]:
    """Estimated daily use and refills. Refill jumps are cut out; a forecast needs enough clean history."""
    zone = zone_of(tz)
    refills, daily = [], defaultdict(float)
    refill_days: set[date] = set()
    used_lb, span_days, covered_hours = 0.0, 0.0, 0
    since = now - timedelta(days=window_days)
    for t in tanks:
        series = hourly(t.points)
        idx = find_refills(series, refill_min_pct)
        for i in idx:
            refills.append({"tank": t.key, "location": t.location, "at": series[i][0],
                            "from_pct": round(series[i - 1][1], 1), "to_pct": round(series[i][1], 1)})
            refill_days.add(series[i][0].astimezone(zone).date())
        for seg in _segments(series, idx):
            # Daily use: per local day, the drop within the day (refill hours excluded by the segment cut).
            by_day: dict[date, list[Point]] = defaultdict(list)
            for p in seg:
                by_day[p[0].astimezone(zone).date()].append(p)
            prev_last: Point | None = None
            for d in sorted(by_day):
                pts = by_day[d]
                if prev_last is not None and (pts[0][0] - prev_last[0]) <= timedelta(hours=3):
                    pts = [prev_last, *pts]  # bridge midnight so no use is lost between days
                daily[d] += _drop(pts) / 100 * t.capacity_lb
                prev_last = by_day[d][-1]
            recent = [p for p in seg if p[0] >= since]
            used_lb += _drop(recent) / 100 * t.capacity_lb
        recent_all = [p for p in series if p[0] >= since]
        if len(recent_all) >= 2:
            span = (recent_all[-1][0] - recent_all[0][0]).total_seconds() / 86400
            span_days = max(span_days, span)
            covered_hours = max(covered_hours, len(recent_all))

    result: dict[str, Any] = {
        "refills": sorted(refills, key=lambda r: r["at"]),
        "daily": [{"date": d.isoformat(), "lb": round(v, 2), "refill": d in refill_days} for d, v in sorted(daily.items())],
        "span_days": round(span_days, 1), "used_lb": round(used_lb, 2),
        "avg_lb_per_day": None, "forecast_ok": False, "reason": None,
    }
    if span_days < min_days:
        result["reason"] = f"Needs at least {min_days:g} days of readings; there are {span_days:.1f}."
    elif covered_hours < span_days * 24 * 0.5:
        result["reason"] = "Too many gaps in the readings to estimate use reliably."
    elif used_lb < min_total_lb:
        result["reason"] = f"Less than {min_total_lb:g} lb used so far, too little to estimate from."
    else:
        result["avg_lb_per_day"] = round(used_lb / span_days, 2)
        result["forecast_ok"] = True
    return result


def days_remaining(remaining_lb: float | None, est: dict[str, Any], complete: bool) -> float | None:
    if not complete or remaining_lb is None or not est.get("forecast_ok") or not est.get("avg_lb_per_day"):
        return None
    return round(remaining_lb / est["avg_lb_per_day"], 1)


def zone_of(tz: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz)
    except Exception:  # noqa: BLE001 - unknown names fall back to UTC
        return ZoneInfo("UTC")


# ---- refill log ------------------------------------------------------------------------------
LB_PER_GALLON = 4.24  # liquid propane at 60 °F
MATCH_DAYS = 2  # a logged refill and a rise the sensor saw are the same one when they are this close
SUGGEST_FROM_PCT = 50  # an empty tank's reading jumps around low levels: that is not a refill to ask about


def per_gallon(cost: Any, gallons: float | None) -> float | None:
    return None if cost is None or not gallons else round(float(cost) / gallons, 2)


def is_logged(tank: str, on: date, logged: list[tuple[str, date]]) -> bool:
    return any(k == tank and abs((d - on).days) <= MATCH_DAYS for k, d in logged)


def unlogged(seen: list[dict[str, Any]], logged: list[tuple[str, date]]) -> list[dict[str, Any]]:
    """Refills the sensors saw that nobody logged, newest first. One per tank when several are close together."""
    out: list[dict[str, Any]] = []
    for s in sorted(seen, key=lambda s: s["on"], reverse=True):
        if s["to_pct"] < SUGGEST_FROM_PCT or is_logged(s["tank_key"], s["on"], logged):
            continue
        if not is_logged(s["tank_key"], s["on"], [(o["tank_key"], o["on"]) for o in out]):
            out.append(s)
    return out


def cost_summary(rows: list[tuple[Any, float | None]]) -> dict[str, Any]:
    """Total paid, gallons and the average price per gallon, from refills that have both a price and gallons."""
    costs = [float(c) for c, _ in rows if c is not None]
    gallons = [g for _, g in rows if g]
    both = [(float(c), g) for c, g in rows if c is not None and g]
    return {"cost": round(sum(costs), 2) if costs else None, "gallons": round(sum(gallons), 1) if gallons else None,
            "per_gallon": per_gallon(sum(c for c, _ in both), sum(g for _, g in both)) if both else None}


def downsample(rows: list[tuple[datetime, dict[str, float | None]]], start: datetime, end: datetime,
               buckets: int = 300) -> list[dict[str, Any]]:
    """Average numeric fields into at most `buckets` time buckets (for charts on small screens)."""
    if not rows:
        return []
    width = max(1.0, (end - start).total_seconds() / buckets)
    acc: dict[int, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for at, vals in rows:
        b = int((at - start).total_seconds() // width)
        for k, v in vals.items():
            if v is not None:
                acc[b][k].append(v)
    out = []
    for b in sorted(acc):
        out.append({"t": (start + timedelta(seconds=(b + 0.5) * width)).isoformat(),
                    **{k: round(sum(vs) / len(vs), 2) for k, vs in acc[b].items()}})
    return out
