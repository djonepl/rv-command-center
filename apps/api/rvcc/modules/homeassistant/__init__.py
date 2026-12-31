"""Home Assistant: the hardware abstraction layer.

Live updates: a WebSocket subscription to state_changed (setting `websocket`, on by default)
feeds the cache within about a second of a change, including physical wall switches. While it is
connected the fast watch below is skipped; the full poll keeps running as a safety net, and both
take over again whenever the WebSocket is down.

Commands: call_service() / call_service_response() are the only way anything is sent to Home
Assistant. They only pass services listed in SERVICES (lights, switches, starting a Home Assistant
script, shopping-list todo items, asking a Blink camera for a snapshot, playing a spoken
announcement on a media player, the Sonos card's playback controls, and notifications to phones), and only after the
calling module has validated the request against its own settings, and never for slide-outs, leveling, landing gear,
stabilizers or awnings (motion_guard.py) (compass for lights and their override timer, alerts for
admin-made alert actions, shopping for its lists, cameras for its cameras). Everything else stays
read-only. camera_image() reads a camera's image through Home Assistant's camera proxy.

A second, fast job (every fast_poll_seconds, 5 s by default) reads only the entities that
consumer modules watch (cache.watch), one GET /api/states/<id> each, so live screens such as
the TBB solar charger update every few seconds without pulling every entity each time.

One background job reads every entity state from Home Assistant's REST API (GET /api/states)
on a schedule and keeps them in a server-side cache (table ha_entities). Browsers never talk
to Home Assistant: modules such as propane read the cache and are called back when it changes
(cache.on_update). A WebSocket subscription to state_changed events can later feed the same
cache through cache.apply_states(..., full=False) without changing any consumer.

The long-lived access token is a secret setting: stored apart from other settings, never
returned by the API, never logged and never put in an error message.
"""

import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Callable
from datetime import timedelta
from functools import partial

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, SecretStr, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters import AdapterError, atlas
from rvcc.adapters.homeassistant import HAClient, parse_history
from rvcc.core.contract import (
    AlertCondition,
    JobContext,
    JobSpec,
    ModuleManifest,
    TestResult,
)
from rvcc.core.deps import current_user, require_role
from rvcc.core.models import ModuleState, Role, User
from rvcc.db import db as database
from rvcc.db import get_db

from . import cache, motion_guard
from .cache import on_update  # noqa: F401  (re-exported for consumer modules)
from .models import HAConnection, HAEntity

log = logging.getLogger("rvcc.homeassistant")

MODULE = "homeassistant"
DEFAULT_URL = "http://10.100.0.20"


class HASettings(BaseModel):
    url: str = Field(DEFAULT_URL, title="Home Assistant address",
                     description="For example http://10.100.0.20 or http://argus.home (no /api at the end).")
    token: SecretStr | None = Field(None, title="Long-lived access token",
                                    description="Create it in Home Assistant under your profile > Security.")
    poll_seconds: int = Field(30, ge=5, le=3600, title="Read all of Home Assistant every (seconds)")
    fast_poll_seconds: int = Field(5, ge=2, le=300, title="Read live entities every (seconds)",
                                   description="Entities that live screens watch, such as the solar charger.")
    timeout_seconds: float = Field(5, ge=1, le=60, title="Request timeout (seconds)")
    retries: int = Field(1, ge=0, le=5, title="Retries after a failed request")
    websocket: bool = Field(True, title="Live updates over WebSocket",
                            description="Subscribe to Home Assistant's state changes for instant updates. "
                                        "Polling continues as a fallback.")

    @field_validator("url")
    @classmethod
    def _url(cls, v: str) -> str:
        v = v.strip().rstrip("/")
        if v.endswith("/api"):
            v = v[:-4]
        if v and not v.startswith(("http://", "https://")):
            v = "http://" + v
        return v


class NotSetUp(Exception):
    pass


def client_for(settings: dict) -> HAClient:
    """A client from full settings (with the token). Raises NotSetUp when there is no token."""
    s = HASettings.model_validate(settings)
    token = s.token.get_secret_value().strip() if s.token else ""
    if not s.url or not token:
        raise NotSetUp("enter the Home Assistant address and access token")
    return HAClient(s.url, token, timeout=s.timeout_seconds, retries=s.retries)


async def _set_health(session: AsyncSession, health: str, detail: str | None) -> None:
    row = await session.get(ModuleState, MODULE)
    if row is not None and (row.health != health or row.health_detail != detail):
        row.health, row.health_detail, row.health_checked_at = health, detail, cache.now()


# The full poll and the fast watch write the same rows (ha_connection, ha_entities) from separate
# sessions. Taking turns avoids database deadlocks between them (one API process, so a local lock).
_write_lock = asyncio.Lock()


async def refresh(session: AsyncSession, settings: dict, registry=None) -> int:
    """Read every state from Home Assistant into the cache and tell consumers. Returns the entity count."""
    async with _write_lock:
        return await _refresh(session, settings, registry)


async def _refresh(session: AsyncSession, settings: dict, registry=None) -> int:
    conn = await cache.connection(session)
    conn.last_attempt_at = cache.now()
    try:
        async with client_for(settings) as client:
            states = await client.states()
            if conn.ha_version is None or conn.consecutive_failures:
                try:
                    cfg = await client.config()
                    conn.ha_version = str(cfg.get("version") or "")[:32] or None
                    conn.location_name = str(cfg.get("location_name") or "")[:120] or None
                except AdapterError:
                    pass
    except NotSetUp as exc:
        conn.last_error, conn.last_error_at = f"Not set up yet: {exc}", cache.now()
        await _set_health(session, "unknown", f"Not set up yet: {exc}")
        await session.commit()
        await cache.notify(session, registry, set())  # consumers re-check freshness
        return 0
    except AdapterError as exc:
        conn.consecutive_failures = (conn.consecutive_failures or 0) + 1
        conn.last_error, conn.last_error_at = str(exc)[:500], cache.now()
        await _set_health(session, "error", str(exc)[:300])
        await session.commit()
        await cache.notify(session, registry, set())
        raise
    changed = await cache.apply_states(session, states)
    conn.consecutive_failures, conn.last_success_at, conn.entity_count = 0, cache.now(), len(states)
    conn.last_error = None
    await _set_health(session, "ok", f"{len(states)} entities")
    await session.commit()
    await cache.notify(session, registry, changed)
    return len(states)


_backoff = {"until": 0.0}


async def poll_job(ctx: JobContext) -> None:
    """Runs every poll_seconds. After repeated failures it waits longer (up to 5 minutes) between tries."""
    if time.monotonic() < _backoff["until"]:
        return
    async with database.session() as session:
        full = await ctx.registry.full_settings(session, MODULE) if ctx.registry else ctx.settings
        try:
            await refresh(session, {**ctx.settings, **full}, ctx.registry)
            _backoff["until"] = 0.0
        except AdapterError as exc:
            conn = await session.get(HAConnection, 1)
            n = conn.consecutive_failures if conn else 1
            poll = float(ctx.settings.get("poll_seconds") or 30)
            wait = 0.0 if n < 3 else min(300.0, poll * 2 ** (n - 2))
            _backoff["until"] = time.monotonic() + wait
            log.warning("Home Assistant read failed (%s in a row): %s", n, exc)


async def refresh_watched(session: AsyncSession, settings: dict, registry=None) -> set[str]:
    """Read the watched entities one by one into the cache; tell only the watching modules. Returns changed ids."""
    async with _write_lock:
        return await _refresh_watched(session, settings, registry)


async def _refresh_watched(session: AsyncSession, settings: dict, registry=None) -> set[str]:
    targets = cache.watched(registry)
    if not targets:
        return set()
    conn = await cache.connection(session)
    ids = sorted(targets)
    try:
        async with client_for(settings) as client:
            results = await asyncio.gather(*(client.state(eid, missing_ok=True) for eid in ids))
    except NotSetUp:
        await session.rollback()
        return set()
    except AdapterError as exc:
        conn.consecutive_failures = (conn.consecutive_failures or 0) + 1
        conn.last_attempt_at = conn.last_error_at = cache.now()
        conn.last_error = str(exc)[:500]
        await _set_health(session, "error", str(exc)[:300])
        await session.commit()
        await cache.notify(session, registry, set(), only=set().union(*targets.values()))
        raise
    found = [r for r in results if r]
    changed = await cache.apply_states(session, found, full=False)
    changed |= await cache.mark_gone(session, [eid for eid, r in zip(ids, results, strict=True) if not r])
    was_failing = bool(conn.consecutive_failures)
    conn.last_attempt_at = conn.last_success_at = cache.now()
    conn.consecutive_failures, conn.last_error = 0, None
    if was_failing:
        await _set_health(session, "ok", f"{conn.entity_count or 0} entities")
    await session.commit()
    await cache.notify(session, registry, changed, only={m for e in changed for m in targets.get(e, ())})
    return changed


async def watch_job(ctx: JobContext) -> None:
    """Runs every fast_poll_seconds while some enabled module watches entities. Shares the poll's backoff."""
    if time.monotonic() < _backoff["until"] or not cache.watched(ctx.registry) or live["state"] == "connected":
        return
    async with database.session() as session:
        full = await ctx.registry.full_settings(session, MODULE) if ctx.registry else ctx.settings
        try:
            await refresh_watched(session, {**ctx.settings, **full}, ctx.registry)
        except AdapterError as exc:
            conn = await session.get(HAConnection, 1)
            n = conn.consecutive_failures if conn else 1
            if n >= 3:
                poll = float(ctx.settings.get("fast_poll_seconds") or 5)
                _backoff["until"] = time.monotonic() + min(300.0, poll * 2 ** (n - 2))
            log.warning("Home Assistant live read failed (%s in a row): %s", n, exc)

# ---- live updates (WebSocket) -------------------------------------------------------------------
live: dict = {"state": "off", "since": None, "last_event_at": None, "last_error": None, "events": 0, "failures": 0}


def _live(state: str, error: str | None = None) -> None:
    if live["state"] != state:
        live["state"], live["since"] = state, cache.now()
    live["last_error"] = error


async def apply_live(states: list[dict], removed: list[str], registry=None) -> set[str]:
    """Put WebSocket state changes into the cache and tell consumers. Returns the changed entity ids."""
    live["last_event_at"] = cache.now()
    live["events"] += len(states) + len(removed)
    async with _write_lock:
        async with database.session() as session:
            changed = await cache.apply_states(session, states, full=False)
            changed |= await cache.mark_gone(session, removed)
            conn = await cache.connection(session)
            was_failing = bool(conn.consecutive_failures)
            conn.last_success_at, conn.consecutive_failures, conn.last_error = cache.now(), 0, None
            if was_failing:
                await _set_health(session, "ok", f"{conn.entity_count or 0} entities")
            await session.commit()
            if changed:
                await cache.notify(session, registry, changed)
    return changed


async def ws_job(ctx: JobContext) -> None:
    """Holds the WebSocket open while the module is on. Returns (and is restarted) when it drops."""
    from rvcc.adapters import homeassistant_ws as hws

    if not ctx.settings.get("websocket", True):
        _live("off")
        await asyncio.sleep(25)  # settings changes restart this job
        return
    async with database.session() as session:
        full = {**ctx.settings, **(await ctx.registry.full_settings(session, MODULE) if ctx.registry else {})}
    s = HASettings.model_validate(full)
    token = s.token.get_secret_value().strip() if s.token else ""
    if not s.url or not token:
        _live("off", "Not set up yet")
        await asyncio.sleep(25)
        return
    _live("connecting", live["last_error"])

    async def connected() -> None:
        live["failures"] = 0
        _live("connected")
        # Catch up on anything that changed while the socket was down.
        async with database.session() as session:
            try:
                await refresh(session, full, ctx.registry)
            except AdapterError as exc:
                log.warning("Home Assistant catch-up read failed: %s", exc)

    try:
        await hws.stream_states(s.url, token, lambda st, rm: apply_live(st, rm, ctx.registry),
                                on_connected=connected, timeout=max(5.0, s.timeout_seconds * 2),
                                on_event=lambda eid, old, new: cache.transition(ctx.registry, eid, old, new))
        _live("disconnected", "Home Assistant closed the WebSocket")
    except asyncio.CancelledError:
        _live("off")  # module turned off or settings changed; the job restarts if still wanted
        raise
    except AdapterError as exc:
        live["failures"] += 1
        _live("disconnected", str(exc)[:300])
        log.warning("Home Assistant WebSocket: %s", exc)
    # The job loop waits 5 s before reconnecting; wait longer after repeated failures (max 2 min).
    await asyncio.sleep(min(115.0, 5.0 * (2 ** min(live["failures"], 5) - 1)))


# ---- commands -----------------------------------------------------------------------------------
# The only Home Assistant services RV Central may call, with the fields each may carry and the entity
# domain its target must be in (None = the service takes no entity). Consumer modules also check their
# own settings; this list is the last guard, so nothing else can be sent by mistake.
SERVICES: dict[tuple[str, str], tuple[frozenset[str], str | None]] = {
    ("light", "turn_on"): (frozenset({"entity_id", "brightness_pct", "effect", "hs_color", "color_temp_kelvin",
                                      "transition"}), "light"),
    ("light", "turn_off"): (frozenset({"entity_id"}), "light"),
    ("switch", "turn_on"): (frozenset({"entity_id"}), "switch"),
    ("switch", "turn_off"): (frozenset({"entity_id"}), "switch"),
    # Starting a script the household wrote in Home Assistant (alert actions). The script decides what happens.
    ("script", "turn_on"): (frozenset({"entity_id", "variables"}), "script"),
    # The manual-override timer of lights that Home Assistant dims by schedule (compass module). Values checked.
    ("timer", "start"): (frozenset({"entity_id", "duration"}), "timer"),
    ("timer", "cancel"): (frozenset({"entity_id"}), "timer"),
    # Shopping lists (Buy Me a Pie integration, through Home Assistant's todo entities).
    ("todo", "get_items"): (frozenset({"entity_id", "status"}), "todo"),
    ("todo", "add_item"): (frozenset({"entity_id", "item", "description"}), "todo"),
    ("todo", "update_item"): (frozenset({"entity_id", "item", "rename", "status", "description"}), "todo"),
    ("todo", "remove_item"): (frozenset({"entity_id", "item"}), "todo"),
    ("buymeapie", "add_item"): (frozenset({"entity_id", "item", "group_id", "remember_category"}), "todo"),
    ("buymeapie", "set_item_category"): (frozenset({"entity_id", "uid", "group_id", "remember_category"}), "todo"),
    ("buymeapie", "search_products"): (frozenset({"query", "limit"}), None),
    ("buymeapie", "get_categories"): (frozenset(), None),
    # Security cameras (Blink): ask for a new snapshot. Never arming or disarming.
    ("blink", "trigger_camera"): (frozenset({"entity_id"}), "camera"),
    # Smart outlets: resetting a plug's energy counter (admin, advanced setting, explicit confirmation).
    ("button", "press"): (frozenset({"entity_id"}), "button"),
    # Smart devices: a color light's power-on color temperature (admin, advanced device settings). Values checked.
    ("number", "set_value"): (frozenset({"entity_id", "value"}), "number"),
    # Spoken announcements: a text-to-speech message played as an announcement (Sonos overlays it and resumes
    # music). The values are checked too (_check_play_media): only a TTS media-source URL or a clip from the
    # Atlas renderer set in the server's environment (while that is on), announce must be true,
    # and extra may only carry a volume of 0-100. No other media can be played.
    ("media_player", "play_media"): (frozenset({"entity_id", "media_content_id", "media_content_type", "announce",
                                                "extra"}), "media_player"),
    # Sonos Now Playing card: playback controls on one listed speaker (values checked in _check_player_control).
    # Never play_media (other than announcements above), join/unjoin, source selection or turning players off.
    ("media_player", "media_play_pause"): (frozenset({"entity_id"}), "media_player"),
    ("media_player", "media_next_track"): (frozenset({"entity_id"}), "media_player"),
    ("media_player", "media_previous_track"): (frozenset({"entity_id"}), "media_player"),
    ("media_player", "volume_set"): (frozenset({"entity_id", "volume_level"}), "media_player"),
    ("media_player", "volume_mute"): (frozenset({"entity_id", "is_volume_muted"}), "media_player"),
    ("media_player", "shuffle_set"): (frozenset({"entity_id", "shuffle"}), "media_player"),
    ("media_player", "repeat_set"): (frozenset({"entity_id", "repeat"}), "media_player"),
    ("media_player", "media_seek"): (frozenset({"entity_id", "seek_position"}), "media_player"),
}
ALLOWED_SERVICES: frozenset[tuple[str, str]] = frozenset(SERVICES)


class NotAllowed(Exception):
    pass


# media-source://tts/<tts entity>?message=<URL-encoded text>[&language=xx]: what the announcements module builds.
_TTS_MEDIA = re.compile(r"^media-source://tts/tts\.[a-z0-9_]+\?message=[A-Za-z0-9%._~-]{1,3000}(&language=[A-Za-z0-9_-]{2,12})?$")


def _check_play_media(data: dict) -> None:
    ids = data.get("entity_id")
    if not isinstance(ids, str):
        raise NotAllowed("media_player.play_media takes exactly one media player.")
    media = data.get("media_content_id")
    if not isinstance(media, str) or not (_TTS_MEDIA.fullmatch(media) or atlas.is_clip_url(media)):
        raise NotAllowed("media_player.play_media may only play a text-to-speech message (media-source://tts/... "
                         "or a clip from the configured Atlas renderer).")
    if data.get("media_content_type") not in ("music", "audio/mpeg"):
        raise NotAllowed("media_player.play_media: media_content_type must be music or audio/mpeg.")
    if data.get("announce") is not True:
        raise NotAllowed("media_player.play_media is only allowed as an announcement (announce: true).")
    if "extra" in data:
        extra = data["extra"]
        if not isinstance(extra, dict) or set(extra) - {"volume"}:
            raise NotAllowed("media_player.play_media: extra may only contain volume.")
        vol = extra.get("volume")
        if vol is not None and (isinstance(vol, bool) or not isinstance(vol, int) or not 0 <= vol <= 100):
            raise NotAllowed("media_player.play_media: volume must be a whole number from 0 to 100.")


# The value each playback control must carry.
_CONTROL_VALUE = {"volume_set": "volume_level", "volume_mute": "is_volume_muted", "shuffle_set": "shuffle",
                  "repeat_set": "repeat", "media_seek": "seek_position"}


def _check_player_control(data: dict, service: str = "") -> None:
    """Playback controls: exactly one player, and each value present, of the right type and in range."""
    if not isinstance(data.get("entity_id"), str):
        raise NotAllowed("Playback controls take exactly one media player.")
    need = _CONTROL_VALUE.get(service)
    if need and need not in data:
        raise NotAllowed(f"media_player.{service} needs {need}.")

    def number(key: str, lo: float, hi: float) -> None:
        v = data.get(key)
        if isinstance(v, bool) or not isinstance(v, int | float) or not lo <= v <= hi:
            raise NotAllowed(f"{key} must be a number from {lo:g} to {hi:g}.")

    for key in ("is_volume_muted", "shuffle"):
        if key in data and not isinstance(data[key], bool):
            raise NotAllowed(f"{key} must be true or false.")
    if "volume_level" in data:
        number("volume_level", 0, 1)
    if "seek_position" in data:
        number("seek_position", 0, 86400)
    if "repeat" in data and data["repeat"] not in ("off", "all", "one"):
        raise NotAllowed("repeat must be off, all or one.")


def _check_light_on(data: dict) -> None:
    """One color mode per command, values in range. Brightness 1-100 %, hue 0-360, saturation 0-100."""
    if "hs_color" in data and "color_temp_kelvin" in data:
        raise NotAllowed("light.turn_on: send hs_color or color_temp_kelvin, not both.")
    if "effect" in data and ("hs_color" in data or "color_temp_kelvin" in data):
        raise NotAllowed("light.turn_on: an effect cannot be combined with a color.")
    hs = data.get("hs_color")
    if hs is not None and (not isinstance(hs, (list, tuple)) or len(hs) != 2
                           or any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in hs)
                           or not 0 <= hs[0] <= 360 or not 0 <= hs[1] <= 100):
        raise NotAllowed("light.turn_on: hs_color must be [hue 0-360, saturation 0-100].")
    k = data.get("color_temp_kelvin")
    if k is not None and (isinstance(k, bool) or not isinstance(k, int) or not 1000 <= k <= 10000):
        raise NotAllowed("light.turn_on: color_temp_kelvin must be a whole number from 1000 to 10000.")
    b = data.get("brightness_pct")
    if b is not None and (isinstance(b, bool) or not isinstance(b, (int, float)) or not 0 <= b <= 100):
        raise NotAllowed("light.turn_on: brightness_pct must be 0-100.")
    t = data.get("transition")
    if t is not None and (isinstance(t, bool) or not isinstance(t, (int, float)) or not 0 <= t <= 30):
        raise NotAllowed("light.turn_on: transition must be 0-30 seconds.")


def _check_number(data: dict) -> None:
    if not isinstance(data.get("entity_id"), str):
        raise NotAllowed("number.set_value takes exactly one number entity.")
    v = data.get("value")
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not -1e6 <= v <= 1e6:
        raise NotAllowed("number.set_value needs a numeric value.")


def _check_timer(data: dict) -> None:
    if not isinstance(data.get("entity_id"), str):
        raise NotAllowed("A timer command takes exactly one timer.")
    if "duration" in data and not (isinstance(data["duration"], str) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d:[0-5]\d", data["duration"])):
        raise NotAllowed("timer.start: duration must be HH:MM:SS, under 24 hours.")


# Services whose values are checked too, not only their field names.
VALUE_CHECKS = {("media_player", "play_media"): _check_play_media, ("light", "turn_on"): _check_light_on,
                ("number", "set_value"): _check_number, ("timer", "start"): _check_timer, ("timer", "cancel"): _check_timer,
                **{("media_player", s): partial(_check_player_control, service=s) for s in (
                    "media_play_pause", "media_next_track", "media_previous_track", *_CONTROL_VALUE)}}


# Notifications to phones with the companion app. Which phones exist is only known in Home Assistant, so the service
# name is matched instead of listed.
PHONE = re.compile(r"mobile_app_[a-z0-9_]{1,200}")
_PHONE_DATA = frozenset({"tag", "group", "url", "clickAction", "push", "ttl", "priority", "channel"})
# The companion app carries out messages like these instead of showing them. Only clearing a notification is allowed.
_PHONE_COMMAND = re.compile(r"\s*(command|request|clear|delete|remove|update)_\w+\s*", re.I)


def _check_phone(data: dict) -> None:
    extra = set(data) - {"title", "message", "data"}
    if extra:
        raise NotAllowed(f"Not allowed in a notification: {', '.join(sorted(extra))}.")
    if not isinstance(data.get("message"), str) or not data["message"] or not isinstance(data.get("title", ""), str):
        raise NotAllowed("A notification needs a message.")
    more = data.get("data", {})
    if not isinstance(more, dict) or set(more) - _PHONE_DATA:
        raise NotAllowed("A notification may only carry a tag, a group, a link and how it sounds.")
    if data["message"] != "clear_notification" and _PHONE_COMMAND.fullmatch(data["message"]):
        raise NotAllowed("Commands to a phone are not allowed.")
    for k in ("url", "clickAction"):
        if k in more and not (isinstance(more[k], str) and more[k].startswith(("https://", "http://"))):
            raise NotAllowed("A notification may only open a web address.")


def _check_service(domain: str, service: str, data: dict) -> None:
    if domain == "notify" and PHONE.fullmatch(service):
        return _check_phone(data)
    spec = SERVICES.get((domain, service))
    if spec is None:
        raise NotAllowed(f"{domain}.{service} is not a service RV Central may call.")
    fields, target = spec
    extra = set(data) - fields
    if extra:
        raise NotAllowed(f"Not allowed in a command: {', '.join(sorted(extra))}.")
    if target is None:
        return
    ids = data.get("entity_id")
    ids = [ids] if isinstance(ids, str) else list(ids or [])
    if not ids or any(not isinstance(e, str) or not e.startswith(target + ".") for e in ids):
        raise NotAllowed(f"{domain}.{service} needs {target} entities.")
    if any(motion_guard.is_heavy(e) for e in motion_guard.targets(data)):
        raise NotAllowed(motion_guard.REFUSED)
    check = VALUE_CHECKS.get((domain, service))
    if check is not None:
        check(data)


async def refuse_heavy(session: AsyncSession, entity_ids: list[str]) -> None:
    """Raises NotAllowed for equipment RV Central never moves, by entity id and by the name Home Assistant gives it."""
    names = {e: r.friendly_name for e, r in (await cache.get_states(session, entity_ids)).items()}
    if any(motion_guard.is_heavy(e, names.get(e)) for e in entity_ids):
        log.warning("refused a command to protected equipment: %s", ", ".join(entity_ids))
        raise NotAllowed(motion_guard.REFUSED)


# A module that has rules for its equipment looks at every command here last, whoever sends it (a person, a scene, an
# automation, an alert rule, Atlas). It returns the data to send, or raises NotAllowed, NotSetUp or AdapterError.
CommandRule = Callable[[AsyncSession, object, str, str, dict], Awaitable[dict]]
_command_rules: list[CommandRule] = []


def command_rule(fn: CommandRule) -> CommandRule:
    _command_rules.append(fn)
    return fn


async def _client(session: AsyncSession, registry) -> HAClient:
    if registry is not None and not registry.is_enabled(MODULE):
        raise NotSetUp("the Home Assistant module is turned off")
    full = {**(registry.settings_for(MODULE) if registry else {}),
            **(await registry.full_settings(session, MODULE) if registry else {})}
    return client_for(full)


async def _apply_changed(session: AsyncSession, registry, states: list[dict]) -> None:
    if states:
        async with _write_lock:
            changed = await cache.apply_states(session, states, full=False)
            await session.commit()
        await cache.notify(session, registry, changed)


async def call_service(session: AsyncSession, registry, domain: str, service: str, data: dict, *,
                       timeout: float | None = None) -> list[dict]:
    """Send one allow-listed service call and put the states Home Assistant reports into the cache.

    Home Assistant answers with the states it changed. Integrations may update optimistically, so
    callers must not treat that answer as proof the device switched. Raises NotAllowed, NotSetUp
    or AdapterError.
    """
    _check_service(domain, service, data)
    await refuse_heavy(session, motion_guard.targets(data))
    for rule in _command_rules:
        data = await rule(session, registry, domain, service, data)
    async with await _client(session, registry) as client:
        states = await client.call_service(domain, service, data, timeout=timeout)
    await _apply_changed(session, registry, states)
    return states


async def call_service_response(session: AsyncSession, registry, domain: str, service: str, data: dict) -> dict:
    """Like call_service(), for allow-listed services that answer with data (?return_response).

    Returns Home Assistant's service_response ({} when it sent none: that alone is not a failure).
    """
    _check_service(domain, service, data)
    await refuse_heavy(session, motion_guard.targets(data))
    async with await _client(session, registry) as client:
        states, response = await client.call_service_response(domain, service, data)
    await _apply_changed(session, registry, states)
    return response


async def phone_services(session: AsyncSession, registry) -> list[str]:
    """The phones Home Assistant can notify: its notify.mobile_app_* services. Raises NotSetUp or AdapterError."""
    async with await _client(session, registry) as client:
        return sorted(s for s in await client.services("notify") if PHONE.fullmatch(s))


async def read_state(session: AsyncSession, registry, entity_id: str) -> dict | None:
    """A fresh GET /api/states/<entity_id> (not the cache), also put into the cache. None if HA has no such entity."""
    async with await _client(session, registry) as client:
        state = await client.state(entity_id, missing_ok=True)
    if state:
        async with _write_lock:
            await cache.apply_states(session, [state], full=False)
            await session.commit()
    return state


async def statistics(session: AsyncSession, registry, statistic_ids: list[str], start, end=None, *,
                     period: str = "day", types: tuple[str, ...] = ("change",), units: dict | None = None) -> dict:
    """Long-term statistics from Home Assistant's recorder (WebSocket recorder/statistics_during_period).

    For energy sensors (state_class total_increasing) "change" is the consumption in each period, with
    meter resets already handled by Home Assistant. Returns {statistic_id: [{"start", "end", "change"...}]}.
    Read-only. Raises NotSetUp or AdapterError.
    """
    from rvcc.adapters import homeassistant_ws as hws

    if registry is not None and not registry.is_enabled(MODULE):
        raise NotSetUp("the Home Assistant module is turned off")
    full = {**(registry.settings_for(MODULE) if registry else {}),
            **(await registry.full_settings(session, MODULE) if registry else {})}
    s = HASettings.model_validate(full)
    token = s.token.get_secret_value().strip() if s.token else ""
    if not s.url or not token:
        raise NotSetUp("enter the Home Assistant address and access token")
    payload: dict = {"type": "recorder/statistics_during_period", "start_time": start.isoformat(),
                     "statistic_ids": list(statistic_ids), "period": period, "types": list(types)}
    if end is not None:
        payload["end_time"] = end.isoformat()
    if units:
        payload["units"] = units
    result = await hws.request(s.url, token, payload, timeout=max(10.0, s.timeout_seconds * 2))
    return result if isinstance(result, dict) else {}


async def history_points(session: AsyncSession, registry, entity_ids: list[str], start, end=None) -> dict:
    """State history from the recorder (REST). {entity_id: [(time, state string)]}. Raises NotSetUp or AdapterError."""
    async with await _client(session, registry) as client:
        raw = await client.history(entity_ids[:20], start, end)
    return parse_history(raw)


async def camera_image(session: AsyncSession, registry, entity_id: str) -> tuple[str, bytes]:
    """The camera's current image from Home Assistant's camera proxy: (content type, bytes).

    Home Assistant serves the image its integration last received; this does not wake the camera.
    """
    if not entity_id.startswith("camera.") or "/" in entity_id or "?" in entity_id:
        raise NotAllowed(f"{entity_id} is not a camera.")
    async with await _client(session, registry) as client:
        return await client.image(f"/api/camera_proxy/{entity_id}")


async def media_image(session: AsyncSession, registry, entity_id: str, path: str, *,
                      max_bytes: int = 4 * 1024 * 1024) -> tuple[str, bytes]:
    """A media player's artwork from Home Assistant's media player proxy: (content type, bytes).

    Only /api/media_player_proxy/<that player>. The long-lived token goes in the request header; the image is
    served to browsers by RV Central, so neither that token nor the one in entity_picture reaches them.
    """
    base = f"/api/media_player_proxy/{entity_id}"
    if (not re.fullmatch(r"media_player\.[a-z0-9_]+", entity_id) or not (path == base or path.startswith(base + "?"))
            or any(c in path for c in "#\\ ") or ".." in path):
        raise NotAllowed(f"{path} is not artwork of {entity_id}.")
    async with await _client(session, registry) as client:
        return await client.image(path, max_bytes=max_bytes)


async def test_connection(settings: dict) -> TestResult:
    try:
        async with client_for(settings) as client:
            ping = await client.ping()
            cfg = await client.config()
            states = await client.states()
    except NotSetUp as exc:
        return TestResult(False, f"Not set up yet: {exc}.")
    except AdapterError as exc:
        return TestResult(False, str(exc))
    name = cfg.get("location_name") or "Home Assistant"
    return TestResult(True, f"{ping.get('message', 'API running.')} {name}, version {cfg.get('version', '?')}, "
                            f"{len(states)} entities visible to this user.")


# ---- API -------------------------------------------------------------------------------------
router = APIRouter(prefix="/api/homeassistant", tags=["homeassistant"])
Admin = Depends(require_role(Role.admin))


async def connection_info(session: AsyncSession, registry) -> dict:
    """Connection health: state is not_set_up, connecting, connected, stale or error. Never includes the token."""
    s = registry.settings_for(MODULE)
    full = await registry.full_settings(session, MODULE)
    conn = await session.get(HAConnection, 1)
    row = await session.get(ModuleState, MODULE)
    last_ok = conn.last_success_at if conn else None
    poll = int(s.get("poll_seconds") or 30)
    if not registry.is_enabled(MODULE):
        state = "disabled"
    elif not full.get("token"):
        state = "not_set_up"
    elif last_ok is None:
        state = "error" if conn and conn.consecutive_failures else "connecting"
    elif conn.consecutive_failures:
        state = "error"
    elif cache.now() - last_ok > timedelta(seconds=max(120, poll * 4)) and live["state"] != "connected":
        state = "stale"
    else:
        state = "connected"
    return {
        "state": state, "url": s.get("url"), "token_set": bool(full.get("token")),
        "poll_seconds": poll, "fast_poll_seconds": s.get("fast_poll_seconds") or 5,
        "watched_entities": len(cache.watched(registry)), "timeout_seconds": s.get("timeout_seconds"),
        "last_success_at": last_ok, "last_attempt_at": conn.last_attempt_at if conn else None,
        "last_error": conn.last_error if conn else None, "last_error_at": conn.last_error_at if conn else None,
        "consecutive_failures": conn.consecutive_failures if conn else 0,
        "entity_count": conn.entity_count if conn else 0,
        "ha_version": conn.ha_version if conn else None, "location_name": conn.location_name if conn else None,
        "health": row.health if row else "unknown", "health_detail": row.health_detail if row else None,
        "live": {"state": live["state"] if registry.is_enabled(MODULE) else "off", "since": live["since"],
                 "last_event_at": live["last_event_at"], "last_error": live["last_error"]},
    }


@router.get("/status")
async def status(request: Request, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Connection health for screens and the settings page. Never includes the token."""
    return await connection_info(db, request.app.state.registry)


@router.post("/discover")
async def discover(request: Request, _: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    """Read every entity from Home Assistant now (instead of waiting for the next poll)."""
    registry = request.app.state.registry
    full = {**registry.settings_for(MODULE), **await registry.full_settings(db, MODULE)}
    try:
        count = await refresh(db, full, registry)
    except AdapterError as exc:
        raise HTTPException(502, detail={"code": "homeassistant_error", "message": str(exc)}) from exc
    conn = await db.get(HAConnection, 1)
    if count == 0 and conn and conn.last_error:
        raise HTTPException(400, detail={"code": "not_set_up", "message": conn.last_error})
    return {"entity_count": count}


def entity_out(r: HAEntity) -> dict:
    v = cache.value_of(r.entity_id, r)
    return {"entity_id": r.entity_id, "domain": r.domain, "name": r.friendly_name, "state": r.state,
            "unit": r.unit, "device_class": r.device_class, "state_class": r.state_class,
            "available": v.available, "present": r.present, "last_changed": r.last_changed,
            "last_updated": r.last_updated, "last_reported": r.last_reported, "fetched_at": r.fetched_at}


@router.get("/entities")
async def entities(q: str = "", domain: str = "", device_class: str = "", unit: str = "",
                   include_gone: bool = False, limit: int = Query(200, ge=1, le=5000),
                   _: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    """The entity browser: cached entities filtered by text, domain, device class and unit."""
    query = select(HAEntity)
    if not include_gone:
        query = query.where(HAEntity.present.is_(True))
    if domain:
        query = query.where(HAEntity.domain == domain)
    if device_class:
        query = query.where(HAEntity.device_class == device_class)
    if unit:
        query = query.where(HAEntity.unit == unit)
    for word in q.lower().split():
        like = f"%{word}%"
        query = query.where(func.lower(HAEntity.entity_id).like(like) | func.lower(HAEntity.friendly_name).like(like))
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = (await db.execute(query.order_by(HAEntity.entity_id).limit(limit))).scalars().all()
    present = select(HAEntity).where(HAEntity.present.is_(True)).subquery()

    async def facet(col):
        return [v for v in (await db.execute(select(col).distinct().order_by(col))).scalars() if v]

    return {
        "total": total, "items": [entity_out(r) for r in rows],
        "domains": await facet(present.c.domain), "device_classes": await facet(present.c.device_class),
        "units": await facet(present.c.unit),
    }


@router.get("/entities/{entity_id}")
async def entity(entity_id: str, _: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    row = await db.get(HAEntity, entity_id)
    if row is None:
        raise HTTPException(404, detail={"code": "not_found", "message": "Not in the cache. Discover entities first."})
    return entity_out(row) | {"attributes": row.attributes}


@router.get("/history")
async def history(request: Request, entity_id: list[str] = Query(...), hours: int = Query(24, ge=1, le=24 * 30),
                  _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Numeric history straight from Home Assistant's recorder (10 days by default there)."""
    registry = request.app.state.registry
    full = {**registry.settings_for(MODULE), **await registry.full_settings(db, MODULE)}
    start = cache.now() - timedelta(hours=hours)
    try:
        async with client_for(full) as client:
            raw = await client.history(entity_id[:20], start)
    except NotSetUp as exc:
        raise HTTPException(400, detail={"code": "not_set_up", "message": str(exc)}) from exc
    except AdapterError as exc:
        raise HTTPException(502, detail={"code": "homeassistant_error", "message": str(exc)}) from exc
    series = parse_history(raw)
    return {"series": {eid: [[t.isoformat(), cache.to_number(s)] for t, s in pts] for eid, pts in series.items()}}


async def alert_conditions(session: AsyncSession, registry) -> list[AlertCondition]:
    """One alert while Home Assistant cannot be read (after 3 failed polls in a row)."""
    conn = await session.get(HAConnection, 1)
    if conn is None or (conn.consecutive_failures or 0) < 3:
        return []
    since = f"since {conn.last_success_at:%Y-%m-%d %H:%M} UTC" if conn.last_success_at else "yet"
    return [AlertCondition("homeassistant:connection", "warning", "Home Assistant not reachable",
                           f"No data {since}. {conn.last_error or ''}".strip(), MODULE, None)]


manifest = ModuleManifest(
    id=MODULE, name="Home Assistant", version="0.15.0",
    description="Reads sensors from Home Assistant (Argus) for other modules, with live updates over WebSocket. "
                "Sends only allow-listed light, switch, script, shopping-list, camera-snapshot, energy-reset, announcement and phone notification calls that another module has validated.",
    settings_model=HASettings, router=router, test_connection=test_connection,
    alert_conditions=alert_conditions,
    jobs=[JobSpec(name="poll", interval_seconds=30, run=poll_job, interval_setting="poll_seconds"),
          JobSpec(name="watch", interval_seconds=5, run=watch_job, interval_setting="fast_poll_seconds"),
          JobSpec(name="websocket", interval_seconds=5, run=ws_job)],
)
