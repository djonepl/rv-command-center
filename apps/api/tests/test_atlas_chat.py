"""Talking to Atlas: recordings, answers from live readings, sound for the browser, speakers, limits and privacy.

Home Assistant, the renderer and the speech recognition service are all faked.
"""

import asyncio
import io
import logging
import random
import wave
from datetime import UTC, datetime, timedelta
from functools import partial

import httpx
import pytest
from sqlalchemy import func, select

from rvcc.adapters import atlas as renderer_client
from rvcc.adapters import stt
from rvcc.config import get_settings
from rvcc.db import db
from rvcc.modules import announcements as ann
from rvcc.modules import atlas
from rvcc.modules.announcements.models import Delivery
from rvcc.modules.atlas import answers, chat, engine, library, speech
from rvcc.modules.atlas.models import Activity, ChatTurn, FamilyMember
from rvcc.modules.control_center import telemetry
from rvcc.modules.control_center.models import Alert
from rvcc.modules.homeassistant import cache as ha_cache
from rvcc.modules.reservations.models import Stay

from .test_atlas_voice import FakeRenderer, adest, token_file  # noqa: F401
from .test_compass import make_user
from .test_homeassistant import poll
from .test_smart_devices import BR, HATCH, MB, argus, set_state, setup  # noqa: F401

STT_TOKEN = "stt-token-value-456"
READY = {"status": "ready", "version": "1.0.0", "model": "small", "compute_type": "int8", "cpu_threads": 4, "languages": ["en", "pl"],
         "requests": 3, "last_duration_seconds": 2.5, "last_processing_seconds": 1.1, "average_processing_seconds": 1.3, "secret": "x"}


def wav(ms=100, rate=22050):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\0\0" * (rate * ms // 1000))
    return out.getvalue()


class FakeSTT:
    def __init__(self):
        self.audio, self.languages = [], []
        self.reply = httpx.Response(200, json={"text": "How much propane do we have?", "language": "en", "duration_seconds": 2.0,
                                               "processing_seconds": 1.2})
        self.health = httpx.Response(200, json=READY)
        self.gate = None

    async def handler(self, r):
        assert r.url.host == "atlas-stt"
        if r.url.path == "/health":
            assert "authorization" not in r.headers
            return httpx.Response(self.health.status_code, content=self.health.content)
        assert r.headers["authorization"] == f"Bearer {STT_TOKEN}"
        self.audio.append(r.content)
        self.languages.append(r.url.params["language"])
        if self.gate:
            await self.gate.wait()
        return httpx.Response(self.reply.status_code, content=self.reply.content)


class Renderer(FakeRenderer):
    """Also serves the clips it made."""

    def __init__(self):
        super().__init__()
        self.fetched = 0

    async def handler(self, request):
        if request.url.path.startswith("/clips/"):
            assert "authorization" not in request.headers  # the token is for generating only
            self.fetched += 1
            return httpx.Response(200, content=wav())
        return await super().handler(request)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(engine, "_rng", random.Random(3))
    chat._reset()
    ann._reset()
    yield
    chat._reset()


@pytest.fixture
def ears(monkeypatch, tmp_path):
    f = tmp_path / "stt_token"
    f.write_text(STT_TOKEN)
    fake = FakeSTT()
    monkeypatch.setattr(get_settings(), "atlas_stt_token_file", str(f))
    monkeypatch.setattr(stt, "STTClient", partial(stt.STTClient, transport=httpx.MockTransport(fake.handler)))
    return fake


@pytest.fixture
def renderer(monkeypatch, token_file):  # noqa: F811
    fake = Renderer()
    s = get_settings()
    for k, v in {"atlas_enabled": True, "atlas_api_url": "http://atlas-renderer:8766", "atlas_media_url": "http://10.100.0.11:8098",
                 "atlas_token_file": str(token_file)}.items():
        monkeypatch.setattr(s, k, v)
    monkeypatch.setattr(renderer_client, "AtlasClient", partial(renderer_client.AtlasClient, transport=httpx.MockTransport(fake.handler)))
    return fake


async def settings(admin, **values):
    r = await admin.put("/api/modules/atlas/settings", json=values)
    assert r.status_code == 200, r.text


async def ask(client, text, conversation=None, **kw):
    r = await client.post("/api/atlas/chat/ask", json={"text": text, "conversation": conversation, **kw})
    assert r.status_code == 200, r.text
    return r.json()


async def plain(admin):
    """Answers without remarks, to compare them word for word."""
    await settings(admin, intensity=0, family_names="never", chat_per_minute=60)


async def said(client, text):
    return (await ask(client, text))["turn"]["answer"]


async def send(client, body=b"sound", kind="audio/mp4", **params):
    return await client.post("/api/atlas/chat/transcribe", content=body, headers={"Content-Type": kind}, params=params)


async def write(entity, value, module="weather", at=None):
    async with db.session() as s:
        await telemetry.write(s, module, [telemetry.Reading(entity, value, observed_at=at or datetime.now(UTC))], broadcast=False)
        await s.commit()


# ---- answers from live readings -------------------------------------------------------------------------------------
async def test_water_propane_and_power(admin, app, argus):  # noqa: F811
    await setup(admin, app)
    await plain(admin)
    for q, expected in (
        ("How much fresh water do we have?", "Fresh water is empty."),
        ("How full is the gray tank?", "Gray tank one is about two thirds full. Gray tank two is empty."),
        ("How full is gray tank two?", "Gray tank two is empty."), ("Gray tank four", "I don't know a gray tank four."),
        ("How much propane do we have?", "Driver side propane tank completely full. Passenger side eighty-one percent full."),
        ("And the passenger side propane?", "Passenger side propane tank eighty-one percent full."),
        ("What's the battery voltage?", "Battery is at fourteen point one volts."),
        ("What percent is the battery?", "Battery is at fourteen point one volts. I only see the voltage. The charge in percent I do not know."),
        ("Is shore power connected?", "The inverter is not reporting its input right now, so I can't tell whether shore power is connected."),
    ):
        assert await said(admin, q) == expected
    t = (await ask(admin, "How are the tanks?"))["turn"]
    assert [f["value"] for f in t["facts"]] == ["0%", "66%", "0%", "33%", "0%"]


async def test_rooms_and_follow_ups(admin, app, argus):  # noqa: F811
    await setup(admin, app)
    await plain(admin)
    one = await ask(admin, "What's the temperature in the bedroom?")
    assert one["turn"]["answer"] == "Master bedroom is seventy-five degrees."
    assert one["turn"]["facts"] == [{"label": "Master Bedroom", "value": "75°"}]
    two = await ask(admin, "And the bunkroom?", one["conversation"])
    assert two["turn"]["answer"] == "Bunk room is seventy-four degrees." and two["conversation"] == one["conversation"]
    three = await ask(admin, "And the humidity?", one["conversation"])
    assert three["turn"]["answer"] == "Bunk room humidity is forty-one percent."
    assert await said(admin, "How warm is it in the kitchen") == "I have no temperature sensor there. I know master bedroom and bunk room."
    assert (await said(admin, "How warm is it inside?")).startswith("Master bedroom is seventy-five degrees. Bunk room seventy-four")
    # With personality, a remark that is true: the bunk room really is cooler.
    await settings(admin, intensity=100, humor="high")
    a = await ask(admin, "What's the temperature in the bedroom?")
    b = await ask(admin, "And the bunkroom?", a["conversation"])
    room, remark = b["turn"]["answer"].split("degrees. ")
    assert room == "Bunk room is seventy-four " and remark in {x[0] for x in library.LIBRARY["answer.bunk_cooler"]}


async def test_a_missing_reading_is_never_invented(admin, app, argus):  # noqa: F811
    await setup(admin, app)
    await plain(admin)
    set_state(argus, f"sensor.{MB}_temperature", "unavailable")
    set_state(argus, HATCH, "unavailable")
    await poll(app)
    assert await said(admin, "What's the temperature in the master bedroom?") == "Master bedroom sensor is not reporting."
    door = await said(admin, "Are any doors open?")
    assert "not reporting, so I don't know" in door and "closed" not in door
    async with db.session() as s:  # Home Assistant gone: old values are not presented as current
        (await ha_cache.connection(s)).consecutive_failures = 1
        await s.commit()
    for q in ("How warm is it in the bunk room", "How full is the gray tank", "Any leaks?", "Which lights are on?"):
        t = (await ask(admin, q))["turn"]
        assert t["answer"].startswith("I can't reach Home Assistant") and t["facts"] == [], t


async def test_modules_that_are_off_are_said_to_be_off(admin):
    await plain(admin)
    for m, q in (("propane", "How much propane is left"), ("weather", "What's the weather"), ("reservations", "Where are we going next")):
        await admin.post(f"/api/modules/{m}/disable")
        assert "turned off" in await said(admin, q)
    for q in ("status report", "battery", "is shore power connected", "where are we", "is the internet working", "any leaks", "which lights are on"):
        t = (await ask(admin, q))["turn"]
        assert t["facts"] == [] or q == "status report"


async def test_a_failing_module_costs_only_its_own_answer(admin, monkeypatch):
    await plain(admin)

    async def broken(a, i):
        raise RuntimeError("private detail")

    monkeypatch.setitem(answers.ANSWERS, "propane", broken)
    assert await said(admin, "How much propane is there and are there any alerts?") == "I could not read that just now. No active alerts."


async def test_doors_lights_and_alerts(admin, app, argus):  # noqa: F811
    await setup(admin, app)
    await plain(admin)
    assert await said(admin, "Are any doors open?") == "Outside kitchen hatch is closed."
    set_state(argus, HATCH, "on")
    await poll(app)
    assert (await said(admin, "Is the outside kitchen hatch closed?")).startswith("Outside kitchen hatch is open")
    assert await said(admin, "Which lights are on?") == \
        "Four lights on: kitchen ceiling, kitchen accent, porch light and desk lamp. Two lights are not reporting."
    assert await said(admin, "Is the porch light on?") == "Porch light is on."
    assert await said(admin, "Any leaks?") == "Two leak sensors are dry."
    assert await said(admin, "Any active alerts?") == "No active alerts."
    async with db.session() as s:
        s.add(Alert(key="x.y", module="x", severity="critical", title="Gray tank 1 is full (96%)", raised_at=ha_cache.now()))
        s.add(Alert(key="x.z", module="x", severity="info", title="Oil change", raised_at=ha_cache.now()))
        await s.commit()
    assert await said(admin, "Is anything wrong?") == "Two active alerts. Critical: Gray tank one is full, ninety-six percent. Oil change."


async def test_weather_internet_location(admin):
    await plain(admin)
    async with db.session() as s:
        today = datetime.now(await ann.local_tz(s)).date()  # the RV's date, which differs from UTC's in the evening
    days = [{"date": (today + timedelta(days=n)).isoformat(), "high_c": 10 + n, "low_c": n, "condition": "Light rain", "precip_pct": 60} for n in range(4)]
    await write("weather.current", {"temperature_c": 5, "condition": "Cloudy", "wind_kph": 10, "today": days[0], "forecast": days, "alerts": []})
    assert await said(admin, "What's the weather?") == \
        "Outside it is forty-one degrees, cloudy. Today light rain, high fifty, low thirty-two. Chance of rain sixty percent."
    assert await said(admin, "Will it rain tomorrow?") == "Tomorrow chance of rain sixty percent."
    friday = f"{today + timedelta(days=3):%A}"
    assert (await said(admin, f"How is the weather on {friday}?")).startswith(f"{friday} light rain, high fifty-five")
    assert "does not reach" in await said(admin, f"weather on {today + timedelta(days=5):%A}")
    assert await said(admin, "How cold is it outside?") == "Outside it is forty-one degrees."
    await write("network.status", {"active_wan": "Starlink", "failover_active": False, "wans": [{"name": "Starlink", "latency_ms": 31}]}, "network")
    assert await said(admin, "Is the internet working?") == "Internet is working, through Starlink."
    await write("location.fix", {"latitude": 39.123456, "longitude": -105.654321, "place": "Salida", "address": {"locality": "Salida", "state": "Colorado"}}, "location")
    where = (await ask(admin, "Where are we?"))["turn"]
    assert where["answer"] == "We are at Salida, Colorado." and "39.1" not in str(where) and "105" not in str(where)
    # Old readings say how old they are.
    await write("weather.current", {"temperature_c": 5, "condition": "Cloudy", "today": days[0], "forecast": days}, at=datetime.now(UTC) - timedelta(hours=9))
    assert await said(admin, "What's the weather?") == "This is from nine hours ago. Outside it was forty-one degrees, cloudy."
    assert await said(admin, "How cold is it outside?") == "I have no current outside temperature."


async def test_trips_and_maintenance(admin):
    await plain(admin)
    assert await said(admin, "Where are we going next?") == "No trips are planned."
    today = datetime.now(UTC).date()
    async with db.session() as s:
        s.add(Stay(name="Mesa Verde", arrival_date=today + timedelta(days=12), departure_date=today + timedelta(days=15), timezone="UTC"))
        s.add(Stay(name="KOA 7", arrival_date=today - timedelta(days=1), departure_date=today + timedelta(days=3), timezone="UTC"))
        await s.commit()
    leaving = f"{today + timedelta(days=3):%A}"
    assert (await said(admin, "Where are we going next?")).startswith(
        f"We stay at KOA seven until {leaving}, three more nights. Next stop is Mesa Verde. We arrive ")
    assert await said(admin, "When do we leave?") == f"We stay at KOA seven until {leaving}, three more nights."
    assert await said(admin, "Is any maintenance due?") == "No maintenance items are entered yet."


async def test_status_report_is_short_and_honest(admin, app, argus):  # noqa: F811
    await setup(admin, app)
    await plain(admin)
    t = (await ask(admin, "Give me an RV status report"))["turn"]
    assert t["answer"].startswith("Status report.") and "No current reading for" in t["answer"], t["answer"]
    assert len(t["answer"]) < 700 and any(f["label"] == "Battery" for f in t["facts"])


async def test_unknown_questions_and_commands(admin, app, argus):  # noqa: F811
    await setup(admin, app)
    await plain(admin)
    argus.calls.clear()
    unknown = {x[0] for x in library.LIBRARY["answer.unknown"]}
    assert await said(admin, "What is the capital of France?") in unknown
    for q in ("Turn off all lights", "Open the awning", "Włącz światło"):
        t = (await ask(admin, q))["turn"]
        assert t["facts"] == [] and t["answer"] in {x[0] for x in library.LIBRARY["answer.control"]}
    assert argus.calls == []  # nothing was operated


async def test_polish_questions_are_understood(admin, app, argus):  # noqa: F811
    await setup(admin, app)
    await plain(admin)
    assert await said(admin, "Jaka jest temperatura w sypialni?") == "Master bedroom is seventy-five degrees."


# ---- names ------------------------------------------------------------------------------------------------------------
async def test_the_first_answer_uses_the_name_of_the_profile(admin, make_client):
    await settings(admin, chat_per_minute=60)
    lukas = await make_user(admin, make_client, "lukas", "adult")
    async with db.session() as s:
        s.add(FamilyMember(name="Lukas", role="adult", preferences={"address_by_name": True}))
        s.add(FamilyMember(name="Rex", role="pet", preferences={}))
        await s.commit()
    a = await ask(lukas, "Any active alerts?")
    assert a["turn"]["answer"].startswith("Lukas. No active alerts.")
    assert not (await ask(lukas, "Any active alerts?", a["conversation"]))["turn"]["answer"].startswith("Lukas")
    assert not (await said(admin, "Any active alerts?")).startswith("Lukas")
    # An account linked by an admin wins over the display name, and belongs to one profile.
    me = (await admin.get("/api/auth/me")).json()
    uid = (me.get("user") or me)["id"]
    items = (await admin.post("/api/atlas/family", json={"name": "Erica", "user_id": uid})).json()["items"]
    erica = next(m for m in items if m["name"] == "Erica")
    assert erica["user_id"] == uid and (await said(admin, "Any active alerts?")).startswith("Erica.")
    items = (await admin.post("/api/atlas/family", json={"name": "Boss", "user_id": uid})).json()["items"]
    assert [m["name"] for m in items if m["user_id"]] == ["Boss"]
    assert (await admin.put(f"/api/atlas/family/{erica['id']}", json={"name": "Erica", "address_by_name": False, "user_id": uid})).status_code == 200
    assert (await said(admin, "Any active alerts?")).startswith("No active alerts.")


# ---- speech recognition -----------------------------------------------------------------------------------------------
async def test_transcribe(admin, ears, caplog):
    caplog.set_level(logging.DEBUG)
    r = await send(admin)
    assert r.status_code == 200 and r.json() == {"text": "How much propane do we have?", "language": "en", "duration_seconds": 2.0, "processing_seconds": 1.2}
    assert ears.audio == [b"sound"] and ears.languages == ["auto"]
    await send(admin, kind="video/webm;codecs=opus", language="pl")
    await settings(admin, stt_language="en")
    await send(admin, kind="audio/webm;codecs=opus")
    assert ears.languages == ["auto", "pl", "en"]
    ears.reply = httpx.Response(200, json={"text": "", "language": None, "duration_seconds": 3.0, "processing_seconds": 0.4})
    r = await send(admin)
    assert r.status_code == 200 and (r.json()["text"], r.json()["language"]) == ("", None)
    assert "propane" not in caplog.text and STT_TOKEN not in caplog.text


@pytest.mark.parametrize(("reply", "status", "code"), [
    (httpx.Response(429, json={"error": "busy"}), 429, "busy"), (httpx.Response(413, json={"error": "too_long"}), 413, "too_long"),
    (httpx.Response(422, json={"error": "invalid_audio"}), 422, "bad_audio"), (httpx.Response(503, json={"error": "not_ready"}), 503, "not_ready"),
    (httpx.Response(401, json={"error": "unauthorized"}), 503, "unauthorized"), (httpx.Response(200, content=b"<html>"), 502, "invalid_response"),
    (httpx.Response(500, json={"error": "internal", "message": "path /secret"}), 502, "server_error")])
async def test_transcribe_errors_are_explained_without_details(admin, ears, reply, status, code):
    ears.reply = reply
    r = await send(admin)
    assert (r.status_code, r.json()["detail"]["code"]) == (status, code) and "secret" not in r.text


async def test_nothing_without_signing_in(client, ears):
    assert (await send(client)).status_code == 401 and ears.audio == []
    for path in ("config", "history", "status", "voice-test", "turns/00000000-0000-0000-0000-000000000000/audio"):
        assert (await client.get(f"/api/atlas/chat/{path}")).status_code == 401, path
    assert (await client.post("/api/atlas/chat/ask", json={"text": "hi"})).status_code == 401


async def test_transcribe_refuses_what_it_should(admin, ears, make_client, monkeypatch):
    assert (await send(admin, kind="text/plain")).status_code == 415
    assert (await send(admin, b"")).status_code == 422
    monkeypatch.setattr(stt, "MAX_AUDIO_BYTES", 10)
    assert (await send(admin, b"x" * 11)).status_code == 413

    async def chunks():
        for _ in range(5):
            yield b"xxxx"

    assert (await admin.post("/api/atlas/chat/transcribe", content=chunks(), headers={"Content-Type": "audio/mp4"})).status_code == 413
    assert (await send(admin, language="fr")).status_code == 422
    assert ears.audio == []
    kid = await make_user(admin, make_client, "kid", "viewer")
    await settings(admin, chat_role="member")
    assert (await send(kid)).status_code == 403 and (await kid.post("/api/atlas/chat/ask", json={"text": "hi"})).status_code == 403
    assert (await kid.get("/api/atlas/chat/config")).json() == {"allowed": False}
    await settings(admin, stt_enabled=False)
    assert (await send(admin)).json()["detail"]["code"] == "stt_off"
    await settings(admin, chat_enabled=False)
    assert (await admin.post("/api/atlas/chat/ask", json={"text": "hi"})).json()["detail"]["code"] == "chat_off"


async def test_one_recording_at_a_time_per_person_and_limits(admin, ears, make_client):
    other = await make_user(admin, make_client, "other", "member")
    ears.gate = asyncio.Event()
    first = asyncio.create_task(send(admin))
    while not ears.audio:
        await asyncio.sleep(0.01)
    assert (await send(admin)).json()["detail"]["code"] == "busy"
    ears.gate.set()
    assert (await first).status_code == 200
    await settings(admin, chat_per_minute=2)
    assert (await send(admin)).status_code == 200
    r = await send(admin)
    assert r.status_code == 429 and r.json()["detail"]["code"] == "too_many" and int(r.headers["retry-after"]) >= 1
    assert (await send(other)).status_code == 200  # each person has their own limit


# ---- sound ------------------------------------------------------------------------------------------------------------
async def test_the_answer_as_sound_never_shows_addresses(admin, renderer, make_client, caplog):
    caplog.set_level(logging.DEBUG)
    t = (await ask(admin, "Any active alerts?"))["turn"]
    r = await admin.get(f"/api/atlas/chat/turns/{t['id']}/audio")
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav" and r.content[:4] == b"RIFF"
    assert r.headers["cache-control"] == "private, no-store"
    await admin.get(f"/api/atlas/chat/turns/{t['id']}/audio")
    assert renderer.texts == [t["answer"]] and renderer.fetched == 1  # "repeat" generates nothing
    other = await make_user(admin, make_client, "other", "admin")
    assert (await other.get(f"/api/atlas/chat/turns/{t['id']}/audio")).status_code == 404
    everything = caplog.text + str(r.headers) + (await admin.get("/api/atlas/chat/config")).text + (await admin.get("/api/atlas/chat/status")).text
    assert "10.100.0.11" not in everything and "/clips/" not in everything and "atlas-token" not in everything


async def test_no_voice_is_explained_and_the_text_stays(admin, renderer):
    t = (await ask(admin, "Any active alerts?"))["turn"]
    renderer.reply = httpx.Response(503)
    r = await admin.get(f"/api/atlas/chat/turns/{t['id']}/audio")
    assert r.status_code == 503 and r.json()["detail"]["code"] == "no_voice"
    get_settings().atlas_enabled = False
    assert "turned off" in (await admin.get("/api/atlas/chat/voice-test")).json()["detail"]["message"]


def test_long_answers_are_split_between_sentences_and_joined():
    text = "One sentence here. " * 40
    pieces = speech.split(text)
    assert all(len(p) <= speech.PIECE and p.endswith(".") for p in pieces) and " ".join(pieces) == text.strip()
    assert all(len(p) <= 50 for p in speech.split("word " * 60, 50)) and speech.split("") == []
    with wave.open(io.BytesIO(speech.join([wav(100), wav(200)]))) as w:
        assert w.getnframes() == 22050 * 3 // 10
    with pytest.raises(speech.SpeechError):
        speech.join([wav(), wav(rate=16000)])
    with pytest.raises(speech.SpeechError):
        speech.join([wav(), b"RIFF nonsense"])


async def test_answers_on_a_speaker_use_the_announcement_queue(admin, app, argus, renderer, make_client):  # noqa: F811
    from .test_announcements import setup as speakers

    await speakers(admin, app, adest(), atlas_enabled=True)
    cfg = (await admin.get("/api/atlas/chat/config")).json()
    assert [s["key"] for s in cfg["speakers"]] == ["kitchen"]
    t = (await ask(admin, "Any active alerts?"))["turn"]
    r = await admin.post(f"/api/atlas/chat/turns/{t['id']}/say", json={"destination": "kitchen"})
    assert r.status_code == 202, r.text
    async with db.session() as s:
        d = (await s.execute(select(Delivery))).scalar_one()
        assert (d.kind, d.message, d.severity) == ("manual", t["answer"], "info")
    kid = await make_user(admin, make_client, "kid", "viewer")
    assert (await kid.get("/api/atlas/chat/config")).json()["speakers"] == []
    k = (await ask(kid, "Any active alerts?"))["turn"]
    assert (await kid.post(f"/api/atlas/chat/turns/{k['id']}/say", json={"destination": "kitchen"})).status_code == 403
    assert (await admin.post(f"/api/atlas/chat/turns/{k['id']}/say", json={"destination": "kitchen"})).status_code == 404
    assert (await admin.post(f"/api/atlas/chat/turns/{t['id']}/say", json={"destination": "nowhere"})).status_code == 403


# ---- privacy ------------------------------------------------------------------------------------------------------------
async def test_conversations_are_private_and_kept_only_on_request(admin, make_client, caplog):
    caplog.set_level(logging.DEBUG)
    other = await make_user(admin, make_client, "other", "admin")
    a = await ask(admin, "Any active zebra alerts?")
    assert [t["question"] for t in (await admin.get("/api/atlas/chat/history")).json()["items"]] == ["Any active zebra alerts?"]
    assert (await other.get("/api/atlas/chat/history")).json()["items"] == []
    assert (await ask(other, "And?", a["conversation"]))["conversation"] != a["conversation"]
    async with db.session() as s:
        assert await s.scalar(select(func.count()).select_from(ChatTurn)) == 0
        assert await s.scalar(select(func.count()).select_from(Activity)) == 0
    assert "zebra" not in caplog.text and "zebra" not in (await admin.get("/api/audit")).text
    await settings(admin, chat_history_days=7)
    t = (await ask(admin, "Any active zebra alerts?"))["turn"]
    chat._conversations.clear()  # a restart
    assert [x["id"] for x in (await admin.get("/api/atlas/chat/history")).json()["items"]] == [t["id"]]
    assert (await other.get("/api/atlas/chat/history")).json()["items"] == []
    assert (await other.delete("/api/atlas/chat/history")).status_code == 204
    async with db.session() as s:
        await chat.prune(s, 7, datetime.now(UTC) + timedelta(days=6))
        assert await s.scalar(select(func.count()).select_from(ChatTurn)) == 1
        await chat.prune(s, 7, datetime.now(UTC) + timedelta(days=8))
        assert await s.scalar(select(func.count()).select_from(ChatTurn)) == 0
    await ask(admin, "Any alerts?")
    assert (await admin.delete("/api/atlas/chat/history")).status_code == 204
    assert (await admin.get("/api/atlas/chat/history")).json()["items"] == []


# ---- configuration --------------------------------------------------------------------------------------------------------
async def test_config_and_status(admin, ears, renderer, make_client):
    c = (await admin.get("/api/atlas/chat/config")).json()
    assert c["listening"] and c["voice"] and c["on_wall"] is False and c["max_seconds"] == 30
    s = (await admin.get("/api/atlas/chat/status")).json()
    assert s["stt"]["model"] == "small" and s["stt"]["average_processing_seconds"] == 1.3 and s["stt"]["problem"] is None and "secret" not in s["stt"]
    assert [(p["id"], p["usable"]) for p in s["providers"]] == [("local", True), ("openai", False), ("ollama", False)]
    ears.health = httpx.Response(503, json={"status": "loading"})
    assert "starting" in (await admin.get("/api/atlas/chat/status")).json()["stt"]["problem"]
    assert (await admin.get("/api/atlas/chat/config")).json()["listening"] is False
    kid = await make_user(admin, make_client, "kid", "adult")
    assert (await kid.get("/api/atlas/chat/status")).status_code == 403 and (await kid.get("/api/atlas/chat/voice-test")).status_code == 403


async def test_without_the_service_typing_still_works(admin):
    c = (await admin.get("/api/atlas/chat/config")).json()
    assert c["listening"] is False and "not set up" in c["listening_problem"]
    r = await send(admin)
    assert r.status_code == 503 and r.json()["detail"]["code"] == "not_configured"
    assert "alerts" in await said(admin, "Any active alerts?")
