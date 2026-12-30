"""What the weather means for an awning that may be out. Pure rules over what the Weather module reported.

Levels: 0 nothing, 1 advisory, 2 high, 3 severe. A reason is either about now or about a coming hour ("at"), and the two are
never mixed up. The limits are the owner's own settings. No wind speed is ever called safe.

Nothing here invents a distance or an arrival time for a storm: RVCC has no radar. It knows the official alerts for this
place and the hourly forecast.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta

KPH = 0.621371
CALM = 0.9  # a value must fall to this share of its limit before it counts as over
SOON = timedelta(hours=2)

# Alerts that say something about awnings. Heat, air quality, fog and the like do not.
_ALERT_WORDS = ("wind", "thunder", "tornado", "hurricane", "tropical", "gale", "storm", "squall", "hail", "blizzard", "dust")


@dataclass(frozen=True)
class Limits:
    wind_advisory: float
    gust_advisory: float
    high: float
    severe: float
    rise: float  # mph within an hour and a half
    rain: float  # inches per hour
    hours: float  # look ahead
    max_age: timedelta
    storms: bool = True
    alerts: bool = True


@dataclass(frozen=True)
class Reason:
    kind: str  # wind, gust, rising, storm, rain, alert
    level: int
    at: datetime | None = None  # None: now
    mph: float | None = None
    rain: float | None = None
    name: str | None = None  # of an official alert
    until: datetime | None = None

    def out(self) -> dict:
        return {"kind": self.kind, "level": self.level, "when": "now" if self.at is None else "forecast", "at": self.at,
                "mph": None if self.mph is None else round(self.mph), "inches": self.rain, "name": self.name, "until": self.until}


@dataclass
class Risk:
    known: bool  # is there current weather to judge by?
    problem: str | None = None  # off, none, old, simulated, no_forecast, no_alerts
    level: int = 0
    reasons: list[Reason] = field(default_factory=list)  # the worst first
    wind_mph: float | None = None
    gust_mph: float | None = None
    next_gust_mph: float | None = None  # the strongest within the look-ahead
    next_gust_at: datetime | None = None
    observed_at: datetime | None = None

    @property
    def now(self) -> Reason | None:
        return next((r for r in self.reasons if r.at is None), None)

    @property
    def main(self) -> Reason | None:
        return self.reasons[0] if self.reasons else None


def _time(v) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else None


def _mph(v) -> float | None:
    return round(v * KPH, 1) if isinstance(v, int | float) and not isinstance(v, bool) else None


def _wind_level(wind: float | None, gust: float | None, x: Limits, share: float) -> tuple[int, str, float | None]:
    top = max(wind or 0, gust or 0)
    strongest = ("gust", gust) if (gust or 0) >= (wind or 0) else ("wind", wind)
    if top >= x.severe * share:
        return 3, *strongest
    if top >= x.high * share:
        return 2, *strongest
    if gust is not None and gust >= x.gust_advisory * share:
        return 1, "gust", gust
    if wind is not None and wind >= x.wind_advisory * share:
        return 1, "wind", wind
    return 0, *strongest


def alert_level(event: str, severity: str) -> int:
    e = event.lower()
    if not any(w in e for w in _ALERT_WORDS):
        return 0
    if "warning" in e and (severity == "critical" or "tornado" in e or "thunderstorm" in e):
        return 3
    return 2 if "warning" in e else 1


def assess(w: dict | None, observed_at: datetime | None, x: Limits, samples: list[tuple[datetime, float]], now: datetime, *,
           holding: bool = False, simulated: bool = False) -> Risk:
    """holding: a warning is up, so the limits to end it are a little lower than those that started it."""
    if not isinstance(w, dict):
        return Risk(False, "none")
    if observed_at is None or now - observed_at > x.max_age:
        return Risk(False, "old", observed_at=observed_at)
    share = CALM if holding else 1.0
    wind, gust = _mph(w.get("wind_kph")), _mph(w.get("gust_kph"))
    if wind is None and gust is None:
        return Risk(False, "none", observed_at=observed_at)
    risk = Risk(True, None, wind_mph=wind, gust_mph=gust, observed_at=observed_at)
    found: list[Reason] = []
    level, kind, mph = _wind_level(wind, gust, x, share)
    if level:
        found.append(Reason(kind, level, None, mph))
    low = min((g for t, g in samples if timedelta(0) <= now - t <= timedelta(minutes=90)), default=None)
    if gust is not None and low is not None and gust - low >= x.rise:
        found.append(Reason("rising", 1, None, gust))
    if x.storms and w.get("thunder"):
        found.append(Reason("storm", 2))

    hours = [h for h in w.get("hourly") or [] if isinstance(h, dict)]
    ahead = []
    for h in hours:
        at, until = _time(h.get("at")), _time(h.get("until"))
        if at is not None and until is not None and until > now and at <= now + timedelta(hours=x.hours):
            ahead.append((at, until, h))
    if not ahead:
        risk.problem = "no_forecast"
    best: dict[str, Reason] = {}
    for at, until, h in ahead:
        when = max(at, now)
        level, kind, mph = _wind_level(_mph(h.get("wind_kph")), _mph(h.get("gust_kph")), x, share)
        g = _mph(h.get("gust_kph"))
        if g is not None and (risk.next_gust_mph is None or g > risk.next_gust_mph):
            risk.next_gust_mph, risk.next_gust_at = g, when
        if level:
            # A forecast is a reason to act in good time, not an emergency yet.
            r = Reason("gust" if kind == "gust" else "wind", 2 if level >= 2 and at - now <= SOON else 1, when, mph)
            old = best.get("wind")
            if old is None:
                best["wind"] = r
            else:  # from when on, how strong at most
                best["wind"] = Reason(r.kind if (mph or 0) > (old.mph or 0) else old.kind, max(old.level, r.level), old.at, max(old.mph or 0, mph or 0))
        if x.storms and h.get("thunder") and "storm" not in best:
            best["storm"] = Reason("storm", 2 if at - now <= SOON else 1, when)
        rain = h.get("rain_mm")
        if isinstance(rain, int | float) and rain / 25.4 >= x.rain * share and "rain" not in best:
            best["rain"] = Reason("rain", 1, when, rain=round(rain / 25.4, 2))
    now_level = max((r.level for r in found), default=0)
    for k, r in best.items():
        if k == "wind" and now_level >= 1 and (r.mph or 0) < x.high and any(f.kind in ("wind", "gust") for f in found):
            continue  # it blows already: the same wind an hour later is no news
        found.append(r)

    if x.alerts:
        if w.get("alerts_ok") is False:
            risk.problem = risk.problem or "no_alerts"
        for a in w.get("alerts") or []:
            if not isinstance(a, dict):
                continue
            ends, starts = _time(a.get("expires")), _time(a.get("starts"))
            level = alert_level(str(a.get("event") or ""), str(a.get("severity") or ""))
            if not level or (ends is not None and ends <= now) or (starts is not None and starts > now + timedelta(hours=x.hours)):
                continue
            later = starts if starts is not None and starts > now else None
            found.append(Reason("alert", min(level, 2) if later else level, later, name=str(a["event"])[:80], until=ends))
    if simulated:
        risk.problem = "simulated"
    # The worst first. For the same level: what is happening before what is coming, an official alert before our own reading.
    order = {"alert": 0, "storm": 1, "gust": 2, "wind": 2, "rising": 3, "rain": 4}
    risk.reasons = sorted(found, key=lambda r: (-r.level, r.at is not None, order[r.kind], r.at or now))
    risk.level = risk.reasons[0].level if risk.reasons else 0
    return risk
