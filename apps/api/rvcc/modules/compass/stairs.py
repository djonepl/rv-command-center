"""Lights that Home Assistant dims by its own schedule: the stair lights, and any later light set up the same way.

Such a light is one entry in the lighting registry with three extra settings (DeviceConfig):
- steps: its parts, each its own light in Home Assistant (top, middle, bottom).
- max_brightness_pct: the most RV Central may ever ask for.
- override_timer: the Home Assistant timer that keeps the schedule away while it runs. RV Central starts it before
  every change it makes, and cancels it to hand the light back.

The schedule itself lives in Home Assistant only. Nothing here knows when it is dark.
"""

from datetime import datetime, timedelta

from .state import Cached

MASTER = "light.stair_lights"
# The parts, seeded from Luke's stair lighting package (2026-12-31). The order is the way they are shown: top first.
STAIR_LIGHTS = {
    "key": "stair_lights", "kind": "dimmable_light", "entity": MASTER, "name": "Stair Lights", "room": "Stairs", "source": "ha",
    "integration": "Home Assistant", "icon": "stairs", "max_brightness_pct": 50, "override_timer": "timer.stair_manual", "override_minutes": 60,
    "steps": [
        {"key": "top", "name": "Top", "entity_id": "light.basement_led_controller_light_3"},
        {"key": "middle", "name": "Middle", "entity_id": "light.basement_led_controller_light_2"},
        {"key": "bottom", "name": "Bottom", "entity_id": "light.basement_led_controller_light_1"},
    ],
}
# Never brighter than this, whatever the settings say and however the light was added (Luke's rule).
BRIGHTNESS_LIMITS: dict[str, int] = dict.fromkeys([MASTER, *(s["entity_id"] for s in STAIR_LIGHTS["steps"])], 50)


def limited(pct: float | None, last: float | None, limit: int | None) -> int | None:
    """The brightness to send with "on". A limited light always gets one: without it, Home Assistant would bring back
    the brightness it had before, which may be above the limit."""
    if limit is None:
        return None if pct is None else round(pct)
    want = pct if pct is not None else last or limit
    return max(1, min(limit, round(want)))


def duration(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}:00"


def _seconds(text) -> int | None:
    """Home Assistant writes the rest of a paused timer as H:MM:SS."""
    try:
        h, m, s = (int(x) for x in str(text).split(":"))
    except ValueError:
        return None
    return h * 3600 + m * 60 + s


def schedule_view(c: Cached, entity_id: str, minutes: int, now: datetime, connected: bool) -> dict:
    """Is the schedule in charge ("automatic"), or kept away by the timer ("override"), and for how long?"""
    state = (c.state or "").lower() if c.available and connected else None
    ends_at, left = None, None
    if state == "active":
        try:
            ends_at = datetime.fromisoformat(str(c.attributes.get("finishes_at")))
        except ValueError:
            pass
        if ends_at is not None and ends_at.tzinfo is None:
            ends_at = None
        left = max(0, round((ends_at - now) / timedelta(seconds=1))) if ends_at else None
    elif state == "paused":
        left = _seconds(c.attributes.get("remaining"))
    return {"mode": {"idle": "automatic", "active": "override", "paused": "override"}.get(state or "", "unknown"),
            "paused": state == "paused", "ends_at": ends_at, "remaining_seconds": left, "minutes": minutes,
            "timer_entity": entity_id, "available": c.available}


def merge(settings: dict) -> dict:
    """Stored settings with the stair lights as one light (migration 0044). Entries somebody already made for the same
    Home Assistant lights are not doubled: one for the group keeps its short id, name, room and place, and those for
    single steps give way to the steps of the one entry."""
    devices = settings.get("devices")
    if not isinstance(devices, list):
        return settings  # still on the built-in list, which has the stair lights
    parts = {s["entity_id"] for s in STAIR_LIGHTS["steps"]}
    gone = {d.get("key") for d in devices if isinstance(d, dict) and d.get("entity_id") in parts}
    keep = [d for d in devices if not (isinstance(d, dict) and d.get("entity_id") in parts)]
    seed = {k: v for k, v in STAIR_LIGHTS.items() if k != "entity"} | {"entity_id": MASTER}
    own = next((d for d in keep if isinstance(d, dict) and d.get("entity_id") == MASTER), None)
    if own is not None:
        own.update({k: seed[k] for k in ("kind", "icon", "steps", "max_brightness_pct", "override_timer", "override_minutes")})
    else:
        keys = {d.get("key") for d in keep if isinstance(d, dict)}
        orders = [d.get("order", 0) for d in keep if isinstance(d, dict) and str(d.get("kind")).endswith("_light")]
        keep.append(seed | {"key": seed["key"] if seed["key"] not in keys else "stair_lights_2", "order": max(orders, default=80) + 5})
    out = settings | {"devices": keep}
    if gone and isinstance(settings.get("scenes"), list):
        out["scenes"] = [sc | {"actions": [a for a in sc.get("actions") or [] if a.get("device") not in gone]} for sc in settings["scenes"]]
    return out
