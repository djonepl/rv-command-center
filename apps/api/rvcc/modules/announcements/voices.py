"""Voices: who turns an announcement's text into sound, chosen per speaker.

- "piper": Home Assistant's own text-to-speech. Home Assistant makes the audio while playing, so nothing is
  prepared here. It is the default, the voice for critical alerts unless an admin chose
  otherwise (atlas_critical), and the fallback for every other voice.
- Providers in PROVIDERS (today "atlas") generate a clip first. That takes seconds, so it runs in background
  tasks started by the queue worker and never inside the queue's lock: other announcements, and critical alerts
  above all, are sent meanwhile. The queue looks at outcome() on its next pass, checks the announcement again
  and only then plays it.

Clips live in memory only. Their addresses expire within minutes and are never stored or logged.

Later: an intelligence layer (personality, languages, templates) belongs in front of render(). It would turn an
Utterance into another Utterance, inside the same time limit and with the original text still going to Piper on
any failure, so the queue and the providers stay as they are.
"""

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from rvcc.adapters import atlas
from rvcc.config import get_settings

log = logging.getLogger("rvcc.announcements.voices")

PIPER = "piper"
ATLAS = "atlas"

# Why a speaker set to another voice used Piper. The first group is by design; the rest are fallbacks.
BY_DESIGN = {
    "critical": "Atlas is not turned on for critical alerts.",
    "became_critical": "The alert became critical while it waited, so Piper said it at once.",
    "routine_off": "Atlas is not turned on for routine announcements.",
    "disabled": "Atlas is turned off.",
}
FALLBACKS = {
    **atlas.REASONS,
    "paused": "Atlas timed out a moment ago, so it is skipped for a minute.",
    "short_on_time": "The message had waited too long to generate a voice first.",
    "error": "Generating the voice failed unexpectedly.",
}
REASON_TEXT = {**BY_DESIGN, **FALLBACKS}

MAX_CONCURRENT = 2
CRITICAL_SECONDS = 5.0  # the longest a critical alert waits for its clip before Piper says it
PAUSE_SECONDS = 60.0  # after a timeout, so a hanging renderer does not add its full wait to every message
FETCH_MARGIN_SECONDS = 15.0  # a clip must live at least this much longer when it is sent to the speaker


@dataclass(frozen=True)
class Utterance:
    """What should be said. More fields (language, speaker, style) can be added for later providers."""

    text: str


@dataclass(frozen=True)
class Clip:
    url: str
    duration_seconds: float
    cached: bool
    ttl_seconds: float

    def __repr__(self) -> str:  # never the address
        return f"Clip(duration_seconds={self.duration_seconds}, cached={self.cached})"


class VoiceProvider(Protocol):
    def available(self) -> bool: ...
    def supports(self, u: Utterance) -> bool: ...
    def timeout(self) -> float: ...
    async def render(self, u: Utterance) -> Clip: ...  # raises atlas.AtlasError or an exception with .reason


class AtlasVoice:
    def available(self) -> bool:
        return get_settings().atlas_enabled

    def supports(self, u: Utterance) -> bool:
        return atlas.supported(u.text.strip())

    def timeout(self) -> float:
        return get_settings().atlas_timeout_seconds

    async def render(self, u: Utterance) -> Clip:
        c = await atlas.AtlasClient().generate(u.text)
        return Clip(c.url, c.duration_seconds, c.cached, c.ttl_seconds)


PROVIDERS: dict[str, VoiceProvider] = {ATLAS: AtlasVoice()}


@dataclass(frozen=True)
class Outcome:
    clip: Clip | None
    reason: str | None  # a key of FALLBACKS when there is no clip
    ms: int
    done_at: float  # monotonic

    def usable(self) -> bool:
        return self.clip is None or time.monotonic() - self.done_at + FETCH_MARGIN_SECONDS < self.clip.ttl_seconds


@dataclass
class Stats:
    """The last results since the server started (the settings page falls back to the history after a restart)."""

    success_at: datetime | None = None
    ms: int | None = None
    cached: bool | None = None
    failure_at: datetime | None = None
    failure_reason: str | None = None


_tasks: dict[uuid.UUID, asyncio.Task[Outcome]] = {}  # delivery id -> its generation, running or done
_inflight: dict[tuple[str, str, float | None], asyncio.Task[Outcome]] = {}  # the same words for several speakers: one request
_slots = asyncio.Semaphore(MAX_CONCURRENT)
_paused_until: dict[str, float] = {}
stats: dict[str, Stats] = {}


async def render(provider: str, u: Utterance, limit: float | None = None) -> Outcome:
    """Generate one clip within the provider's total time limit, or a shorter one (waiting for a slot included).
    Never raises, except when cancelled."""
    started = time.monotonic()
    p = PROVIDERS[provider]
    clip, reason = None, None
    try:
        async with asyncio.timeout(min(p.timeout(), limit or p.timeout())), _slots:
            clip = await p.render(u)
    except TimeoutError:
        reason = "timeout"
    except atlas.AtlasError as exc:
        reason = exc.reason
    except Exception as exc:  # noqa: BLE001  (the message must still be spoken; no details that could hold a token)
        log.error("%s voice failed unexpectedly: %s", provider, type(exc).__name__)
        reason = "error"
    out = Outcome(clip, reason, round((time.monotonic() - started) * 1000), time.monotonic())
    st = stats.setdefault(provider, Stats())
    if clip is not None:
        st.success_at, st.ms, st.cached = datetime.now(UTC), out.ms, clip.cached
        _paused_until.pop(provider, None)
    else:
        st.failure_at, st.failure_reason = datetime.now(UTC), reason
        if reason == "timeout":
            _paused_until[provider] = time.monotonic() + PAUSE_SECONDS
        log.warning("%s voice not available (%s), using Piper", provider, reason)
    return out


def paused(provider: str) -> bool:
    return _paused_until.get(provider, 0.0) > time.monotonic()


def outcome(delivery_id: uuid.UUID) -> Outcome | None:
    """The finished generation for a delivery, or None (not started, still running, or its clip has expired)."""
    t = _tasks.get(delivery_id)
    if t is None or not t.done():
        return None
    if t.cancelled():
        return Outcome(None, "error", 0, time.monotonic())
    return t.result() if t.result().usable() else None


def rendering(delivery_id: uuid.UUID) -> bool:
    t = _tasks.get(delivery_id)
    return t is not None and not t.done()


def start(delivery_id: uuid.UUID, provider: str, u: Utterance, limit: float | None = None) -> None:
    """Generate in the background, unless this delivery's generation is already running."""
    if rendering(delivery_id):
        return
    key = (provider, u.text, limit)
    task = _inflight.get(key)
    if task is None:
        task = asyncio.create_task(render(provider, u, limit), name=f"voice:{provider}")
        _inflight[key] = task
        task.add_done_callback(lambda t: _inflight.pop(key, None) if _inflight.get(key) is t else None)
    _tasks[delivery_id] = task


def forget(keep: set[uuid.UUID]) -> None:
    """Drop results of deliveries that are no longer waiting (played, cancelled, expired)."""
    for k in [k for k in _tasks if k not in keep]:
        del _tasks[k]


async def wait(delivery_ids: list[uuid.UUID]) -> bool:
    """Wait until these generations are done. False if none was started for them. A quick (cached) one can be done
    before this is called; its message still needs another pass of the queue."""
    tasks = {_tasks[i] for i in delivery_ids if i in _tasks}
    if tasks:
        await asyncio.wait(tasks)
    return bool(tasks)


def _reset() -> None:
    """Tests: forget everything in memory."""
    global _slots
    _tasks.clear()
    _inflight.clear()
    _paused_until.clear()
    stats.clear()
    _slots = asyncio.Semaphore(MAX_CONCURRENT)
