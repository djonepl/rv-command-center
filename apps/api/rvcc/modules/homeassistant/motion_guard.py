"""Heavy equipment RVCC must never move: slide-outs, leveling, landing gear, stabilizers, hydraulics, and awning motors.

call_service() asks here before anything is sent to Home Assistant, whoever asked for it: a button in the app, an alert
rule, an automation, a scene or Atlas. There is no setting for it and no way around it. Reading these entities stays allowed.

An entity is recognised by its id and by the name Home Assistant shows for it. Lights that carry such a word ("Slide
Ceiling Light", "Awning Light") are lights and stay usable.

What this cannot see is what a Home Assistant script does inside. A script whose own name says it is about this equipment
is refused; docs/AWNINGS.md says not to put any such movement into a script RVCC may start.
"""

import re

# Phase 2 will need a separate approval and its own narrow path for the two awnings (see docs/AWNINGS.md). Until then: nothing.
_HEAVY = re.compile(
    r"\bslide ?(outs?|ins?)?\b|\bslides\b|\bslideouts?\b|\b(auto ?)?level(l?ing|l?ers?)\b|\bauto ?level\b|\blanding ?(gear|legs?)\b"
    r"|\bstabili[sz](er|ers|ing)\b|\bhydraulics?\b|\bjacks?\b|\bh ?bridge\b|\bonecontrol\b.*\b(hold|cover)\b")
_AWNING = re.compile(r"\bawnings?\b")
_LIGHT = re.compile(r"\b(lights?|lamps?|leds?)\b")
_LIGHT_LAST = re.compile(r"\b(lights?|lamps?|leds?)( \d+)?$")
_ENTITY = re.compile(r"^[a-z_]+\.[a-z0-9_]+$")

REFUSED = ("RV Central never moves slide-outs, leveling, landing gear, stabilizers or awnings. "
           "Use the factory controls and watch the equipment.")


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower()).split())


def _heavy(text: str) -> bool:
    t = _plain(text)
    if _HEAVY.search(t):
        return not _LIGHT_LAST.search(t)
    return bool(_AWNING.search(t)) and not _LIGHT.search(t)


_CANNOT_MOVE = ("todo", "camera", "media_player")  # a speaker under the awning is a speaker


def is_heavy(entity_id: str, name: str | None = None) -> bool:
    """Is this equipment RVCC may not move? Every cover is: covers are motors."""
    domain, _, rest = entity_id.partition(".")
    if domain in _CANNOT_MOVE:
        return False
    return domain in ("cover", "valve") or _heavy(rest) or bool(name and _heavy(name))


def named_entities(value) -> list[str]:
    """Every entity id anywhere inside a value, such as a script's variables."""
    if isinstance(value, str):
        return [value] if _ENTITY.match(value) else []
    if isinstance(value, dict):
        return [e for v in value.values() for e in named_entities(v)]
    if isinstance(value, list | tuple | set):
        return [e for v in value for e in named_entities(v)]
    return []


def targets(data: dict) -> list[str]:
    ids = data.get("entity_id")
    ids = [ids] if isinstance(ids, str) else [e for e in ids or [] if isinstance(e, str)]
    return [*ids, *named_entities(data.get("variables"))]
