"""Atlas's voice for a browser: text in, one WAV out.

The renderer takes 300 characters at a time and returns an address on the server's network. Browsers never get that
address or the token: RVCC fetches the clip itself and hands out the sound over its own HTTPS connection.

Announcements come first. A conversation uses one generation at a time, so one of the voice's two slots stays free.
"""

import asyncio
import io
import re
import wave
from collections import OrderedDict

from rvcc.adapters import atlas
from rvcc.modules.announcements import voices
from rvcc.modules.announcements.logic import MAX_TEXT

PIECE = MAX_TEXT - 40  # room for pronunciation respellings
MAX_PIECES = 6
_CACHE_BYTES = 12_000_000
_WAIT_SECONDS = 25.0  # for another person's answer to be generated first

_one = asyncio.Semaphore(1)
_cache: OrderedDict[str, bytes] = OrderedDict()  # for "repeat"


class SpeechError(Exception):
    """No sound. The text says why, for people."""


def split(text: str, size: int = PIECE) -> list[str]:
    """Pieces of whole sentences. Only a sentence that is too long by itself is cut, between words."""
    out: list[str] = []
    for sentence in re.split(r"(?<=[.!?])\s+", " ".join(text.split())):
        while len(sentence) > size:
            cut = max(sentence.rfind(", ", 0, size) + 1, 0) or sentence.rfind(" ", 0, size)
            cut = cut if cut > 0 else size
            out.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()
        if out and len(out[-1]) + 1 + len(sentence) <= size:
            out[-1] += " " + sentence
        elif sentence:
            out.append(sentence)
    return out


def join(clips: list[bytes]) -> bytes:
    if len(clips) == 1:
        return clips[0]
    out = io.BytesIO()
    try:
        with wave.open(out, "wb") as w:
            form = None
            for c in clips:
                with wave.open(io.BytesIO(c)) as r:
                    if form is None:
                        form = r.getparams()[:3]
                        w.setparams(r.getparams())
                    elif r.getparams()[:3] != form:
                        raise SpeechError("Atlas's voice sent sound in different formats.")
                    w.writeframes(r.readframes(r.getnframes()))
    except (wave.Error, EOFError):
        raise SpeechError("Atlas's voice sent unreadable sound.") from None
    return out.getvalue()


async def say(pieces: list[str]) -> bytes:
    """One WAV with all pieces. Raises SpeechError."""
    key = "\n".join(pieces)
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]
    if not voices.PROVIDERS[voices.ATLAS].available():
        raise SpeechError("Atlas's voice is turned off on the server.")
    if voices.paused(voices.ATLAS):
        raise SpeechError("Atlas's voice is not answering right now.")
    try:
        await asyncio.wait_for(_one.acquire(), _WAIT_SECONDS)
    except TimeoutError:
        raise SpeechError("Atlas is speaking to somebody else. Try again in a moment.") from None
    try:
        clips = []
        for p in pieces[:MAX_PIECES]:
            o = await voices.render(voices.ATLAS, voices.Utterance(p))
            if o.clip is None:
                raise SpeechError(voices.REASON_TEXT.get(o.reason or "", "Atlas's voice is not available."))
            try:
                clips.append(await atlas.AtlasClient().fetch(o.clip.url))
            except atlas.AtlasError as exc:
                raise SpeechError(f"The sound could not be fetched: {exc}") from None
        sound = join(clips)
    finally:
        _one.release()
    _cache[key] = sound
    while sum(map(len, _cache.values())) > _CACHE_BYTES:
        _cache.popitem(last=False)
    return sound


def _reset() -> None:
    global _one
    _one = asyncio.Semaphore(1)
    _cache.clear()
