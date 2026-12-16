"""Sonos: a Now Playing card for the household's Sonos speakers, through Home Assistant.

Only the speakers listed in this module's settings are shown (by default Kitchen and Outside); TVs and
every other media player are left out. States come from the Home Assistant module's shared cache, which
its WebSocket subscription keeps current, so a track change shows within about a second. Playback progress
is not polled: the browser counts it forward from media_position and media_position_updated_at while a
speaker plays and freezes it while paused.

Controls are the media_player services play/pause, next, previous, volume, mute, shuffle, repeat and seek,
sent only for a listed speaker, only when the speaker's supported_features offers them and only by someone
with the control role. Nothing here plays media, groups or ungroups speakers, or touches announcements:
the Announcements module's TTS (play_media with announce) and Home Assistant automations carry on as before.

Album artwork: entity_picture is a Home Assistant address that carries a per-entity access token. RV Central
fetches the image itself (with its long-lived token, which never leaves the server) and serves it to signed-in
screens under an address that changes when the artwork does. Neither token reaches the browser.

Spotify accounts are not identified. media_content_id changes between playback sessions for the same account,
so it is never used for that; spotify_account_owner is an optional name reserved for a future way to tell.
"""

import logging
import re
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters import AdapterError
from rvcc.core.contract import CardSpec, ModuleManifest
from rvcc.core.deps import current_user
from rvcc.core.events import Event
from rvcc.core.models import Role, User, role_at_least
from rvcc.core.realtime import hub
from rvcc.db import get_db
from rvcc.modules import homeassistant as ha
from rvcc.modules.homeassistant import MODULE as HA
from rvcc.modules.homeassistant import cache as ha_cache
from rvcc.modules.homeassistant import connection_info
from rvcc.modules.homeassistant.models import HAEntity

from . import logic

log = logging.getLogger("rvcc.sonos")

MODULE = "sonos"
RoleName = Literal["viewer", "member", "adult", "admin"]
Action = Literal["play_pause", "next", "previous", "volume", "mute", "shuffle", "repeat", "seek"]


class FloorplanPosition(BaseModel):
    x: float = Field(ge=0, le=100, title="Across the floorplan (%)")
    y: float = Field(ge=0, le=100, title="Down the floorplan (%)")


class SpeakerConfig(BaseModel):
    entity_id: str = Field(..., title="Media player", description="A Sonos speaker in Home Assistant (media_player.*).")
    name: str = Field(..., min_length=1, max_length=60, title="Name")
    enabled: bool = Field(True, title="Show on the card")
    # Where the speaker shows on the RV floorplan (Compass Connect's image), in %. Placed with "Place icons".
    floorplan: FloorplanPosition | None = Field(None, title="Floorplan position")

    @field_validator("entity_id")
    @classmethod
    def _player(cls, v: str) -> str:
        v = v.strip()
        if not re.fullmatch(r"media_player\.[a-z0-9_]+", v):
            raise ValueError("must be a media_player entity, for example media_player.kitchen_kitchen")
        return v


def default_speakers() -> list[SpeakerConfig]:
    return [SpeakerConfig(entity_id="media_player.kitchen_kitchen", name="Kitchen"),
            SpeakerConfig(entity_id="media_player.outside_outside", name="Outside")]


class SonosSettings(BaseModel):
    speakers: list[SpeakerConfig] = Field(default_factory=default_speakers, max_length=24, title="Speakers")
    view_role: RoleName = Field("viewer", title="Who can see Now Playing")
    control_role: RoleName = Field("member", title="Who can use the playback controls")
    spotify_account_owner: str | None = Field(
        None, max_length=60, title="Spotify account owner (optional)",
        description="Reserved: a name to show next to Spotify. RV Central does not detect Spotify accounts.")

    @field_validator("spotify_account_owner")
    @classmethod
    def _blank(cls, v: str | None) -> str | None:
        return (v or "").strip() or None

    @model_validator(mode="after")
    def _unique(self):
        ids = [s.entity_id for s in self.speakers]
        if len(ids) != len(set(ids)):
            raise ValueError("each media player can be listed only once")
        return self


def settings_from(registry) -> SonosSettings:
    return SonosSettings.model_validate(registry.settings_for(MODULE) if registry is not None else {})


def speaker_ids(s: SonosSettings) -> list[str]:
    return [sp.entity_id for sp in s.speakers if sp.enabled]


async def _broadcast() -> None:
    await hub.broadcast(Event(id=uuid.uuid4(), type="telemetry.updated", payload={"module": MODULE},
                              created_at=ha_cache.now()))


async def _on_ha_update(session: AsyncSession, changed: set[str], registry) -> None:
    """Home Assistant reported a change: refresh the card if one of our speakers changed."""
    if changed and not changed & set(speaker_ids(settings_from(registry))):
        return
    await _broadcast()


ha_cache.on_update(MODULE, _on_ha_update)
# While the WebSocket is down, the Home Assistant module reads the speakers every few seconds.
ha_cache.watch(MODULE, lambda reg: speaker_ids(settings_from(reg)))


# ---- what the card shows -------------------------------------------------------------------------------------
def _state(r: HAEntity | None) -> str:
    if r is None or not r.present:
        return "missing"
    st = (r.state or "").lower()
    return "unavailable" if st in ha_cache.UNAVAILABLE else st


def player_view(sp: SpeakerConfig, r: HAEntity | None, names: dict[str, str], owner: str | None,
                can_control: bool) -> dict:
    a = dict(r.attributes or {}) if r is not None else {}
    state = _state(r)
    available = state not in ("missing", "unavailable")
    members = [m for m in a.get("group_members") or [] if isinstance(m, str)] if available else []
    if len(members) <= 1:
        members = []
    picture = a.get("entity_picture") if state in logic.ACTIVE else None
    version = logic.artwork_version(sp.entity_id, picture)
    spotify = logic.is_spotify(a) if available else False
    return {
        "entity_id": sp.entity_id, "name": sp.name, "state": state, "available": available,
        "title": logic.text(a.get("media_title")), "artist": logic.text(a.get("media_artist")),
        "album": logic.text(a.get("media_album_name")), "playlist": logic.text(a.get("media_playlist")),
        "duration": logic.num(a.get("media_duration")), "position": logic.num(a.get("media_position")),
        "position_updated_at": logic.text(a.get("media_position_updated_at"), 64),
        "artwork_url": f"/api/sonos/players/{sp.entity_id}/artwork?v={version}" if version else None,
        "source": logic.text(a.get("source"), 120), "spotify": spotify,
        # Reserved for a future way to identify the account; never derived from media_content_id.
        "account_owner": owner if spotify else None,
        "volume": logic.volume_percent(a.get("volume_level")),
        "muted": a.get("is_volume_muted") if isinstance(a.get("is_volume_muted"), bool) else None,
        "shuffle": a.get("shuffle") if isinstance(a.get("shuffle"), bool) else None,
        "repeat": a.get("repeat") if a.get("repeat") in logic.REPEAT_MODES else None,
        "group": [{"entity_id": m, "name": names.get(m, m)} for m in members],
        "group_leader": members[0] if members else None,
        "supports": logic.supports(a.get("supported_features")) if available and can_control else logic.supports(0),
        "last_updated": r.last_updated if r is not None else None,
        "floorplan": sp.floorplan.model_dump() if sp.floorplan else None,
    }


async def snapshot(session: AsyncSession, registry, user: User | None) -> dict:
    s = settings_from(registry)
    rows = await ha_cache.get_states(session, speaker_ids(s))
    # Names for group members: ours first, then Home Assistant's, so a speaker not on the card is still named.
    names = {eid: r.friendly_name for eid, r in rows.items() if r.friendly_name}
    names.update({sp.entity_id: sp.name for sp in s.speakers})
    groups = {m for r in rows.values() for m in ((r.attributes or {}).get("group_members") or []) if isinstance(m, str)}
    missing = sorted(groups - set(names))
    if missing:
        names.update({eid: r.friendly_name or eid for eid, r in (await ha_cache.get_states(session, missing)).items()})
    can = user is not None and role_at_least(user.role, Role(s.control_role))
    ha_state = (await connection_info(session, registry))["state"] if registry is not None else "unknown"
    return {
        "players": [player_view(sp, rows.get(sp.entity_id), names, s.spotify_account_owner, can)
                    for sp in s.speakers if sp.enabled],
        "can_control": can, "control_role": s.control_role, "ha_state": ha_state,
        "server_time": ha_cache.now(),
    }


# ---- commands -------------------------------------------------------------------------------------------------
class CommandError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code = status, code


NEEDS = {"play_pause": "play_pause", "next": "next", "previous": "previous", "volume": "volume_set",
         "mute": "volume_mute", "shuffle": "shuffle", "repeat": "repeat", "seek": "seek"}


def build_call(action: str, value, attrs: dict, entity_id: str) -> tuple[str, dict]:
    """The media_player service and data for a card action. Raises CommandError for a bad value."""
    data: dict = {"entity_id": entity_id}
    if action == "play_pause":
        return "media_play_pause", data
    if action == "next":
        return "media_next_track", data
    if action == "previous":
        return "media_previous_track", data
    if action in ("mute", "shuffle"):
        if not isinstance(value, bool):
            raise CommandError(422, "bad_value", f"{action} needs true or false.")
        return ("volume_mute", {**data, "is_volume_muted": value}) if action == "mute" else \
            ("shuffle_set", {**data, "shuffle": value})
    if action == "repeat":
        if value not in logic.REPEAT_MODES:
            raise CommandError(422, "bad_value", "repeat must be off, all or one.")
        return "repeat_set", {**data, "repeat": value}
    x = logic.num(value)
    if action == "volume":
        if x is None or not 0 <= x <= 100:
            raise CommandError(422, "bad_value", "Volume must be 0 to 100%.")
        return "volume_set", {**data, "volume_level": round(x / 100, 2)}
    if action == "seek":
        duration = logic.num(attrs.get("media_duration"))
        if x is None or x < 0 or (duration is not None and x > duration):
            raise CommandError(422, "bad_value", "That position is outside the track.")
        return "media_seek", {**data, "seek_position": round(x, 1)}
    raise CommandError(422, "bad_action", f"Unknown action {action}.")


async def send(session: AsyncSession, registry, user: User, entity_id: str, action: str, value=None) -> dict:
    s = settings_from(registry)
    if entity_id not in speaker_ids(s):
        raise CommandError(404, "not_found", "That speaker is not on the Now Playing card.")
    if not role_at_least(user.role, Role(s.control_role)):
        raise CommandError(403, "forbidden", f"Playback controls need the {s.control_role} role.")
    r = (await ha_cache.get_states(session, [entity_id])).get(entity_id)
    if _state(r) in ("missing", "unavailable"):
        raise CommandError(409, "unavailable", "The speaker is unavailable in Home Assistant.")
    attrs = dict(r.attributes or {})
    if not logic.supports(attrs.get("supported_features")).get(NEEDS[action]):
        raise CommandError(409, "not_supported", "This speaker does not offer that control.")
    service, data = build_call(action, value, attrs, entity_id)
    try:
        await ha.call_service(session, registry, "media_player", service, data)
    except ha.NotAllowed as exc:
        raise CommandError(400, "not_allowed", str(exc)) from exc
    except ha.NotSetUp as exc:
        raise CommandError(409, "not_set_up", f"Home Assistant is not set up: {exc}.") from exc
    except AdapterError as exc:
        raise CommandError(502, "homeassistant_error", str(exc)) from exc
    log.info("sonos %s: %s %s by %s", entity_id, service, {k: v for k, v in data.items() if k != "entity_id"},
             user.username)
    return {"sent": service}


# ---- artwork --------------------------------------------------------------------------------------------------
# entity_id -> (version, content type, bytes): the current artwork of each speaker, so several screens and
# reloads do not fetch it from Home Assistant again. Replaced when the artwork changes.
_artwork: dict[str, tuple[str, str, bytes]] = {}
MAX_ARTWORK = 4 * 1024 * 1024


async def artwork(session: AsyncSession, registry, entity_id: str) -> tuple[str, str, bytes]:
    """(version, content type, bytes) of the speaker's current artwork. Raises CommandError(404) when there is none."""
    s = settings_from(registry)
    if entity_id not in speaker_ids(s):
        raise CommandError(404, "not_found", "Not a speaker on the Now Playing card.")
    r = (await ha_cache.get_states(session, [entity_id])).get(entity_id)
    picture = (r.attributes or {}).get("entity_picture") if r is not None else None
    version, path = logic.artwork_version(entity_id, picture), logic.proxy_path(entity_id, picture)
    if not version or not path:
        raise CommandError(404, "no_artwork", "No artwork.")
    hit = _artwork.get(entity_id)
    if hit and hit[0] == version:
        return hit
    try:
        ctype, data = await ha.media_image(session, registry, entity_id, path, max_bytes=MAX_ARTWORK)
    except (AdapterError, ha.NotSetUp, ha.NotAllowed) as exc:
        log.info("sonos %s: artwork not available: %s", entity_id, exc)
        raise CommandError(404, "no_artwork", "Artwork not available.") from exc
    if not ctype.startswith("image/") or not data:
        raise CommandError(404, "no_artwork", "Home Assistant did not send an image.")
    _artwork[entity_id] = (version, ctype, data)
    return _artwork[entity_id]


# ---- API ------------------------------------------------------------------------------------------------------
router = APIRouter(prefix="/api/sonos", tags=["sonos"])


def _viewer(request: Request, user: User) -> SonosSettings:
    s = settings_from(request.app.state.registry)
    if not role_at_least(user.role, Role(s.view_role)):
        raise HTTPException(403, detail={"code": "forbidden", "required_role": s.view_role})
    return s


def _http(exc: CommandError) -> HTTPException:
    return HTTPException(exc.status, detail={"code": exc.code, "message": str(exc)})


@router.get("/current")
async def current(request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """The listed speakers with what they play. Progress is counted forward in the browser, not polled."""
    _viewer(request, user)
    return await snapshot(db, request.app.state.registry, user)


class CommandIn(BaseModel):
    action: Action
    value: bool | float | str | None = None


@router.post("/players/{entity_id}/command", status_code=202)
async def command(entity_id: str, body: CommandIn, request: Request, user: User = Depends(current_user),
                  db: AsyncSession = Depends(get_db)) -> dict:
    """One playback control. The card follows Home Assistant's reported state, not this answer."""
    _viewer(request, user)
    try:
        return await send(db, request.app.state.registry, user, entity_id, body.action, body.value)
    except CommandError as exc:
        raise _http(exc) from exc


class Positions(BaseModel):
    positions: dict[str, FloorplanPosition | None]


@router.put("/positions")
async def set_positions(body: Positions, request: Request, user: User = Depends(current_user),
                        db: AsyncSession = Depends(get_db)) -> dict:
    """Place (or remove, with null) speakers on the RV floorplan, keyed by media player. Admins only."""
    if not role_at_least(user.role, Role.admin):
        raise HTTPException(403, detail={"code": "forbidden", "required_role": "admin"})
    reg = request.app.state.registry
    s = settings_from(reg)
    known = {sp.entity_id for sp in s.speakers}
    unknown = [k for k in body.positions if k not in known]
    if unknown:
        raise HTTPException(404, detail={"code": "not_found", "message": f"No speaker {', '.join(unknown)}."})
    speakers = [sp.model_copy(update={"floorplan": body.positions[sp.entity_id]}) if sp.entity_id in body.positions else sp
                for sp in s.speakers]
    await reg.update_settings(db, MODULE, {"speakers": [sp.model_dump(mode="json") for sp in speakers]}, user.id)
    await _broadcast()
    return {"positions": {sp.entity_id: sp.floorplan.model_dump() for sp in speakers if sp.floorplan}}


@router.get("/players/{entity_id}/artwork")
async def artwork_image(entity_id: str, request: Request, user: User = Depends(current_user),
                        db: AsyncSession = Depends(get_db)) -> Response:
    """The speaker's album artwork, fetched from Home Assistant by the server. ?v= changes with the artwork."""
    _viewer(request, user)
    try:
        version, ctype, data = await artwork(db, request.app.state.registry, entity_id)
    except CommandError as exc:
        raise _http(exc) from exc
    etag = f'"{version}"'
    fresh = request.query_params.get("v") == version
    headers = {"ETag": etag, "Cache-Control": "private, max-age=86400" if fresh else "no-cache"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return Response(data, media_type=ctype, headers=headers)


manifest = ModuleManifest(
    id=MODULE, name="Sonos", version="0.1.0",
    description="Now Playing for Sonos speakers through Home Assistant: artwork, track, playlist, Spotify source, "
                "grouped speakers, live progress and playback controls (only those each speaker supports). "
                "Never plays media, groups speakers or interferes with announcements.",
    depends_on=("control_center", HA), settings_model=SonosSettings,
    cards=[CardSpec(id="sonos.now_playing", title="Now Playing", default_order=34)],
    router=router,
)


def _reset() -> None:
    """Tests: forget in-memory state."""
    _artwork.clear()
