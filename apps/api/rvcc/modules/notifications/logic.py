"""Pure rules: priorities, categories, retry times and what a phone is sent."""

import re
from datetime import datetime

from rvcc.modules.announcements import logic as ann_logic

RANK = {"info": 0, "warning": 1, "urgent": 2, "critical": 3}
LEVELS = (*RANK, "off")
# How a priority is treated by the parts of RVCC that know three severities.
SEVERITY = {"info": "info", "warning": "warning", "urgent": "critical", "critical": "critical"}
PLAIN = ("urgent", "critical")  # always the plain words: no personality, nothing to wait for

# id -> (name, lowest priority sent to phones by default)
CATEGORIES: dict[str, tuple[str, str]] = {
    "water": ("Water meter and tank filling", "info"),
    "tanks": ("Freshwater and holding tanks", "warning"),
    "propane": ("Propane", "warning"),
    "power": ("Shore power, inverter and batteries", "warning"),
    "solar": ("Solar production", "warning"),
    "climate": ("Interior temperature and humidity", "warning"),
    "fridge": ("Refrigerator temperature", "warning"),
    "internet": ("Internet and Wi-Fi", "warning"),
    "maintenance": ("Maintenance reminders", "warning"),
    "checklist": ("Travel checklists", "warning"),
    "sensors": ("Sensor batteries and connections", "warning"),
    "security": ("Leaks, doors, cameras and safety", "warning"),
    "weather": ("Weather warnings", "warning"),
    "awnings": ("Awnings and wind protection", "warning"),
    "pets": ("Pet Mode", "info"),
    "presence": ("Checks after everyone has left", "info"),
    "welcome": ("Welcome home", "warning"),
    "other": ("Everything else", "warning"),
}
# Nothing in RVCC reports these yet. They are listed so that they can be set up when something does.
FUTURE = ("solar", "checklist")

_MODULES = {
    "water": "water", "propane": "propane", "power": "power", "tbb_power": "power", "outlets": "power", "network": "internet",
    "starlink": "internet", "unifi": "internet", "maintenance": "maintenance", "checklist": "checklist", "weather": "weather", "awnings": "awnings",
    "cameras": "security", "homeassistant": "sensors",
}


def categorize(key: str, module: str, title: str = "") -> str:
    """The category of an alert, from its key and module. The title only tells a refrigerator from a room."""
    p = key.split(":")
    if re.search(r"\b(fridge|refrigerator|freezer)\b", title, re.I):
        return "fridge"
    if p[0] == "compass":
        return "tanks" if len(p) > 1 and p[1] == "tank" else "sensors"
    if p[0] == "smart" and len(p) > 1:
        return {"leak": "security", "open": "security", "offline": "sensors", "battery": "sensors"}.get(p[1], "climate")
    if p[0] == "propane" and p[-1] in ("sensor", "battery"):
        return "sensors"
    if p[0] == "cameras" and len(p) > 1 and p[1] == "battery":
        return "sensors"
    if module == "rv_sensors":
        t = title.lower()
        return ("tanks" if "tank" in t or "water" in t and "leak" not in t else "climate" if "°" in t
                else "security" if "leak" in t or "open" in t else "other")
    return _MODULES.get(module, "other")


def passes(level: str, severity: str) -> bool:
    return level != "off" and RANK[severity] >= RANK.get(level, 1)


def quiet(local: datetime, on: bool, start: str, end: str, allow: str, severity: str) -> bool:
    """Is this kept back by quiet hours? allow: the lowest priority that still comes through, or none."""
    if not on or not ann_logic.in_quiet_hours(local, start, end):
        return False
    return allow == "none" or RANK[severity] < RANK[allow]


BACKOFF = {"info": (15, 60, 180, 600), "warning": (10, 30, 60, 180, 600), "urgent": (3, 5, 10, 20, 30, 60), "critical": (3, 5, 10, 20, 30, 60)}


def retry_in(severity: str, attempts: int) -> int:
    """Seconds until the next attempt after `attempts` failed ones."""
    steps = BACKOFF[severity]
    return steps[min(attempts, len(steps)) - 1]


# The companion apps carry out messages such as "command_dnd" instead of showing them.
COMMAND = re.compile(r"^\s*(command|request|clear|delete|remove|update)_\w+\s*$", re.I)


def shorten(text: str, limit: int) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"


def payload(*, platform: str, severity: str, title: str, message: str, tag: str, category: str, url: str | None,
            critical: bool, volume: float) -> dict:
    """The data for notify.mobile_app_*. critical: this phone may be sent critical alerts and they are turned on."""
    plain = severity in PLAIN
    message = shorten(message, 600)
    if COMMAND.match(message):
        message = f"“{message.strip()}”"
    out = {"title": shorten(title, 100) if plain else "Atlas", "message": message}
    data: dict = {"tag": tag, "group": f"rvcc-{category}"}
    loud = severity == "critical" and critical
    if platform == "ios":
        if url:
            data["url"] = url
        push: dict = {"interruption-level": "critical" if loud else "time-sensitive" if plain else "active"}
        if loud:
            push["sound"] = {"name": "default", "critical": 1, "volume": volume}
        data["push"] = push
    elif platform == "android":
        if url:
            data["clickAction"] = url
        if plain:
            data |= {"ttl": 0, "priority": "high"}
        data["channel"] = "alarm_stream" if loud else {"info": "Atlas news", "warning": "Atlas warnings"}.get(severity, "Atlas urgent")
    return {**out, "data": data}


def clear_payload(tag: str) -> dict:
    return {"message": "clear_notification", "data": {"tag": tag}}
