"""Checking and filling templates. Pure: the same rules for built-in, hand-written and generated ones."""

import re
from dataclasses import dataclass
from typing import Protocol

from rvcc.modules.announcements.logic import MAX_TEXT, clean_text

from . import words
from .events import EventSpec

PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
MAX_TEMPLATE = 240  # leaves room for the values within the 300 characters a voice takes
TRAITS = ("humor", "curiosity", "enthusiasm")
CATCHPHRASES = ("amaze", "good, good", "bad, bad", "question?", "fascinating", "no hands", "glowing rectangles", "i counted")
PLAIN = 15  # intensity up to which a template counts as plain
# Words that would wake another voice assistant in the room.
_WAKE = re.compile(r"\b(alexa|hey google|ok google|okay google|siri|hey sonos|cortana|bixby)\b", re.I)


class Line(Protocol):
    text: str
    intensity: int
    traits: list[str]
    conditions: list[str]


def used(text: str) -> list[str]:
    return list(dict.fromkeys(PLACEHOLDER.findall(text)))


def problems(spec: EventSpec, text: str, *, generated: bool = False, names: tuple[str, ...] = ()) -> list[str]:
    """Why a text can't be a template for this event (empty = fine). Generated texts get stricter checks."""
    out: list[str] = []
    text = text.strip()
    if not text:
        return ["The text is empty."]
    if len(text) > MAX_TEMPLATE:
        out.append(f"Too long: {len(text)} characters, at most {MAX_TEMPLATE}.")
    if not text.isprintable():
        out.append("It contains line breaks or other characters that cannot be spoken.")
    unknown = [p for p in used(text) if p not in spec.allowed()]
    if unknown:
        out.append(f"Unknown placeholder {', '.join('{' + u + '}' for u in unknown)}. This event has "
                   f"{', '.join('{' + p + '}' for p in spec.allowed())}.")
    if re.search(r"[{}]", PLACEHOLDER.sub("", text)):
        out.append("A { or } does not belong to a placeholder.")
    missing = [p for p in spec.required if p not in used(text)]
    if missing:
        out.append(f"It must contain {', '.join('{' + m + '}' for m in missing)}, so everybody knows what it is about.")
    if not out and len(fill(text, spec.samples())) > MAX_TEXT:
        out.append(f"With its values filled in it is longer than {MAX_TEXT} characters.")
    if _WAKE.search(text):
        out.append("It could wake another voice assistant.")
    if generated:
        rest = PLACEHOLDER.sub("", text)
        if re.search(r"[\d%°]", rest):
            out.append("It states a number of its own.")
        if re.search(r"https?:|www\.|[<>\[\]|\\`#*_@]|[^\x20-\x7e’‘“”–—…]", rest):
            out.append("It contains characters or an address that don't belong in speech.")
        if any(re.search(rf"\b{re.escape(n)}\b", rest, re.I) for n in names if n):
            out.append("It contains a family member's name.")
    return out


def fill(text: str, values: dict[str, str]) -> str:
    """The finished sentence. Only {placeholders} are replaced; nothing is evaluated."""
    return words.sentence_case(clean_text(PLACEHOLDER.sub(lambda m: values.get(m[1], ""), text)))


@dataclass(frozen=True)
class Style:
    """The personality settings, as the engine uses them."""

    intensity: int = 75
    humor: str = "moderate"
    curiosity: str = "high"
    enthusiasm: str = "high"
    humans: bool = True
    avoid_repetition: bool = True


LEVEL = {"off": 0.0, "low": 0.4, "moderate": 1.0, "high": 1.6}


def cap(style: Style, severity: str, repeats: int, soon_after_another: bool) -> int:
    """The most character an announcement may have: all of it for news and recoveries, less for warnings, and
    less each time a warning has to be repeated."""
    top = style.intensity
    if severity not in ("info", "recovery"):
        top = round(top * 0.85)
        if repeats == 1:
            top = min(top, 40)
        elif repeats >= 2:
            top = min(top, PLAIN)
    if soon_after_another:
        top -= 20
    return max(PLAIN, top)


def usable(t: Line, style: Style, top: int, values: dict[str, str], flags: set[str]) -> bool:
    if t.intensity > top or not set(t.conditions or []) <= flags:
        return False
    if any(LEVEL[getattr(style, trait)] == 0 for trait in t.traits or []):
        return False
    if not style.humans and re.search(r"\bhumans?\b", t.text, re.I):
        return False
    return all(p in values for p in used(t.text))


def weight(t: Line, style: Style, top: int, recent_texts: list[str]) -> float:
    w = 0.25 + (t.intensity / max(top, 1)) ** 2  # near the allowed character is likelier than plain
    for trait in t.traits or []:
        w *= LEVEL[getattr(style, trait)]
    if t.conditions:
        w *= 3  # made for exactly this situation
    if style.avoid_repetition:
        low = t.text.lower()
        heard = " ".join(recent_texts).lower()
        if any(c in low and c in heard for c in CATCHPHRASES):
            w *= 0.15
    return w
