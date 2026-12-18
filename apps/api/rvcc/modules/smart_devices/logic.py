"""Pure smart-device logic: readings, battery levels, leak/contact state, comfort, readiness, statistics.

No database and no Home Assistant here. Rules that hold everywhere:
- unavailable, unknown or missing is reported as such: never dry, closed, 0 or "normal";
- Home Assistant's availability is the availability. An unchanged reading (a door that stays closed,
  a dry leak sensor) is not stale: battery Matter sensors sleep and report rarely;
- last_reported is "last report in Home Assistant", not the last radio contact.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

UNAVAILABLE = ("unavailable", "unknown", "none", "")


@dataclass
class Ent:
    """One cached Home Assistant entity, as this module needs it."""

    entity_id: str
    found: bool
    state: str | None
    attributes: dict[str, Any]
    unit: str | None
    reported_at: datetime | None

    @property
    def available(self) -> bool:
        return self.found and (self.state or "").strip().lower() not in UNAVAILABLE

    @property
    def availability(self) -> str:
        """online, unavailable, unknown or missing (not in Home Assistant)."""
        if not self.found:
            return "missing"
        s = (self.state or "").strip().lower()
        if s == "unavailable" or s == "none" or s == "":
            return "unavailable"
        if s == "unknown":
            return "unknown"
        return "online"


MISSING = Ent("", False, None, {}, None, None)


def number(state: str | None) -> float | None:
    try:
        v = float(str(state))
    except (TypeError, ValueError):
        return None
    return v if v == v and v not in (float("inf"), float("-inf")) else None


def to_c(value: float | None, unit: str | None) -> float | None:
    """A temperature in °C (the stored unit) from Home Assistant's value and unit."""
    if value is None:
        return None
    if unit == "°F":
        return (value - 32) * 5 / 9
    if unit == "K":
        return value - 273.15
    return value


def c_to_display(c: float | None, imperial: bool) -> float | None:
    if c is None:
        return None
    return round(c * 9 / 5 + 32, 1) if imperial else round(c, 1)


def display_to_c(v: float | None, imperial: bool) -> float | None:
    if v is None:
        return None
    return (v - 32) * 5 / 9 if imperial else v


def binary(e: Ent) -> bool | None:
    if not e.available:
        return None
    s = (e.state or "").lower()
    return True if s == "on" else False if s == "off" else None


# ---- battery --------------------------------------------------------------------------------------------
def battery_status(pct: float | None, low_flag: bool | None, has_low_entity: bool, warning_pct: float,
                   critical_pct: float) -> str:
    """normal, warning, critical, low (Home Assistant's own warning) or unknown.

    Home Assistant's binary battery warning wins over an apparently healthy percentage."""
    if low_flag is True:
        return "low"
    if pct is not None:
        if pct <= critical_pct:
            return "critical"
        if pct <= warning_pct:
            return "warning"
        if has_low_entity and low_flag is None:
            return "normal"
        return "normal"
    if low_flag is False:
        return "normal"
    return "unknown"


BATTERY_LABEL = {"normal": "Normal", "warning": "Getting low", "critical": "Critical", "low": "Low battery",
                 "unknown": "Unable to determine"}


# ---- leak and contact ------------------------------------------------------------------------------------
LEAK_LABEL = {"dry": "Dry", "wet": "WATER DETECTED", "offline": "Offline", "unknown": "Unknown"}
CONTACT_LABEL = {"closed": "Closed", "open": "Open", "offline": "Offline", "unknown": "Unknown"}


def leak_state(e: Ent) -> str:
    """off = dry, on = wet, unavailable/missing = offline, anything else = unknown."""
    if e.availability in ("missing", "unavailable"):
        return "offline"
    v = binary(e)
    return "wet" if v is True else "dry" if v is False else "unknown"


def contact_state(e: Ent) -> str:
    """off = closed, on = open, unavailable/missing = offline, anything else = unknown."""
    if e.availability in ("missing", "unavailable"):
        return "offline"
    v = binary(e)
    return "open" if v is True else "closed" if v is False else "unknown"


def leak_transition(rt: dict, state: str, at: datetime) -> tuple[dict, str | None]:
    """New leak runtime and what happened: "started", "ended" or None.

    Only a confirmed dry reading ends a leak. A wet sensor that goes offline stays a leak ("latched")."""
    rt = dict(rt)
    active = bool(rt.get("active"))
    event = None
    if state == "wet":
        if not active:
            rt.update(active=True, since=at.isoformat(), last_detected_at=at.isoformat())
            event = "started"
        rt["latched_offline"] = False
    elif state == "dry":
        if active:
            rt.update(active=False, ended_at=at.isoformat())
            event = "ended"
        rt["latched_offline"] = False
    else:  # offline / unknown: unable to verify, keep what we knew
        if active:
            rt["latched_offline"] = True
    rt["state"] = state
    return rt, event


def contact_transition(rt: dict, state: str, at: datetime) -> tuple[dict, str | None]:
    """New contact runtime and what happened: "opened", "closed" or None. Offline never closes it."""
    rt = dict(rt)
    was_open = rt.get("state_known") == "open"
    event = None
    if state == "open":
        if not was_open:
            rt.update(open_since=at.isoformat(), last_opened_at=at.isoformat())
            event = "opened"
        rt["state_known"] = "open"
    elif state == "closed":
        if was_open or rt.get("state_known") is None:
            if was_open:
                event = "closed"
            rt["last_closed_at"] = at.isoformat() if was_open else rt.get("last_closed_at")
            rt["open_since"] = None
        rt["state_known"] = "closed"
    rt["state"] = state
    return rt, event


def readiness(state: str) -> str:
    """Travel readiness of one contact: ok (confirmed closed), warning (open), unverified (offline/unknown)."""
    return {"closed": "ok", "open": "warning"}.get(state, "unverified")


def overall_readiness(items: list[str]) -> str:
    """ready, not_ready (something open) or unverified (something cannot be checked). Empty = none."""
    if not items:
        return "none"
    if "warning" in items:
        return "not_ready"
    if "unverified" in items:
        return "unverified"
    return "ready"


# ---- climate ---------------------------------------------------------------------------------------------
def comfort(temp_c: float | None, hum: float | None, t_lo: float | None, t_hi: float | None,
            h_lo: float | None, h_hi: float | None) -> str | None:
    """comfortable, cold, warm, dry, humid; None when nothing to judge."""
    if temp_c is None and hum is None:
        return None
    if temp_c is not None and t_lo is not None and temp_c < t_lo:
        return "cold"
    if temp_c is not None and t_hi is not None and temp_c > t_hi:
        return "warm"
    if hum is not None and h_hi is not None and hum > h_hi:
        return "humid"
    if hum is not None and h_lo is not None and hum < h_lo:
        return "dry"
    return "comfortable"


def threshold_hits(temp_c: float | None, hum: float | None, cfg: dict) -> list[tuple[str, str, float, float]]:
    """(metric, "above"|"below", value, limit) for configured alert thresholds that are crossed."""
    out = []
    for metric, v in (("temperature", temp_c), ("humidity", hum)):
        if v is None:
            continue
        hi, lo = cfg.get(f"{metric}_high"), cfg.get(f"{metric}_low")
        if isinstance(hi, (int, float)) and v > hi:
            out.append((metric, "above", v, hi))
        if isinstance(lo, (int, float)) and v < lo:
            out.append((metric, "below", v, lo))
    return out


def stats(values: list[float]) -> dict:
    """Min, max and mean of the readings (no invented points). Empty = all None."""
    if not values:
        return {"min": None, "max": None, "avg": None, "count": 0}
    return {"min": min(values), "max": max(values), "avg": sum(values) / len(values), "count": len(values)}


def average(values: list[float | None]) -> float | None:
    """Average of the available readings only."""
    v = [x for x in values if x is not None]
    return sum(v) / len(v) if v else None


def should_sample(last: tuple[datetime, float] | None, value: float, at: datetime, min_seconds: int = 60,
                  heartbeat_seconds: int = 3600) -> bool:
    """Write a sample when the value changed (and a minute passed), or once an hour as a heartbeat."""
    if last is None:
        return True
    age = (at - last[0]).total_seconds()
    if age < min_seconds:
        return False
    return abs(value - last[1]) >= 0.05 or age >= heartbeat_seconds


def render(template: str, values: dict[str, str]) -> str:
    out = template
    for k, v in values.items():
        out = out.replace("{" + k + "}", v)
    return " ".join(out.split())
