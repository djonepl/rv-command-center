"""Pure helpers for the Sonos module: reading media_player attributes into what the card shows."""

import hashlib
import math
from typing import Any

# Home Assistant MediaPlayerEntityFeature bits (supported_features).
PAUSE, SEEK, VOLUME_SET, VOLUME_MUTE, PREVIOUS_TRACK, NEXT_TRACK = 1, 2, 4, 8, 16, 32
PLAY, SHUFFLE_SET, REPEAT_SET = 16384, 32768, 262144

ACTIVE = ("playing", "paused", "buffering")
REPEAT_MODES = ("off", "all", "one")


def supports(features: Any) -> dict[str, bool]:
    """Which controls the player offers, from supported_features. Unknown features = nothing offered."""
    f = features if isinstance(features, int) and not isinstance(features, bool) else 0
    return {
        "play_pause": bool(f & (PAUSE | PLAY)),
        "next": bool(f & NEXT_TRACK),
        "previous": bool(f & PREVIOUS_TRACK),
        "volume_set": bool(f & VOLUME_SET),
        "volume_mute": bool(f & VOLUME_MUTE),
        "shuffle": bool(f & SHUFFLE_SET),
        "repeat": bool(f & REPEAT_SET),
        "seek": bool(f & SEEK),
    }


def num(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def text(v: Any, n: int = 300) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s[:n] or None


def volume_percent(level: Any) -> int | None:
    """Home Assistant's 0-1 volume_level as a whole percentage 0-100."""
    x = num(level)
    return None if x is None else max(0, min(100, round(x * 100)))


def is_spotify(attrs: dict) -> bool:
    """Spotify is the playback source. Only used for branding, never to tell accounts apart."""
    for key in ("source", "app_name", "media_channel"):
        v = attrs.get(key)
        if isinstance(v, str) and "spotify" in v.lower():
            return True
    cid = attrs.get("media_content_id")
    return isinstance(cid, str) and cid.lower().startswith(("x-sonos-spotify:", "spotify:"))


def artwork_version(entity_id: str, picture: Any) -> str | None:
    """A short id for the current artwork URL: the browser's image address changes when the artwork does.

    The entity_picture itself (it carries Home Assistant's per-entity access token) is never sent to browsers.
    """
    if not isinstance(picture, str) or not picture:
        return None
    return hashlib.sha256(f"{entity_id}|{picture}".encode()).hexdigest()[:16]


def proxy_path(entity_id: str, picture: Any) -> str | None:
    """The Home Assistant path to fetch artwork from, or None. Only Home Assistant's own media player proxy for
    this entity: an absolute URL in entity_picture is fetched through the proxy too, never from the server."""
    if not isinstance(picture, str) or not picture:
        return None
    base = f"/api/media_player_proxy/{entity_id}"
    if picture.startswith(base + "?") or picture == base:
        return picture
    return base
