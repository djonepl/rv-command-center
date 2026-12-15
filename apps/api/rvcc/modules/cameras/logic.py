"""Pure helpers for Blink cameras: attribute reading, snapshot time, battery and Sync Module status.

Rules from the spec (verified on Lukas's cameras, 2026-12-15):
- `battery` ("ok"/"low") is the authoritative battery status. Raw battery_voltage / battery_level are
  shown only as raw diagnostics: no percentage is ever calculated, and the doorbell's battery_level 1
  is not 1 %.
- Null or missing attributes are unavailable, never zero.
- The capture time is the `ts` of the `thumbnail` URL, not Home Assistant's last_updated.
- An idle camera state is not proof the camera is online.
"""

import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlparse

ARMED_STATES = {"armed_away", "armed_home", "armed_night", "armed_vacation", "armed_custom_bypass", "triggered"}
UNAVAILABLE = {"unavailable", "unknown", "none", ""}


def thumbnail_time(thumbnail: Any) -> datetime | None:
    """The Unix time in the thumbnail URL's ts parameter (seconds, or milliseconds if that large)."""
    if not isinstance(thumbnail, str) or "ts=" not in thumbnail:
        return None
    try:
        values = parse_qs(urlparse(thumbnail).query).get("ts")
        ts = float(values[0]) if values else None
    except (ValueError, TypeError):
        return None
    if ts is None or ts <= 0:
        return None
    if ts > 1e12:
        ts /= 1000
    try:
        return datetime.fromtimestamp(ts, UTC)
    except (OverflowError, OSError, ValueError):
        return None


def num(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and f not in (float("inf"), float("-inf")) else None


def flag(v: Any) -> bool | None:
    if isinstance(v, bool):
        return v
    if isinstance(v, str) and v.lower() in ("true", "on", "yes"):
        return True
    if isinstance(v, str) and v.lower() in ("false", "off", "no"):
        return False
    return None


def text(v: Any, n: int = 60) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s[:n] if s else None


def battery_status(attrs: dict) -> str | None:
    """'ok', 'low' or another word Blink uses; None when not reported."""
    b = attrs.get("battery")
    if not isinstance(b, str) or not b.strip():
        return None
    return b.strip().lower()[:20]


def readings(attrs: dict) -> dict:
    """The attributes shown on a camera tile. Missing or null = None (unavailable)."""
    battery = battery_status(attrs)
    return {
        "battery": battery,
        "battery_low": battery == "low",
        "wifi_strength": num(attrs.get("wifi_strength")),
        "sync_signal_strength": num(attrs.get("sync_signal_strength")),
        "temperature_f": num(attrs.get("temperature")),
        "temperature_c": num(attrs.get("temperature_c")),
        "motion_enabled": flag(attrs.get("motion_enabled")),
        "motion_detected": flag(attrs.get("motion_detected")),
    }


def diagnostics(attrs: dict) -> dict:
    """Advanced details: raw values, never the thumbnail URL, clip URLs or anything with a token."""
    clips = attrs.get("recent_clips")
    return {
        "battery_voltage_raw": num(attrs.get("battery_voltage")),
        "battery_level_raw": num(attrs.get("battery_level")),
        "temperature_calibrated": num(attrs.get("temperature_calibrated")),
        "firmware": text(attrs.get("version")),
        "sync_module": text(attrs.get("sync_module")),
        "last_record": text(attrs.get("last_record"), 40),
        "recent_clips": len(clips) if isinstance(clips, list | dict) else None,
        "brand": text(attrs.get("brand")),
    }


def sync_module(state: str | None, attrs: dict, present: bool) -> dict:
    """Connectivity (from the `status` attribute) and armed state (from the entity state), kept apart."""
    s = (state or "").strip().lower()
    if not present:
        return {"present": False, "connectivity": "unknown", "armed": None, "state": None, "name": None,
                "firmware": None, "local_storage": None}
    status = text(attrs.get("status"), 30)
    if s in UNAVAILABLE:
        connectivity = "unavailable"
    elif status is None:
        connectivity = "unknown"
    else:
        connectivity = "online" if status.lower() == "online" else status.lower()
    armed = None if s in UNAVAILABLE else (True if s in ARMED_STATES else False if s == "disarmed" else None)
    return {"present": True, "connectivity": connectivity, "armed": armed, "state": state, "name": text(attrs.get("name")),
            "firmware": text(attrs.get("version")), "local_storage": flag(attrs.get("local_storage"))}


def key_for(entity_id: str) -> str:
    """A short id for a discovered camera: camera.outside_front_door -> outside_front_door."""
    k = re.sub(r"[^a-z0-9_-]", "_", entity_id.split(".", 1)[-1].lower())
    return k[:32] or "camera"
