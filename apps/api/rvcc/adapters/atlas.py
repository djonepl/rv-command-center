"""Client for the Atlas renderer: our own offline text-to-speech service (docs/ATLAS.md).

Atlas only turns text into a WAV clip and serves it for a short time. It never plays anything: Home
Assistant does that, through the announcement call the Announcements module already uses.

Everything about the server comes from environment variables (RVCC_ATLAS_*), never from a browser. The
bearer token is read from a file for each request, so a replaced token works without a restart. The token
and the clip addresses are never put in an error message or a log line: AtlasError carries a reason code
and a fixed sentence only.
"""

import asyncio
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from rvcc.config import Settings, get_settings

from . import AdapterError

MAX_CHARS = 300
CLIP_PATH = re.compile(r"/clips/[0-9a-f]{48}\.wav")
MIN_TTL_SECONDS = 30.0  # a shorter-lived clip might be gone before the speaker fetches it
MAX_DURATION_SECONDS = 60.0  # the speaker is reserved this long; 300 characters take about half of it
MAX_BODY_BYTES = 4096
MAX_CLIP_BYTES = 12_000_000  # a minute of 48 kHz stereo; Atlas's own clips are far smaller
CONNECT_TIMEOUT = 3.0
HEALTH_TIMEOUT = 3.0

# Why Atlas could not speak a message. Stored in the announcement history and shown to people.
REASONS = {
    "not_configured": "Atlas is not set up on the server (address or token file).",
    "unsupported_text": "Atlas cannot speak this message (300 printable characters at most).",
    "offline": "The Atlas renderer could not be reached.",
    "timeout": "Atlas took too long to generate the voice.",
    "unauthorized": "Atlas rejected the access token.",
    "busy": "The Atlas renderer is busy.",
    "not_ready": "The Atlas renderer is running but not ready.",
    "invalid_response": "Atlas sent an answer RV Central does not accept.",
    "invalid_path": "Atlas sent an audio path RV Central does not accept.",
    "server_error": "The Atlas renderer reported an error.",
}


class AtlasError(AdapterError):
    def __init__(self, reason: str) -> None:
        super().__init__(REASONS[reason])
        self.reason = reason


@dataclass(frozen=True)
class AtlasClip:
    url: str  # works for ttl_seconds for anyone on the LAN: never store or log it
    duration_seconds: float
    cached: bool
    ttl_seconds: float

    def __repr__(self) -> str:
        return f"AtlasClip(duration_seconds={self.duration_seconds}, cached={self.cached})"


def _origin(value: str) -> str | None:
    """scheme://host[:port] when that is all the address holds, else None."""
    try:
        u = urlsplit((value or "").strip().rstrip("/"))
        port = u.port
    except ValueError:
        return None
    if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password or u.path or u.query or u.fragment:
        return None
    if not re.fullmatch(r"[A-Za-z0-9.-]+", u.hostname):
        return None
    return f"{u.scheme}://{u.hostname}" + (f":{port}" if port else "")


def _read_token(path: str) -> str | None:
    try:
        raw = Path(path).read_bytes()[:4097]
    except (OSError, ValueError):
        return None
    try:
        token = raw.decode("ascii").strip()
    except UnicodeDecodeError:
        return None
    return token if re.fullmatch(r"[\x21-\x7e]{1,4096}", token) else None


def configuration_problem(s: Settings | None = None) -> str | None:
    """What an admin has to fix on the server, in words, or None."""
    s = s or get_settings()
    if not s.atlas_enabled:
        return "Atlas is turned off on the server (RVCC_ATLAS_ENABLED)."
    if _origin(s.atlas_api_url) is None:
        return "RVCC_ATLAS_API_URL is not a plain address such as http://atlas-renderer:8766."
    if _origin(s.atlas_media_url) is None:
        return "RVCC_ATLAS_MEDIA_URL is not a plain address such as http://10.100.0.11:8098."
    if _read_token(s.atlas_token_file) is None:
        return "The Atlas token file is missing, empty or not readable by RV Central (RVCC_ATLAS_TOKEN_FILE)."
    return None


def is_clip_url(url: str) -> bool:
    """True only for <configured media address>/clips/<48 hex digits>.wav, and only while Atlas is turned on."""
    s = get_settings()
    origin = _origin(s.atlas_media_url) if s.atlas_enabled else None
    return bool(origin and isinstance(url, str) and url.startswith(origin) and CLIP_PATH.fullmatch(url[len(origin):]))


def supported(text: str) -> bool:
    return 1 <= len(text) <= MAX_CHARS and text.isprintable()


def _number(v: object) -> float | None:
    if isinstance(v, bool) or not isinstance(v, int | float):
        return None
    try:
        f = float(v)
    except OverflowError:
        return None
    return f if math.isfinite(f) else None


def parse_clip(body: bytes, media_origin: str) -> AtlasClip:
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        raise AtlasError("invalid_response") from None
    if not isinstance(data, dict):
        raise AtlasError("invalid_response")
    path = data.get("path")
    if not isinstance(path, str) or not CLIP_PATH.fullmatch(path):
        raise AtlasError("invalid_path")
    duration, ttl, cached = _number(data.get("duration_seconds")), _number(data.get("ttl_seconds")), data.get("cached")
    if duration is None or not 0 < duration <= MAX_DURATION_SECONDS or ttl is None or ttl < MIN_TTL_SECONDS \
            or not isinstance(cached, bool):
        raise AtlasError("invalid_response")
    return AtlasClip(media_origin + path, duration, cached, ttl)


def _check_status(status: int) -> None:
    if status == 200:
        return
    if status in (401, 403):
        raise AtlasError("unauthorized")
    if status in (429, 503):
        raise AtlasError("busy")
    if status in (400, 413, 422):
        raise AtlasError("unsupported_text")
    raise AtlasError("server_error" if status >= 500 else "invalid_response")  # includes redirects: never followed


class AtlasClient:
    def __init__(self, settings: Settings | None = None, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.s = settings or get_settings()
        self._transport = transport

    def _http(self) -> httpx.AsyncClient:
        # trust_env off: the token must never travel through a proxy set in the environment.
        return httpx.AsyncClient(transport=self._transport, follow_redirects=False, trust_env=False,
                                 timeout=httpx.Timeout(self.s.atlas_timeout_seconds, connect=CONNECT_TIMEOUT))

    async def generate(self, text: str) -> AtlasClip:
        """One clip for one message. Raises AtlasError; never retried (the caller falls back to Piper).

        The caller bounds the total time; the timeouts here only bound each network step."""
        text = text.strip()
        if not supported(text):
            raise AtlasError("unsupported_text")
        api, media = _origin(self.s.atlas_api_url), _origin(self.s.atlas_media_url)
        token = _read_token(self.s.atlas_token_file) if self.s.atlas_enabled else None
        if api is None or media is None or token is None:
            raise AtlasError("not_configured")
        body = b""
        try:
            async with self._http() as http, http.stream(
                    "POST", f"{api}/v1/audio", json={"text": text},
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/json"}) as r:
                _check_status(r.status_code)
                async for chunk in r.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_BODY_BYTES:
                        raise AtlasError("invalid_response")
        except httpx.ConnectTimeout:
            raise AtlasError("offline") from None
        except httpx.TimeoutException:
            raise AtlasError("timeout") from None
        except httpx.DecodingError:
            raise AtlasError("invalid_response") from None
        except httpx.HTTPError:
            raise AtlasError("offline") from None
        return parse_clip(body, media)

    async def fetch(self, url: str) -> bytes:
        """The sound of a clip this client generated, for playing in a browser. Raises AtlasError.

        Only a clip address is accepted, and only its path is used: the server comes from the configuration."""
        if not is_clip_url(url):
            raise AtlasError("invalid_path")
        base = _origin(self.s.atlas_clip_url or self.s.atlas_media_url)
        if base is None:
            raise AtlasError("not_configured")
        body = bytearray()
        try:
            async with self._http() as http, http.stream("GET", base + urlsplit(url).path) as r:
                _check_status(r.status_code)
                async for chunk in r.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_CLIP_BYTES:
                        raise AtlasError("invalid_response")
        except httpx.TimeoutException:
            raise AtlasError("timeout") from None
        except httpx.HTTPError:
            raise AtlasError("offline") from None
        if body[:4] != b"RIFF" or body[8:12] != b"WAVE":
            raise AtlasError("invalid_response")
        return bytes(body)

    async def health(self) -> None:
        """GET /health. Returns when the renderer says it is ready, else raises AtlasError. Sends no token."""
        api = _origin(self.s.atlas_api_url)
        if not self.s.atlas_enabled or api is None:
            raise AtlasError("not_configured")
        try:
            async with asyncio.timeout(HEALTH_TIMEOUT), self._http() as http, http.stream("GET", f"{api}/health") as r:
                if r.status_code != 200:
                    raise AtlasError("not_ready")
        except (TimeoutError, httpx.HTTPError):
            raise AtlasError("offline") from None
