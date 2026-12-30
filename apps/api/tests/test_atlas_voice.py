"""Atlas voice: the renderer client, Piper fallback, and that nothing about it can hold up a critical alert.

The renderer and Home Assistant are both faked here; no test needs the real services.
"""

import asyncio
import json
import logging
import uuid
from datetime import timedelta
from functools import partial

import httpx
import pytest
from sqlalchemy import select, update

from rvcc.adapters import atlas
from rvcc.config import Settings, get_settings
from rvcc.db import db
from rvcc.modules import announcements as ann
from rvcc.modules import homeassistant as ha
from rvcc.modules.announcements import voices
from rvcc.modules.announcements.models import Delivery
from rvcc.modules.control_center.models import Alert
from rvcc.modules.homeassistant import cache as ha_cache

from .test_announcements import BEDROOM, KITCHEN, argus, dest, drain, manual, play, rows, setup, spoken  # noqa: F401

ATLAS_TOKEN = "atlas-token-value-123"
MEDIA = "http://10.100.0.11:8098"
HEX = "0123456789abcdef" * 3
GOOD = {"path": f"/clips/{HEX}.wav", "duration_seconds": 3.228, "cached": False, "ttl_seconds": 180}


class FakeRenderer:
    def __init__(self):
        self.texts: list[str] = []
        self.reply = httpx.Response(200, json=GOOD)
        self.error: Exception | None = None
        self.gate: asyncio.Event | None = None  # set: generation waits for it
        self.started = asyncio.Event()
        self.health = 200

    async def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            assert "authorization" not in request.headers
            if self.error:
                raise self.error
            return httpx.Response(self.health)
        assert (request.method, str(request.url)) == ("POST", "http://atlas-renderer:8766/v1/audio")
        self.texts.append(json.loads(request.content)["text"])
        self.started.set()
        if self.gate:
            await self.gate.wait()
        if self.error:
            raise self.error
        if request.headers["authorization"] != f"Bearer {ATLAS_TOKEN}":
            return httpx.Response(401)
        r = self.reply
        return httpx.Response(r.status_code, headers=r.headers, content=r.content)


@pytest.fixture
def token_file(tmp_path):
    f = tmp_path / "atlas_token"
    f.write_text(ATLAS_TOKEN + "\n")
    return f


@pytest.fixture
def renderer(monkeypatch, token_file):
    fake = FakeRenderer()
    s = get_settings()
    for k, v in {"atlas_enabled": True, "atlas_api_url": "http://atlas-renderer:8766", "atlas_media_url": MEDIA,
                 "atlas_token_file": str(token_file), "atlas_timeout_seconds": 15.0}.items():
        monkeypatch.setattr(s, k, v)
    monkeypatch.setattr(atlas, "AtlasClient", partial(atlas.AtlasClient, transport=httpx.MockTransport(fake.handler)))
    return fake


def adest(key="kitchen", player=KITCHEN, **over):
    return dest(key, player, voice="atlas", **{"volume": 45, **over})


async def on(admin, app, *destinations, **settings):
    await setup(admin, app, *(destinations or [adest()]), **{"atlas_enabled": True, **settings})


async def say(client, message="Dinner is ready", **body):
    ann._busy_until.clear()
    r = await client.post("/api/announcements/announce", json={"message": message, **body})
    assert r.status_code == 202, r.text
    return r.json()["deliveries"]


async def original_words(admin):
    """These tests are about the voice. What Atlas says instead is in test_atlas_personality.py."""
    assert (await admin.post("/api/modules/atlas/disable")).status_code == 200


async def finish_generating():
    await voices.wait(list(voices._tasks))


# ---- the client -------------------------------------------------------------------------------------------
async def test_client_generates_and_builds_the_address_itself(renderer):
    clip = await atlas.AtlasClient().generate("  Hello humans.  ")
    assert renderer.texts == ["Hello humans."]
    assert clip.url == f"{MEDIA}/clips/{HEX}.wav" and clip.duration_seconds == 3.228 and clip.cached is False
    assert HEX not in repr(clip)
    renderer.reply = httpx.Response(200, json={**GOOD, "cached": True})
    assert (await atlas.AtlasClient().generate("Hello humans.")).cached is True


@pytest.mark.parametrize("reply,reason", [
    (httpx.Response(401), "unauthorized"), (httpx.Response(403), "unauthorized"),
    (httpx.Response(429), "busy"), (httpx.Response(503), "busy"), (httpx.Response(500), "server_error"),
    (httpx.Response(422), "unsupported_text"), (httpx.Response(404), "invalid_response"),
    (httpx.Response(302, headers={"location": "http://evil.example/v1/audio"}), "invalid_response"),
    (httpx.Response(200, text="<html>"), "invalid_response"), (httpx.Response(200, json=[GOOD]), "invalid_response"),
    (httpx.Response(200, json={**GOOD, "pad": "x" * 5000}), "invalid_response"),
    *((httpx.Response(200, json={**GOOD, **change}), "invalid_response") for change in (
        {"duration_seconds": 0}, {"duration_seconds": -1}, {"duration_seconds": "3"}, {"duration_seconds": True},
        {"duration_seconds": 9999}, {"duration_seconds": 10 ** 400}, {"cached": "yes"}, {"cached": None},
        {"ttl_seconds": 5}, {"ttl_seconds": None})),
    (httpx.Response(200, text=json.dumps({**GOOD, "duration_seconds": float("nan")})), "invalid_response"),
    (httpx.Response(200, text=json.dumps({**GOOD, "ttl_seconds": float("inf")})), "invalid_response"),
    *((httpx.Response(200, json={**GOOD, "path": path}), "invalid_path") for path in (
        None, 5, "", "/clips/short.wav", f"/clips/{HEX.upper()}.wav", f"/clips/{HEX}.mp3", f"/clips/{HEX}.wav\n",
        f"/clips/../{HEX}.wav", f"http://evil.example/clips/{HEX}.wav", f"//evil.example/clips/{HEX}.wav",
        f"@evil.example/clips/{HEX}.wav", f"/clips/{HEX}.wav?x=1")),
])
async def test_client_refuses_anything_unexpected(renderer, reply, reason):
    renderer.reply = reply
    with pytest.raises(atlas.AtlasError) as exc:
        await atlas.AtlasClient().generate("Hello")
    assert exc.value.reason == reason
    assert len(renderer.texts) == 1  # not retried, not redirected


async def test_client_network_errors_text_limits_and_configuration(renderer, token_file, monkeypatch):
    req = httpx.Request("POST", "http://atlas-renderer:8766")
    for error, reason in ((httpx.ConnectError("refused", request=req), "offline"),
                          (httpx.ConnectTimeout("t", request=req), "offline"),
                          (httpx.ReadTimeout("t", request=req), "timeout"),
                          (httpx.RemoteProtocolError("p", request=req), "offline")):
        renderer.error = error
        with pytest.raises(atlas.AtlasError) as exc:
            await atlas.AtlasClient().generate("Hello")
        assert exc.value.reason == reason
    renderer.error = None
    n = len(renderer.texts)
    for text in ("", "   ", "x" * 301, "a\x00b", "a\nb"):
        with pytest.raises(atlas.AtlasError) as exc:
            await atlas.AtlasClient().generate(text)
        assert exc.value.reason == "unsupported_text"
    await atlas.AtlasClient().generate("x" * 300)
    for bad in (b"", b"two words", b"a\r\nX-Evil: 1", b"\xff\xfe"):
        token_file.write_bytes(bad)
        with pytest.raises(atlas.AtlasError) as exc:
            await atlas.AtlasClient().generate("Hello")
        assert exc.value.reason == "not_configured"
    token_file.write_text(ATLAS_TOKEN)
    for url in ("", "ftp://x", "http://user:pw@host", "http://host/path", "http://host?x", "http://ho st", "http://host:99999"):
        monkeypatch.setattr(get_settings(), "atlas_media_url", url)
        with pytest.raises(atlas.AtlasError) as exc:
            await atlas.AtlasClient().generate("Hello")
        assert exc.value.reason == "not_configured", url
    assert len(renderer.texts) == n + 1


def test_server_starts_whatever_the_atlas_variables_say(monkeypatch):
    s = Settings(_env_file=None)
    assert (s.atlas_enabled, s.atlas_timeout_seconds) == (False, 15.0)
    for enabled, timeout, want in (("", "", (False, 15.0)), ("maybe", "soon", (False, 15.0)), ("true", "nan", (True, 15.0)),
                                   ("TRUE", "9000", (True, 25.0)), ("1", "0", (True, 1.0))):
        monkeypatch.setenv("RVCC_ATLAS_ENABLED", enabled)
        monkeypatch.setenv("RVCC_ATLAS_TIMEOUT_SECONDS", timeout)
        s = Settings(_env_file=None)
        assert (s.atlas_enabled, s.atlas_timeout_seconds) == want


def test_home_assistant_may_only_play_clips_from_the_configured_renderer(renderer, monkeypatch):
    def check(url):
        ha._check_service("media_player", "play_media", {"entity_id": KITCHEN, "announce": True, "media_content_type": "music",
                                                         "media_content_id": url, "extra": {"volume": 45}})
    good = f"{MEDIA}/clips/{HEX}.wav"
    check(good)
    for bad in (f"http://10.100.0.12:8098/clips/{HEX}.wav", f"{MEDIA}/clips/x.wav", f"{MEDIA}/other/{HEX}.wav", good + "?a=1",
                good + "\n", f"{MEDIA}@evil/clips/{HEX}.wav", good.replace("http:", "https:"), "http://10.100.0.11/x.mp3"):
        with pytest.raises(ha.NotAllowed):
            check(bad)
    monkeypatch.setattr(get_settings(), "atlas_enabled", False)
    with pytest.raises(ha.NotAllowed):
        check(good)


# ---- speaking ---------------------------------------------------------------------------------------------
async def test_manual_announcement_speaks_with_atlas(admin, app, argus, renderer, caplog):  # noqa: F811
    await on(admin, app)
    caplog.set_level(logging.DEBUG)
    [d] = await say(admin)
    assert renderer.texts == ["Dinner is ready"]
    assert argus.calls == [("media_player", "play_media", {
        "entity_id": KITCHEN, "announce": True, "media_content_type": "music",
        "media_content_id": f"{MEDIA}/clips/{HEX}.wav", "extra": {"volume": 45}})]
    assert (d["status"], d["voice_requested"], d["voice_used"], d["voice_cached"], d["voice_reason"]) == \
        ("accepted", "atlas", "atlas", False, None)
    assert d["voice_ms"] >= 0 and d["message"] == "Dinner is ready"
    # Reserved for the clip's own length (3.2 s + start + pause), not the estimate from words.
    assert 6 < ann._busy_until["kitchen"] - ann._time.monotonic() < 7.5

    renderer.reply = httpx.Response(200, json={**GOOD, "cached": True})
    assert (await say(admin))[0]["voice_cached"] is True

    # Neither the token nor a clip address is stored, returned or logged.
    async with db.session() as s:
        stored = json.dumps([[str(v) for v in r] for r in (await s.execute(select(Delivery.__table__))).all()])
    seen = [stored, caplog.text] + [(await admin.get(p)).text for p in (
        "/api/announcements/history", "/api/announcements/spoken", "/api/announcements/status", "/api/announcements/atlas",
        "/api/modules/announcements/settings", "/api/modules")]
    for text in seen:
        assert ATLAS_TOKEN not in text and HEX not in text


@pytest.mark.parametrize("break_it,reason", [
    (lambda r: setattr(r, "error", httpx.ConnectError("refused")), "offline"),
    (lambda r: setattr(r, "error", httpx.ReadTimeout("slow")), "timeout"),
    (lambda r: setattr(r, "reply", httpx.Response(401)), "unauthorized"),
    (lambda r: setattr(r, "reply", httpx.Response(429)), "busy"),
    (lambda r: setattr(r, "reply", httpx.Response(200, text="nope")), "invalid_response"),
    (lambda r: setattr(r, "reply", httpx.Response(200, json={**GOOD, "path": "http://evil.example/a.wav"})), "invalid_path"),
    (lambda r: setattr(r, "error", RuntimeError("bug")), "error"),
])
async def test_every_failure_falls_back_to_piper_once(admin, app, argus, renderer, break_it, reason):  # noqa: F811
    await on(admin, app)
    break_it(renderer)
    [d] = await say(admin, "Leaving in 10 minutes & bring jackets?")
    assert [spoken(c) for c in argus.calls] == ["Leaving in 10 minutes & bring jackets?"]
    assert argus.calls[0][2]["extra"] == {"volume": 45}
    assert (d["status"], d["voice_requested"], d["voice_used"], d["voice_reason"], d["voice_fallback"]) == \
        ("accepted", "atlas", "piper", reason, True)
    assert d["voice_reason_text"]
    await play(app)
    assert len(argus.calls) == 1


async def test_total_timeout_and_pause_after_it(admin, app, argus, renderer, monkeypatch):  # noqa: F811
    await on(admin, app)
    monkeypatch.setattr(get_settings(), "atlas_timeout_seconds", 0.05)
    renderer.gate = asyncio.Event()  # never answers
    assert (await say(admin, "One"))[0]["voice_reason"] == "timeout"
    # The next message does not wait for the hanging renderer again; a test does try it.
    assert (await say(admin, "Two"))[0]["voice_reason"] == "paused" and renderer.texts == ["One"]
    renderer.gate = None
    ann._busy_until.clear()
    r = await admin.post("/api/announcements/destinations/kitchen/test", json={"message": "Three"})
    assert r.json()["deliveries"][0]["voice_used"] == "atlas"
    assert (await say(admin, "Four"))[0]["voice_used"] == "atlas"  # it answers again, so the pause is over


async def test_missing_token_unsupported_text_and_little_time_left(admin, app, argus, renderer, token_file):  # noqa: F811
    await on(admin, app)
    token_file.unlink()
    assert (await say(admin))[0]["voice_reason"] == "not_configured"
    token_file.write_text(ATLAS_TOKEN)
    # Too long for Atlas after cutting (300 characters and an ellipsis): Piper gets the same text, unchanged.
    await admin.put("/api/modules/announcements/settings", json={"template_manual": "{message}!"})
    n = len(renderer.texts)
    [d] = await say(admin, "x" * 300)
    assert d["voice_reason"] == "unsupported_text" and spoken(argus.calls[-1]) == d["message"] and len(renderer.texts) == n
    async with db.session() as s:
        s.add(ann._new("test", ann.Destination.model_validate(adest()), "info", "Queued a while ago", ha_cache.now()))
        await s.commit()
    await play(app, ha_cache.now() + timedelta(seconds=170))
    d = (await rows(message="Queued a while ago"))[0]
    assert (d.status, d.voice_used, d.voice_reason) == ("accepted", "piper", "short_on_time")


async def test_uncertain_home_assistant_answer_is_never_sent_twice(admin, app, argus, renderer):  # noqa: F811
    await on(admin, app)
    argus.service_status = 500
    original = argus.handler

    def quoting(request):
        r = original(request)
        if request.url.path.startswith("/api/services/"):
            return httpx.Response(500, json={"message": f"could not play {MEDIA}/clips/{HEX}.wav now"})
        return r
    argus.handler = quoting
    ha.HAClient.keywords["transport"].handler = quoting
    [d] = await say(admin)
    await play(app)
    assert len(argus.calls) == 1 and d["status"] == "failed" and d["voice_used"] == "atlas"
    assert HEX not in d["detail"] and "could not play [audio] now" in d["detail"]


# ---- critical alerts, cancelling and overtaking -------------------------------------------------------------
async def test_critical_alerts_and_reminders_use_piper_by_default(admin, app, argus, renderer):  # noqa: F811
    await on(admin, app, adest(repeat_critical=True, repeat_minutes=5), atlas_routine=True)
    await manual(admin, "Water leak", "critical")
    await play(app)
    await play(app, ha_cache.now() + timedelta(minutes=6))
    assert [spoken(c) for c in argus.calls] == ["Warning! Water leak.", "Reminder. Water leak. Please acknowledge the alert."]
    assert renderer.texts == []
    got = await rows()
    assert {(d.voice_requested, d.voice_used, d.voice_reason) for d in got} == {("atlas", "piper", "critical")}
    # Saying a critical message again does not wait for a voice either.
    ann._busy_until.clear()
    r = await admin.post(f"/api/announcements/deliveries/{got[0].id}/repeat")
    assert r.json()["deliveries"][0]["voice_reason"] == "critical" and renderer.texts == []


async def test_critical_alerts_use_atlas_when_chosen(admin, app, argus, renderer):  # noqa: F811
    await on(admin, app, adest(repeat_critical=True, repeat_minutes=5), atlas_critical=True)  # routine stays off
    await manual(admin, "Grey tank full", "critical")
    await play(app)
    await finish_generating()
    await play(app)
    later = ha_cache.now() + timedelta(minutes=6)
    await play(app, later)
    await finish_generating()
    await play(app, later)
    # The original words, although Atlas's personality is on.
    assert renderer.texts == ["Warning! Grey tank full.", "Reminder. Grey tank full. Please acknowledge the alert."]
    assert len(argus.calls) == 2 and all(c[2]["media_content_id"].startswith(MEDIA) for c in argus.calls)
    got = await rows()
    assert {(d.voice_used, d.voice_reason) for d in got} == {("atlas", None)}
    ann._busy_until.clear()
    r = await admin.post(f"/api/announcements/deliveries/{got[0].id}/repeat")
    assert r.json()["deliveries"][0]["voice_used"] == "atlas" and len(argus.calls) == 3
    assert (await admin.get("/api/announcements/atlas")).json()["critical"] is True


@pytest.mark.parametrize("problem", ["offline", "timeout"])
async def test_critical_alert_falls_back_to_piper_once(admin, app, argus, renderer, monkeypatch, problem):  # noqa: F811
    await on(admin, app, atlas_critical=True)
    if problem == "offline":
        renderer.error = httpx.ConnectError("down")
    else:
        monkeypatch.setattr(voices, "CRITICAL_SECONDS", 0.05)  # far below the renderer's own 15 seconds
        renderer.gate = asyncio.Event()
    await manual(admin, "Smoke", "critical")
    await play(app)
    await asyncio.wait_for(finish_generating(), 5)
    await play(app)
    await play(app)
    assert [spoken(c) for c in argus.calls] == ["Warning! Smoke."]
    assert (await rows())[0].voice_reason == problem


async def test_critical_clip_still_goes_before_other_messages(admin, app, argus, renderer):  # noqa: F811
    await on(admin, app, atlas_critical=True, atlas_routine=True)
    await original_words(admin)
    renderer.gate = asyncio.Event()
    await manual(admin, "Low fuel", "warning")
    await play(app)
    await manual(admin, "Smoke", "critical")
    await play(app)
    assert argus.calls == []
    renderer.gate.set()
    await finish_generating()
    await play(app)
    assert [d.message for d in await rows() if d.status == "accepted"] == ["Warning! Smoke."]
    await play(app)
    assert len(argus.calls) == 2


@pytest.mark.parametrize("kind", ["manual", "test"])
async def test_critical_alert_during_a_generation_is_sent_at_once(admin, app, argus, renderer, kind):  # noqa: F811
    await on(admin, app)
    renderer.gate = asyncio.Event()
    path = "/api/announcements/announce" if kind == "manual" else "/api/announcements/destinations/kitchen/test"
    request = asyncio.create_task(admin.post(path, json={"message": "Slow one"}))
    await asyncio.wait_for(renderer.started.wait(), 5)
    await manual(admin, "Smoke", "critical")
    await asyncio.wait_for(play(app, free=False), 5)  # the renderer has still not answered
    assert [spoken(c) for c in argus.calls] == ["Warning! Smoke."]
    queue = (await admin.get("/api/announcements/status")).json()["queue"]
    assert [(d["message"], d["generating"]) for d in queue] == [("Slow one", True)]
    # The clip arrives while the speaker still says the alert: it waits its turn, then plays once.
    renderer.gate.set()
    r = await asyncio.wait_for(request, 5)
    assert r.json()["deliveries"][0]["status"] == "queued" and len(argus.calls) == 1
    await play(app)
    assert len(argus.calls) == 2 and argus.calls[1][2]["media_content_id"].startswith(MEDIA)
    assert renderer.texts == ["Slow one"]


async def test_critical_alert_that_arrives_with_the_clip_goes_first(admin, app, argus, renderer):  # noqa: F811
    await on(admin, app)
    async with db.session() as s:
        s.add(ann._new("test", ann.Destination.model_validate(adest()), "info", "Testing", ha_cache.now()))
        await s.commit()
    await play(app)
    await finish_generating()
    await manual(admin, "Gas leak", "critical")  # a test normally has the higher priority
    await play(app)
    assert [spoken(c) for c in argus.calls] == ["Warning! Gas leak."]
    await play(app)
    assert len(argus.calls) == 2


@pytest.mark.parametrize("how", ["clear", "ack", "queue", "database"])
async def test_cancelled_during_generation_is_not_spoken(admin, app, argus, renderer, how):  # noqa: F811
    await on(admin, app, atlas_routine=True)
    a = await manual(admin, "Door open", "warning")
    renderer.gate = asyncio.Event()
    await play(app)
    assert argus.calls == [] and (await rows())[0].status == "queued"
    if how == "queue":
        assert (await admin.post("/api/announcements/queue/clear")).json() == {"cancelled": 1}
    elif how == "database":  # cleared, but its event has not been handled yet
        async with db.session() as s:
            await s.execute(update(Alert).where(Alert.id == uuid.UUID(a["id"])).values(cleared_at=ha_cache.now()))
            await s.commit()
    else:
        assert (await admin.post(f"/api/alerts/{a['id']}/{how}")).status_code == 200
        await drain()
    renderer.gate.set()
    await finish_generating()
    await play(app)
    await play(app)
    assert argus.calls == [] and (await rows())[0].status == "cancelled"
    assert voices._tasks == {}


@pytest.mark.parametrize("critical,reason", [(False, "critical"), (True, "became_critical")])
async def test_alert_that_became_critical_during_generation_uses_piper(admin, app, argus, renderer, critical, reason):  # noqa: F811
    await on(admin, app, atlas_routine=True, atlas_critical=critical)
    a = await manual(admin, "Battery hot", "warning")
    renderer.gate = asyncio.Event()
    await play(app)
    async with db.session() as s:
        await s.execute(update(Alert).where(Alert.id == uuid.UUID(a["id"])).values(severity="critical"))
        await s.commit()
    await play(app)  # does not wait for the clip any more
    assert [spoken(c) for c in argus.calls] == ["Attention. Battery hot."]
    assert (await rows())[0].voice_reason == reason
    renderer.gate.set()


async def test_turning_things_off_during_generation(admin, app, argus, renderer):  # noqa: F811
    await on(admin, app)
    renderer.gate = asyncio.Event()
    request = asyncio.create_task(admin.post("/api/announcements/announce", json={"message": "Hello"}))
    await asyncio.wait_for(renderer.started.wait(), 5)
    assert (await admin.post("/api/modules/announcements/disable")).status_code == 200
    renderer.gate.set()
    await asyncio.wait_for(request, 5)
    assert argus.calls == []


async def test_expired_clip_is_generated_again(admin, app, argus, renderer, monkeypatch):  # noqa: F811
    await on(admin, app, atlas_routine=True)
    await manual(admin, "Low fuel", "warning")
    await play(app)
    await finish_generating()
    for t in list(voices._tasks.values()):
        object.__setattr__(t.result(), "done_at", t.result().done_at - 170)  # the speaker was busy for a long time
    await play(app)
    assert argus.calls == [] and len(renderer.texts) == 2
    await finish_generating()
    await play(app)
    assert len(argus.calls) == 1


# ---- which announcements use it -----------------------------------------------------------------------------
async def test_routine_announcements_need_their_own_switch(admin, app, argus, renderer):  # noqa: F811
    await on(admin, app, adest(severities=["info", "warning", "critical"], cooldown_minutes=0))
    await original_words(admin)
    await manual(admin, "Low fuel", "warning")
    await play(app)
    async with db.session() as s:  # an automation's message: nobody typed it
        await ann.queue_text(s, "Good evening", None, kind="manual", severity="info")
    await play(app)
    assert renderer.texts == [] and [spoken(c) for c in argus.calls] == ["Attention. Low fuel.", "Good evening"]
    assert {d.voice_reason for d in await rows()} == {"routine_off"}
    await admin.put("/api/modules/announcements/settings", json={"atlas_routine": True})
    await manual(admin, "Tank is filling", "info")
    await play(app)
    await finish_generating()
    await play(app)
    assert renderer.texts == ["Tank is filling."] and argus.calls[-1][2]["media_content_id"].startswith(MEDIA)


async def test_several_speakers_with_their_own_voices(admin, app, argus, renderer):  # noqa: F811
    await on(admin, app, adest(), adest("bedroom", BEDROOM, volume=30))
    out = {d["destination_key"]: d for d in await say(admin, "Hi", destinations=["kitchen", "bedroom"])}
    assert renderer.texts == ["Hi"]  # one generation for both
    assert {k: v["voice_used"] for k, v in out.items()} == {"kitchen": "atlas", "bedroom": "atlas"}
    assert {c[2]["entity_id"]: c[2]["extra"]["volume"] for c in argus.calls} == {KITCHEN: 45, BEDROOM: 30}
    # One speaker on each voice.
    await admin.put("/api/modules/announcements/settings", json={"destinations": [adest(), dest("bedroom", BEDROOM)]})
    argus.calls.clear()
    out = {d["destination_key"]: d["voice_used"] for d in await say(admin, "Hi again")}
    assert out == {"kitchen": "atlas", "bedroom": "piper"} and len(argus.calls) == 2


async def test_quiet_hours_and_duplicates_still_apply(admin, app, argus, renderer):  # noqa: F811
    now = ha_cache.now()
    quiet = {"quiet_hours": True, "quiet_start": (now - timedelta(hours=1)).strftime("%H:%M"),
             "quiet_end": (now + timedelta(hours=1)).strftime("%H:%M")}
    await on(admin, app, adest(**quiet), adest("bedroom", BEDROOM), atlas_routine=True)
    await original_words(admin)
    a = await manual(admin, "Low battery", "warning")
    await play(app)
    await finish_generating()
    await play(app)
    assert [c[2]["entity_id"] for c in argus.calls] == [BEDROOM]
    async with db.session() as s:
        assert await ann.queue_text(s, "Again", ["bedroom"], alert=await s.get(Alert, uuid.UUID(a["id"]))) == []
    await play(app)
    assert len(argus.calls) == 1 and renderer.texts == ["Attention. Low battery."]


async def test_off_by_default_and_old_settings_keep_working(admin, app, argus, renderer, monkeypatch):  # noqa: F811
    old = dest(volume=35)  # as stored by 0.32.0: no voice
    await setup(admin, app, old)
    assert (await admin.get("/api/modules/announcements/settings")).json()["values"]["destinations"][0]["voice"] == "piper"
    [d] = await say(admin)
    assert spoken(argus.calls[0]) == "Dinner is ready" and argus.calls[0][2]["extra"] == {"volume": 35}
    assert (d["voice_requested"], d["voice_used"], d["voice_reason"]) == ("piper", "piper", None)
    # Atlas chosen for the speaker, but turned off in the settings, then on the server.
    await admin.put("/api/modules/announcements/settings", json={"destinations": [adest()]})
    assert (await say(admin))[0]["voice_reason"] == "disabled"
    await admin.put("/api/modules/announcements/settings", json={"atlas_enabled": True})
    monkeypatch.setattr(get_settings(), "atlas_enabled", False)
    [d] = await say(admin)
    assert (d["voice_reason"], d["voice_fallback"], renderer.texts) == ("disabled", False, [])


async def test_rows_from_before_the_migration(admin, app, argus):  # noqa: F811
    await setup(admin, app)
    async with db.session() as s:
        s.add(Delivery(kind="manual", destination_key="kitchen", destination_name="Kitchen", severity="info", message="Old",
                       priority=25, status="accepted", created_at=ha_cache.now(), sent_at=ha_cache.now()))
        await s.commit()
    [d] = (await admin.get("/api/announcements/history")).json()["items"]
    assert d["voice_requested"] is None and d["voice_reason_text"] is None and d["voice_fallback"] is False


# ---- status and tests ---------------------------------------------------------------------------------------
async def test_status_and_connection_test(admin, app, argus, renderer, token_file, monkeypatch, make_client):  # noqa: F811
    await on(admin, app)
    st = (await admin.get("/api/announcements/atlas")).json()
    assert (st["state"], st["renderer"], st["last_success_at"], st["last_failure"]) == ("ready", "available", None, None)
    r = (await admin.post("/api/announcements/atlas/test")).json()
    assert r["ok"] and argus.calls == [] and r["status"]["last_cached"] is False and r["status"]["last_ms"] is not None

    renderer.reply = httpx.Response(401)
    r = (await admin.post("/api/announcements/atlas/test")).json()
    assert not r["ok"] and "token" in r["detail"] and r["status"]["state"] == "problem" and r["status"]["fallback_active"]
    renderer.health = 503
    assert (await admin.get("/api/announcements/atlas")).json()["renderer"] == "unavailable"
    renderer.health, renderer.reply = 200, httpx.Response(200, json=GOOD)

    await say(admin)
    voices._reset()  # a restart: the last results come from the history
    st = (await admin.get("/api/announcements/atlas")).json()
    assert st["last_success_at"] and st["last_cached"] is False

    token_file.unlink()
    r = (await admin.post("/api/announcements/atlas/test")).json()
    assert not r["ok"] and "token file" in r["detail"]
    monkeypatch.setattr(get_settings(), "atlas_enabled", False)
    st = (await admin.get("/api/announcements/atlas")).json()
    assert (st["state"], st["renderer"]) == ("server_off", "unknown")

    await admin.post("/api/users", json={"username": "parent", "display_name": "p", "role": "adult", "password": "family-pass-1"})
    parent = await make_client("parent", "family-pass-1")
    assert (await parent.get("/api/announcements/atlas")).status_code == 403
    assert (await parent.post("/api/announcements/atlas/test")).status_code == 403
