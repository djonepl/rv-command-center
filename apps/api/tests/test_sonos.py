"""Sonos Now Playing card, against a mocked Home Assistant.

Attributes follow Home Assistant's Sonos media_player entities (media_player.kitchen_kitchen and
media_player.outside_outside, the speakers Lukas listed on 2026-12-16).
"""

import json
from datetime import UTC, datetime
from functools import partial

import httpx
import pytest

from rvcc.adapters.homeassistant import HAClient
from rvcc.modules import homeassistant as ha
from rvcc.modules import sonos
from rvcc.modules.sonos import logic

from .test_homeassistant import TOKEN, FakeArgus, argus_states, connect, poll

KITCHEN = "media_player.kitchen_kitchen"
OUTSIDE = "media_player.outside_outside"
TV = "media_player.living_room_tv"
# PAUSE SEEK VOLUME_SET VOLUME_MUTE PREVIOUS NEXT PLAY_MEDIA SELECT_SOURCE STOP CLEAR_PLAYLIST PLAY SHUFFLE REPEAT GROUPING
SONOS_FEATURES = 1 | 2 | 4 | 8 | 16 | 32 | 512 | 2048 | 4096 | 8192 | 16384 | 32768 | 262144 | 524288
PICTURE = f"/api/media_player_proxy/{KITCHEN}?token=entitytoken123&cache=abc"
JPEG = b"\xff\xd8\xff\xe0" + b"art" * 50


def player(eid, state, name, **attrs):
    now = datetime.now(UTC).isoformat()
    return {"entity_id": eid, "state": state, "last_changed": now, "last_updated": now, "last_reported": now,
            "attributes": {"friendly_name": name, "supported_features": SONOS_FEATURES, **attrs}}


def kitchen_playing(**over):
    a = dict(media_title="Harvest Moon", media_artist="Neil Young", media_album_name="Harvest Moon",
             media_playlist="Road Trip", media_duration=303, media_position=42.5,
             media_position_updated_at="2026-12-16T18:00:00.000000+00:00", entity_picture=PICTURE, source="Spotify",
             volume_level=0.37, is_volume_muted=False, shuffle=True, repeat="all",
             group_members=[KITCHEN, OUTSIDE], media_content_id="x-sonos-spotify:spotify%3atrack%3a123?sid=9&sn=7")
    a.update(over)
    return player(KITCHEN, "playing", "Kitchen", **a)


class FakeSonos(FakeArgus):
    def __init__(self):
        super().__init__(argus_states() + [
            kitchen_playing(),
            player(OUTSIDE, "playing", "Outside", media_title="Harvest Moon", media_artist="Neil Young",
                   group_members=[KITCHEN, OUTSIDE], volume_level=0.2, entity_picture=f"/api/media_player_proxy/{OUTSIDE}?token=t2&cache=abc"),
            player(TV, "playing", "Living Room TV", media_title="News", supported_features=21437),
        ])
        self.calls: list[tuple[str, str, dict]] = []
        self.images: list[str] = []

    def put(self, state):
        self.states = [s for s in self.states if s["entity_id"] != state["entity_id"]] + [state]

    def handler(self, request):
        p = request.url.path
        if request.headers.get("Authorization") != f"Bearer {TOKEN}":
            return httpx.Response(401)
        if request.method == "POST" and p.startswith("/api/services/"):
            _, _, _, domain, service = p.split("/")
            self.calls.append((domain, service, json.loads(request.content)))
            return httpx.Response(200, json=[])
        if p.startswith("/api/media_player_proxy/"):
            self.requests.append(request)
            self.images.append(str(request.url))
            return httpx.Response(200, content=JPEG, headers={"content-type": "image/jpeg"})
        return super().handler(request)


@pytest.fixture
def fake(monkeypatch):
    f = FakeSonos()
    monkeypatch.setattr(ha, "HAClient", partial(HAClient, transport=httpx.MockTransport(f.handler)))
    ha._backoff["until"] = 0.0
    sonos._reset()
    return f


async def ready(admin, app):
    await connect(admin)
    await poll(app)


async def current(c):
    r = await c.get("/api/sonos/current")
    assert r.status_code == 200, r.text
    return r.json()


# ---- pure helpers --------------------------------------------------------------------------------------------
def test_supported_features_and_values():
    s = logic.supports(SONOS_FEATURES)
    assert all(s.values())
    assert not any(logic.supports(None).values()) and not any(logic.supports(True).values())
    only = logic.supports(logic.PLAY | logic.VOLUME_SET)
    assert only["play_pause"] and only["volume_set"] and not only["seek"] and not only["next"]
    assert [logic.volume_percent(v) for v in (0, 0.374, 0.375, 1, 1.4, -1, None, "x")] == [0, 37, 38, 100, 100, 0, None, None]
    assert logic.is_spotify({"source": "Spotify"}) and logic.is_spotify({"media_content_id": "x-sonos-spotify:abc"})
    assert not logic.is_spotify({"source": "TV"}) and not logic.is_spotify({})


def test_artwork_path_never_leaves_home_assistant():
    assert logic.proxy_path(KITCHEN, PICTURE) == PICTURE
    assert logic.proxy_path(KITCHEN, "https://i.scdn.co/image/abc") == f"/api/media_player_proxy/{KITCHEN}"
    assert logic.proxy_path(KITCHEN, f"/api/media_player_proxy/{OUTSIDE}?x=1") == f"/api/media_player_proxy/{KITCHEN}"
    assert logic.proxy_path(KITCHEN, None) is None
    assert logic.artwork_version(KITCHEN, PICTURE) != logic.artwork_version(KITCHEN, PICTURE + "2")
    with pytest.raises(ha.NotAllowed):
        import asyncio
        asyncio.run(ha.media_image(None, None, KITCHEN, "/api/states"))


def test_settings_defaults_and_validation():
    s = sonos.SonosSettings()
    assert [(sp.entity_id, sp.name) for sp in s.speakers] == [(KITCHEN, "Kitchen"), (OUTSIDE, "Outside")]
    assert s.spotify_account_owner is None and s.control_role == "member"
    with pytest.raises(ValueError):
        sonos.SonosSettings(speakers=[{"entity_id": "light.kitchen", "name": "x"}])
    with pytest.raises(ValueError):
        sonos.SonosSettings(speakers=[{"entity_id": KITCHEN, "name": "a"}, {"entity_id": KITCHEN, "name": "b"}])


def test_allow_list_checks_control_values():
    ok = [("volume_set", {"volume_level": 0.5}), ("volume_mute", {"is_volume_muted": True}), ("shuffle_set", {"shuffle": False}),
          ("repeat_set", {"repeat": "one"}), ("media_seek", {"seek_position": 12.5}), ("media_play_pause", {}),
          ("media_next_track", {}), ("media_previous_track", {})]
    for service, extra in ok:
        ha._check_service("media_player", service, {"entity_id": KITCHEN, **extra})
    bad = [("volume_set", {"volume_level": 1.5}), ("volume_set", {"volume_level": True}), ("volume_set", {}),
           ("volume_mute", {"is_volume_muted": "yes"}), ("repeat_set", {"repeat": "forever"}), ("media_seek", {"seek_position": -1}),
           ("media_play_pause", {"entity_id": [KITCHEN, OUTSIDE]}), ("join", {"group_members": [OUTSIDE]}),
           ("unjoin", {}), ("select_source", {"source": "TV"}), ("turn_off", {})]
    for service, extra in bad:
        with pytest.raises(ha.NotAllowed):
            ha._check_service("media_player", service, {"entity_id": KITCHEN, **extra})


# ---- API -----------------------------------------------------------------------------------------------------
async def test_now_playing_shows_only_listed_speakers(admin, app, fake):
    await ready(admin, app)
    snap = await current(admin)
    assert [p["entity_id"] for p in snap["players"]] == [KITCHEN, OUTSIDE]  # the TV is left out
    k = snap["players"][0]
    assert (k["title"], k["artist"], k["album"], k["playlist"]) == ("Harvest Moon", "Neil Young", "Harvest Moon", "Road Trip")
    assert k["state"] == "playing" and k["duration"] == 303 and k["position"] == 42.5
    assert k["position_updated_at"].startswith("2026-12-16T18:00:00")
    assert k["volume"] == 37 and k["muted"] is False and k["shuffle"] is True and k["repeat"] == "all"
    assert k["spotify"] is True and k["source"] == "Spotify" and k["account_owner"] is None
    assert k["group"] == [{"entity_id": KITCHEN, "name": "Kitchen"}, {"entity_id": OUTSIDE, "name": "Outside"}]
    assert k["group_leader"] == KITCHEN and all(k["supports"].values())
    # The browser never sees Home Assistant's address, the entity token or the long-lived token.
    body = json.dumps(snap)
    assert "entitytoken123" not in body and TOKEN not in body and "media_player_proxy" not in body
    assert k["artwork_url"].startswith(f"/api/sonos/players/{KITCHEN}/artwork?v=")


async def test_artwork_is_proxied_and_cached(admin, app, fake):
    await ready(admin, app)
    url = (await current(admin))["players"][0]["artwork_url"]
    r = await admin.get(url)
    assert r.status_code == 200 and r.content == JPEG and r.headers["content-type"] == "image/jpeg"
    assert "max-age" in r.headers["cache-control"] and TOKEN not in str(r.headers)
    assert fake.images == [f"http://10.100.0.20{PICTURE}"]
    req = next(q for q in fake.requests if "media_player_proxy" in q.url.path)
    assert req.headers["Authorization"] == f"Bearer {TOKEN}"
    assert (await admin.get(url, headers={"If-None-Match": r.headers["etag"]})).status_code == 304
    await admin.get(url)
    assert len(fake.images) == 1  # served from the server's copy
    # A new track: a new address and a new download.
    fake.put(kitchen_playing(media_title="Old Man", entity_picture=PICTURE.replace("abc", "def")))
    await poll(app)
    url2 = (await current(admin))["players"][0]["artwork_url"]
    assert url2 != url
    assert (await admin.get(url2)).status_code == 200 and len(fake.images) == 2
    # Not a listed speaker, or no artwork: 404 (the card shows the music icon).
    assert (await admin.get(f"/api/sonos/players/{TV}/artwork?v=1")).status_code == 404
    fake.put(kitchen_playing(entity_picture=None))
    await poll(app)
    snap = await current(admin)
    assert snap["players"][0]["artwork_url"] is None
    assert (await admin.get(f"/api/sonos/players/{KITCHEN}/artwork?v=x")).status_code == 404


async def test_commands_map_to_media_player_services(admin, app, fake):
    await ready(admin, app)
    cases = [({"action": "play_pause"}, ("media_play_pause", {})), ({"action": "next"}, ("media_next_track", {})),
             ({"action": "previous"}, ("media_previous_track", {})),
             ({"action": "volume", "value": 55}, ("volume_set", {"volume_level": 0.55})),
             ({"action": "mute", "value": True}, ("volume_mute", {"is_volume_muted": True})),
             ({"action": "shuffle", "value": False}, ("shuffle_set", {"shuffle": False})),
             ({"action": "repeat", "value": "one"}, ("repeat_set", {"repeat": "one"})),
             ({"action": "seek", "value": 120}, ("media_seek", {"seek_position": 120}))]
    for body, (service, data) in cases:
        r = await admin.post(f"/api/sonos/players/{KITCHEN}/command", json=body)
        assert r.status_code == 202, r.text
        assert fake.calls[-1] == ("media_player", service, {"entity_id": KITCHEN, **data})
    n = len(fake.calls)
    for body in ({"action": "volume", "value": 120}, {"action": "seek", "value": 400}, {"action": "repeat", "value": "x"},
                 {"action": "mute", "value": "yes"}):
        assert (await admin.post(f"/api/sonos/players/{KITCHEN}/command", json=body)).status_code == 422
    assert (await admin.post(f"/api/sonos/players/{TV}/command", json={"action": "play_pause"})).status_code == 404
    assert len(fake.calls) == n


async def test_only_supported_controls_and_roles(admin, app, fake, make_client):
    fake.put(player(OUTSIDE, "paused", "Outside", supported_features=logic.PAUSE | logic.PLAY | logic.VOLUME_SET))
    await ready(admin, app)
    o = (await current(admin))["players"][1]
    assert o["supports"]["play_pause"] and o["supports"]["volume_set"] and not o["supports"]["next"] and not o["supports"]["seek"]
    r = await admin.post(f"/api/sonos/players/{OUTSIDE}/command", json={"action": "next"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_supported"
    r = await admin.post("/api/users", json={"username": "kid", "display_name": "Kid", "password": "family-pass-1", "role": "viewer"})
    assert r.status_code == 201, r.text
    kid = await make_client("kid", "family-pass-1")
    snap = await current(kid)
    assert snap["can_control"] is False and not any(snap["players"][0]["supports"].values())
    assert (await kid.post(f"/api/sonos/players/{KITCHEN}/command", json={"action": "play_pause"})).status_code == 403
    assert not fake.calls


async def test_unavailable_speaker_and_owner_field(admin, app, fake):
    fake.put(player(OUTSIDE, "unavailable", "Outside"))
    await ready(admin, app)
    r = await admin.put("/api/modules/sonos/settings", json={"spotify_account_owner": " Lukas "})
    assert r.status_code == 200, r.text
    snap = await current(admin)
    k, o = snap["players"]
    assert k["account_owner"] == "Lukas"
    assert o["available"] is False and o["group"] == [] and not any(o["supports"].values())
    assert (await admin.post(f"/api/sonos/players/{OUTSIDE}/command", json={"action": "play_pause"})).status_code == 409


async def test_state_changes_reach_screens(admin, app, fake, monkeypatch):
    await ready(admin, app)
    sent = []

    async def capture():
        sent.append(1)

    monkeypatch.setattr(sonos, "_broadcast", capture)
    await sonos._on_ha_update(None, {TV}, app.state.registry)
    assert not sent
    await sonos._on_ha_update(None, {KITCHEN}, app.state.registry)
    assert sent


async def test_speakers_can_be_placed_on_the_floorplan(admin, app, fake, make_client):
    await ready(admin, app)
    assert all(p["floorplan"] is None for p in (await current(admin))["players"])
    r = await admin.put("/api/sonos/positions", json={"positions": {KITCHEN: {"x": 27.5, "y": 62}}})
    assert r.status_code == 200, r.text
    assert r.json() == {"positions": {KITCHEN: {"x": 27.5, "y": 62.0}}}
    players = {p["entity_id"]: p for p in (await current(admin))["players"]}
    assert players[KITCHEN]["floorplan"] == {"x": 27.5, "y": 62.0} and players[OUTSIDE]["floorplan"] is None
    # Saving the speaker list from settings keeps the position.
    s = (await admin.get("/api/modules/sonos/settings")).json()["values"]
    assert (await admin.put("/api/modules/sonos/settings", json={"speakers": s["speakers"]})).status_code == 200
    assert {p["entity_id"]: p for p in (await current(admin))["players"]}[KITCHEN]["floorplan"] == {"x": 27.5, "y": 62.0}
    # Remove, unknown speakers, out-of-range positions and non-admins are refused or handled.
    assert (await admin.put("/api/sonos/positions", json={"positions": {KITCHEN: None}})).json() == {"positions": {}}
    assert (await admin.put("/api/sonos/positions", json={"positions": {"media_player.living_room_tv": {"x": 1, "y": 1}}})).status_code == 404
    assert (await admin.put("/api/sonos/positions", json={"positions": {KITCHEN: {"x": 120, "y": 1}}})).status_code == 422
    r = await admin.post("/api/users", json={"username": "mem", "display_name": "Mem", "password": "family-pass-1", "role": "member"})
    assert r.status_code == 201, r.text
    member = await make_client("mem", "family-pass-1")
    assert (await member.put("/api/sonos/positions", json={"positions": {KITCHEN: {"x": 1, "y": 1}}})).status_code == 403
