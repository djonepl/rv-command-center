"""Pure announcement logic: which destinations want an alert, quiet hours, templates, priorities, URLs.

No database and no Home Assistant here, so every rule is easy to test on its own.
"""

import re
from datetime import datetime, time, timedelta
from urllib.parse import quote, unquote

SEVERITY_RANK = {"info": 0, "warning": 1, "critical": 2}

# Higher plays first. A test or a fresh critical alert jumps ahead of everything else in the queue.
PRIORITY = {"test": 50, "critical": 40, "repeat": 35, "warning": 30, "manual": 25, "info": 20, "recovery": 10}

MAX_TEXT = 300  # characters spoken; longer messages are cut at a word boundary
_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
TTS_ENTITY = re.compile(r"^tts\.[a-z0-9_]+$")
MEDIA_PLAYER = re.compile(r"^media_player\.[a-z0-9_]+$")
LANGUAGE = re.compile(r"^[A-Za-z]{2,3}([_-][A-Za-z0-9]{2,8})?$")
# What a TTS media-source URL built by build_media_id() can look like, and nothing else.
MEDIA_ID = re.compile(r"^media-source://tts/(tts\.[a-z0-9_]+)\?message=([A-Za-z0-9%._~-]+)(&language=[A-Za-z0-9_-]{2,12})?$")
PLACEHOLDERS = ("title", "detail", "severity", "module", "entity", "destination", "message")


def priority(kind: str, severity: str) -> int:
    """Queue priority of an announcement: tests, then critical, repeats, warning, manual, info, recoveries."""
    if kind in ("test", "repeat", "recovery", "manual"):
        return PRIORITY[kind]
    return PRIORITY.get(severity, PRIORITY["info"])


def clean_text(text: str) -> str:
    """Speakable text: no control characters, single spaces, no empty sentences, at most MAX_TEXT characters."""
    t = _CONTROL.sub(" ", text or "")
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"([.!?])(\s*[.!?:,;])+", r"\1", t)  # "Title. ." when the detail is empty
    t = re.sub(r"\s+([.!?,;:])", r"\1", t)
    t = t.strip(" ,;:")
    if len(t) > MAX_TEXT:
        t = t[:MAX_TEXT].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"
    return t


def render(template: str, values: dict[str, str | None]) -> str:
    """Fill {title}, {detail}... in a template. Unknown placeholders become empty; nothing else is evaluated."""
    def sub(m: re.Match) -> str:
        v = values.get(m.group(1))
        return "" if v is None else str(v)

    return clean_text(_PLACEHOLDER.sub(sub, template or ""))


def check_template(template: str) -> str:
    unknown = sorted({m.group(1) for m in _PLACEHOLDER.finditer(template)} - set(PLACEHOLDERS))
    if unknown:
        raise ValueError(f"Unknown placeholder {', '.join('{' + u + '}' for u in unknown)}. "
                         f"Use {', '.join('{' + p + '}' for p in PLACEHOLDERS)}.")
    return template


def parse_hhmm(v: str) -> time:
    h, m = v.split(":")
    return time(int(h), int(m))


def in_quiet_hours(local: datetime, start: str, end: str) -> bool:
    """True when the local time is inside [start, end). Works across midnight (22:00–07:00).
    start == end means no quiet hours."""
    s, e, t = parse_hhmm(start), parse_hhmm(end), local.time().replace(second=0, microsecond=0)
    if s == e:
        return False
    if s < e:
        return s <= t < e
    return t >= s or t < e


def quiet_blocks(local: datetime, quiet_hours: bool, start: str, end: str, allow: str, severity: str, kind: str) -> bool:
    """During quiet hours only critical alerts (and their repeats) play when allow == "critical"; nothing when "none".
    Tests and manual announcements are asked for by a person on the spot and always play."""
    if not quiet_hours or kind in ("test", "manual") or not in_quiet_hours(local, start, end):
        return False
    if allow == "critical" and severity == "critical" and kind in ("alert", "repeat"):
        return False
    return True


def wants(severities: list[str], modules: list[str], severity: str, module: str) -> bool:
    """A destination's alert filter: listed severities, and listed modules (empty = every module)."""
    return severity in severities and (not modules or module in modules)


def build_media_id(tts_entity: str, text: str, language: str | None = None) -> str:
    """media-source://tts/<tts entity>?message=<text, fully URL-encoded>[&language=xx]."""
    if not TTS_ENTITY.match(tts_entity):
        raise ValueError(f"{tts_entity!r} is not a tts entity.")
    url = f"media-source://tts/{tts_entity}?message={quote(text, safe='')}"
    if language:
        if not LANGUAGE.match(language):
            raise ValueError(f"{language!r} is not a language code.")
        url += f"&language={language}"
    return url


def parse_media_id(media_id: str) -> tuple[str, str] | None:
    """(tts entity, decoded message) if the id is a TTS media-source URL of the allowed shape, else None."""
    m = MEDIA_ID.match(media_id or "")
    if not m:
        return None
    return m.group(1), unquote(m.group(2))


def speaking_seconds(text: str, seconds_per_word: float, gap_seconds: float) -> float:
    """How long to keep the speaker reserved after Home Assistant accepted a message (it does not say when it ends)."""
    words = max(1, len(text.split()))
    return round(2.0 + words * seconds_per_word + gap_seconds, 1)


def cooldown_active(last_at: datetime | None, now: datetime, minutes: int) -> bool:
    return bool(minutes) and last_at is not None and now - last_at < timedelta(minutes=minutes)


def repeat_due(last_at: datetime | None, now: datetime, every_minutes: int, repeats: int, max_repeats: int) -> bool:
    return last_at is not None and repeats < max_repeats and now - last_at >= timedelta(minutes=every_minutes)
