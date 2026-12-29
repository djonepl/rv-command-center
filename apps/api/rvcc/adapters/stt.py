"""Client for atlas-stt, our own offline speech recognition service (docs/ATLAS.md).

It turns one recording into text. The address and the token come from the server's configuration, never from a
browser. Recordings and transcripts are never logged or stored here, and errors carry a reason and a fixed sentence.
"""

import json
from dataclasses import dataclass

import httpx

from rvcc.config import Settings, get_settings

from . import AdapterError
from .atlas import _number, _origin, _read_token

LANGUAGES = ("en", "pl")
MAX_AUDIO_BYTES = 5_000_000  # 30 seconds from a phone are under 1 MB
MAX_TEXT = 1000
MAX_BODY_BYTES = 64_000
CONNECT_TIMEOUT = 3.0
TIMEOUT = 70.0  # the service itself gives up after 60
HEALTH_TIMEOUT = 3.0

REASONS = {
    "not_configured": "Speech recognition is not set up on the server.",
    "offline": "The speech recognition service can't be reached.",
    "not_ready": "Speech recognition is still starting. Try again in a minute.",
    "unauthorized": "The speech recognition service rejected the server's token.",
    "busy": "Atlas is listening to somebody else. Try again in a moment.",
    "timeout": "Recognizing the speech took too long.",
    "too_long": "That recording is too long.",
    "bad_audio": "That recording can't be read. Please try again.",
    "invalid_response": "The speech recognition service sent an unreadable answer.",
    "server_error": "The speech recognition service reported an error.",
}
_BY_CODE = {"too_large": "too_long", "too_long": "too_long", "unsupported_format": "bad_audio", "invalid_audio": "bad_audio",
            "empty_body": "bad_audio", "busy": "busy", "not_ready": "not_ready", "timeout": "timeout", "upload_timeout": "timeout",
            "unauthorized": "unauthorized"}
_BY_STATUS = {401: "unauthorized", 403: "unauthorized", 408: "timeout", 413: "too_long", 415: "bad_audio", 422: "bad_audio",
              429: "busy", 503: "not_ready", 504: "timeout"}


class STTError(AdapterError):
    def __init__(self, reason: str) -> None:
        super().__init__(REASONS[reason])
        self.reason = reason


@dataclass(frozen=True)
class Transcript:
    text: str
    language: str | None  # None: nothing was said, or it is not one of LANGUAGES
    duration_seconds: float
    processing_seconds: float

    def __repr__(self) -> str:  # never the words
        return f"Transcript(language={self.language}, duration_seconds={self.duration_seconds})"


def configured(s: Settings | None = None) -> bool:
    s = s or get_settings()
    return _origin(s.atlas_stt_url) is not None and _read_token(s.atlas_stt_token_file) is not None


class STTClient:
    def __init__(self, settings: Settings | None = None, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.s = settings or get_settings()
        self._transport = transport

    def _http(self, timeout: float) -> httpx.AsyncClient:
        # trust_env off: the token and the recording must never travel through a proxy set in the environment.
        return httpx.AsyncClient(transport=self._transport, follow_redirects=False, trust_env=False,
                                 timeout=httpx.Timeout(timeout, connect=CONNECT_TIMEOUT))

    async def transcribe(self, audio: bytes, language: str = "auto") -> Transcript:
        """One recording, once. Raises STTError."""
        api, token = _origin(self.s.atlas_stt_url), _read_token(self.s.atlas_stt_token_file)
        if api is None or token is None:
            raise STTError("not_configured")
        try:
            async with self._http(TIMEOUT) as http:
                r = await http.post(f"{api}/v1/transcribe", params={"language": language}, content=audio,
                                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/octet-stream"})
        except httpx.ConnectTimeout:
            raise STTError("offline") from None
        except httpx.TimeoutException:
            raise STTError("timeout") from None
        except httpx.HTTPError:
            raise STTError("offline") from None
        data = _json(r)
        if r.status_code != 200:
            code = data.get("error")
            raise STTError(_BY_CODE.get(code if isinstance(code, str) else "") or _BY_STATUS.get(r.status_code)
                           or ("server_error" if r.status_code >= 500 else "invalid_response"))
        text, lang = data.get("text"), data.get("language")
        duration, took = _number(data.get("duration_seconds")), _number(data.get("processing_seconds"))
        if not isinstance(text, str) or duration is None or took is None:
            raise STTError("invalid_response")
        text = " ".join("".join(c if c.isprintable() else " " for c in text).split())[:MAX_TEXT]
        return Transcript(text, lang if lang in LANGUAGES else None, max(0.0, duration), max(0.0, took))

    async def health(self) -> dict:
        """What the service says about itself, only the fields we know. Raises STTError when it can't be asked."""
        api = _origin(self.s.atlas_stt_url)
        if api is None:
            raise STTError("not_configured")
        try:
            async with self._http(HEALTH_TIMEOUT) as http:
                r = await http.get(f"{api}/health")
        except httpx.HTTPError:
            raise STTError("offline") from None
        data = _json(r)
        words = {k: data[k][:80] if isinstance(data.get(k), str) else None for k in ("status", "version", "model", "compute_type")}
        numbers = {k: _number(data.get(k)) for k in ("cpu_threads", "requests", "active", "waiting", "last_duration_seconds",
                                                     "last_processing_seconds", "average_processing_seconds", "memory_mb",
                                                     "peak_memory_mb")}
        langs = data.get("languages") if isinstance(data.get("languages"), list) else []
        return {**words, **numbers, "ready": r.status_code == 200 and words["status"] == "ready",
                "languages": [x for x in langs if x in LANGUAGES]}


def _json(r: httpx.Response) -> dict:
    try:
        data = json.loads(r.content) if len(r.content) <= MAX_BODY_BYTES else None
    except (ValueError, RecursionError):
        data = None
    return data if isinstance(data, dict) else {}
