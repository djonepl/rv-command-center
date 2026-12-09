"""Plausible demo values for configured equipment. Used by the power and rv_sensors simulators.

Values drift slowly (a random walk kept in memory), so the dashboard looks alive without jumping.
"""

import math
import random
from datetime import datetime

from .models import Equipment
from .schemas import KIND_UNIT

_state: dict[str, float] = {}


def _walk(key: str, start: float, step: float, lo: float, hi: float) -> float:
    v = _state.get(key, start) + random.uniform(-step, step)
    v = min(hi, max(lo, v))
    _state[key] = v
    return v


def _solar_factor(hour: float) -> float:
    """0 at night, peaking at 1 around 13:00."""
    return max(0.0, math.sin(math.pi * (hour - 7) / 12)) if 7 <= hour <= 19 else 0.0


def value_for(e: Equipment, at: datetime):
    """A demo value for one piece of equipment, in its canonical unit (see KIND_UNIT)."""
    hour = at.hour + at.minute / 60
    cfg = e.config or {}
    match e.kind:
        case "battery":
            return round(_walk(e.id, 78, 0.4, 5, 100), 1)
        case "voltage":
            return round(_walk(e.id, 12.9, 0.05, 11.6, 14.4), 2)
        case "power":
            role = cfg.get("role")
            if role == "solar":
                return round(_solar_factor(hour) * _walk(e.id, 600, 40, 300, 800))
            if role == "shore":
                return round(_walk(e.id, 350, 60, 0, 1800))
            return round(_walk(e.id, 420, 80, 50, 2500))
        case "tank":
            start = {"fresh": 70, "gray": 35, "black": 25, "propane": 60}.get(cfg.get("tank_type"), 50)
            return round(_walk(e.id, start, 0.6, 0, 100))
        case "temperature":
            place = str(cfg.get("place") or e.name).lower()
            if "fridge" in place or "refrig" in place:
                return round(_walk(e.id, 3.2, 0.2, 1, 6), 1)
            if "freez" in place:
                return round(_walk(e.id, -17, 0.3, -22, -12), 1)
            if "out" in place:
                return round(12 + 8 * math.sin(math.pi * (hour - 9) / 12) + random.uniform(-0.3, 0.3), 1)
            return round(_walk(e.id, 21.5, 0.15, 17, 26), 1)
        case "humidity":
            return round(_walk(e.id, 45, 0.8, 25, 75))
        case "leak":
            return random.random() < 0.002  # very rarely, so alerts can be seen in demo mode
        case "door":
            return random.random() < 0.05
        case "status":
            return "Inverting" if _solar_factor(hour) == 0 else "Charging"
    return None


def unit_for(e: Equipment) -> str | None:
    return KIND_UNIT.get(e.kind)
