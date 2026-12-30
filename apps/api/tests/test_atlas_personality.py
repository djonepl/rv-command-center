"""Atlas's personality: the engine, the library, family profiles, OpenAI generation and its budget.

Home Assistant, the Atlas renderer and OpenAI are all faked; no test needs the internet.
"""

import asyncio
import json
import random
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import partial
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import func, select, text, update

from rvcc.adapters import openai
from rvcc.config import get_settings
from rvcc.db import db
from rvcc.modules import announcements as ann
from rvcc.modules import atlas
from rvcc.modules.announcements import voices
from rvcc.modules.announcements.models import Delivery
from rvcc.modules.atlas import ai, engine, facts, library, words
from rvcc.modules.atlas import context as ctx
from rvcc.modules.atlas import templates as tpl
from rvcc.modules.atlas.events import EVENTS, FAMILY_PLAIN, Found, identify
from rvcc.modules.atlas.models import Activity, AIRequest, AtlasState, EventType, FamilyMember, Template
from rvcc.modules.homeassistant import cache as ha_cache

from .test_announcements import BEDROOM, KITCHEN, argus, dest, drain, manual, play, rows, setup, spoken  # noqa: F401
from .test_atlas_voice import adest, finish_generating, renderer, token_file  # noqa: F401
from .test_compass import GD, compass_states
from .test_homeassistant import iso, poll, st

GREY = f"sensor.{GD}_grey_tank_1_level"
KEY = "sk-test-abcdefghijklmnop"


@pytest.fixture(autouse=True)
def fixed_choice(monkeypatch):
    monkeypatch.setattr(engine, "_rng", random.Random(7))


@pytest.fixture
def clock(monkeypatch):
    """Makes it 8 o'clock in the morning (or another hour) for the family, whatever the real time is."""
    def set_hour(hour):
        offset = hour - datetime.now(UTC).hour
        offset += 24 if offset < -12 else -24 if offset > 14 else 0
        tz = ZoneInfo(f"Etc/GMT{-offset:+d}" if offset else "UTC")

        async def local(session, registry=None):
            return tz

        monkeypatch.setattr(ann, "local_tz", local)
        return tz
    return set_hour


async def atlas_on(admin, app, *destinations, atlas_settings=None, **settings):
    await setup(admin, app, *(destinations or [adest(severities=["info", "warning", "critical"], cooldown_minutes=0)]),
                **{"atlas_enabled": True, "atlas_routine": True, **settings})
    await play(app)  # the queue worker runs every second
    if atlas_settings:
        await configure(admin, **atlas_settings)


async def configure(admin, **values):
    r = await admin.put("/api/modules/atlas/settings", json=values)
    assert r.status_code == 200, r.text


async def say_all(app):
    """Let the queue run until Atlas's clips are played."""
    for _ in range(3):
        await play(app)
        await finish_generating()
    return await play(app)


async def evaluate(admin):
    assert (await admin.post("/api/alerts/evaluate")).status_code == 204
    await drain()


async def count(model, *where):
    async with db.session() as s:
        return await s.scalar(select(func.count()).select_from(model).where(*where))


async def add(*objects):
    async with db.session() as s:
        s.add_all(objects)
        await s.commit()


def person(name, role="adult", **over):
    return FamilyMember(id=uuid.uuid4(), name=name, **{"spoken_name": "", "pronunciation": "", "role": role, "relationship": "",
                                                       "language": "en", "preferences": {"address_by_name": True}, "position": 0, **over})


# ---- the library ----------------------------------------------------------------------------------------------
def test_every_builtin_line_is_valid_and_common_events_have_variety():
    for event_id, lines in library.LIBRARY.items():
        spec = EVENTS[event_id]
        assert len(lines) >= 5, event_id
        for line in lines:
            assert tpl.problems(spec, line[0], generated=True, names=("Lukas", "Erica", "Oliver", "Owen", "Phoebe", "Memphis")) == [], line
            assert set(line[3].split() if len(line) > 3 else []) <= set(ctx.CONDITIONS)
    assert set(library.LIBRARY) == set(EVENTS)


async def test_there_is_always_something_to_say_whatever_the_settings(app):
    """Every event, with only its required values, under every extreme of the settings."""
    async with db.session() as s:
        await engine.ensure_library(s)
        every = {e: await engine.candidates(s, e) for e in EVENTS}
    for style in (tpl.Style(0, "off", "off", "off", False), tpl.Style(100, "high", "high", "high", True),
                  tpl.Style(75), tpl.Style(100, "off", "off", "off", False)):
        for e, spec in EVENTS.items():
            for repeats in (0, 1, 5):
                top = tpl.cap(style, spec.severity, repeats, True)
                needed = {k: spec.samples()[k] for k in spec.required}
                assert any(tpl.usable(t, style, top, needed, {"level_unknown"}) for t in every[e]), (e, style, repeats)


def test_words():
    assert words.spoken_name("Grey Tank 1") == "grey tank one"
    assert words.plain("About 2/3 full (66%). The sensor reports in steps.") == "About two thirds full."
    assert "sensor." not in words.plain("Reading from sensor.gd_compass_grey_tank_1_level failed")


def test_template_checks():
    grey = EVENTS["tank.grey.approaching"]
    assert tpl.problems(grey, "{tank} is {level} full.") == []
    assert "Unknown placeholder" in tpl.problems(grey, "{tank} {password}")[0]
    assert "must contain {tank}" in tpl.problems(grey, "Something is full.")[0]
    assert tpl.problems(grey, "{tank.__class__}") and tpl.problems(grey, "{tank} {") and tpl.problems(grey, " ")
    assert tpl.problems(grey, "{tank} " + "x" * 300) and tpl.problems(grey, "{tank}\nfull")
    assert "voice assistant" in tpl.problems(grey, "Alexa, {tank} is full.")[0]
    for bad in ("{tank} is 80 full", "{tank} see https://x.example", "{tank} <speak>", "Oliver filled {tank}"):
        assert tpl.problems(grey, bad, generated=True, names=("Oliver",)), bad


def test_less_character_when_it_matters():
    s = tpl.Style(75)
    assert tpl.cap(s, "recovery", 0, False) == 75 and tpl.cap(s, "warning", 0, False) == 64
    assert tpl.cap(s, "warning", 1, False) == 40 and tpl.cap(s, "warning", 2, False) == tpl.PLAIN
    assert tpl.cap(s, "info", 0, True) == 55


# ---- the acceptance test: December 26, 8:48 in the morning ---------------------------------------------------
async def grey_tank(admin, app, argus, level=66, **kw):
    argus.states += [s for s in compass_states() if "tank_1" in s["entity_id"] and "grey" in s["entity_id"] or "gateway" in s["entity_id"]
                     or "data_healthy" in s["entity_id"]]
    set_level(argus, level)
    await atlas_on(admin, app, **kw)


def set_level(argus, level):
    s = next(s for s in argus.states if s["entity_id"] == GREY)
    s.update(state=str(level), last_reported=iso(ha_cache.now()), last_updated=iso(ha_cache.now()))


async def test_grey_tank_at_8_48(admin, app, argus, renderer, clock):
    clock(8)
    await grey_tank(admin, app, argus)
    await evaluate(admin)
    (d,) = await rows()
    assert d.alert_key == "compass:tank:grey_1"
    assert d.original_message.startswith("Attention. Grey Tank 1 approaching full. About 2/3 full")
    assert d.message.startswith("Good morning, humans. Grey tank one"), d.message
    assert "The sensor reports" not in d.message and "%" not in d.message and "/" not in d.message and "sensor" not in d.message
    # The variation is picked at random. One of them gives the space left instead of the level.
    assert any(w in d.message for w in ("two thirds", "sixty-six percent", "one third of space"))
    await say_all(app)
    assert renderer.texts == [d.message]
    (d,) = await rows()
    assert (d.status, d.voice_used, d.voice_reason) == ("accepted", "atlas", None)
    # What was said and which variation it was are recorded, and the technical words stay on the dashboard.
    (a,) = (await admin.get("/api/atlas/activity")).json()["items"]
    assert a["text"] == d.message and a["event_id"] == "tank.grey.approaching" and a["spoken_at"] and a["greeting"]
    assert a["deliveries"] == [{"destination": "Kitchen", "status": "accepted", "voice": "atlas", "detail": d.detail}]
    async with db.session() as s:
        t = await s.get(Template, uuid.UUID(a["template_id"]))
        assert t.usage_count == 1 and t.last_used_at is not None
    alert = (await admin.get("/api/alerts")).json()
    assert "The sensor reports in steps." in json.dumps(alert)


async def test_the_example_sentence_from_the_request(admin, app, argus, renderer, clock, monkeypatch):
    """With that variation chosen, it is the expected announcement word for word."""
    clock(8)
    monkeypatch.setattr(engine, "choose", lambda rows, *a: next(
        (t for t in rows if t.text == "{tank} is approximately {level} full. Much washing happening, question?"), None))
    await grey_tank(admin, app, argus)
    await evaluate(admin)
    (d,) = await rows()
    assert d.message == "Good morning, humans. Grey tank one is approximately two thirds full. Much washing happening, question?"


async def test_quiet_hours_are_kept(admin, app, argus, renderer, clock):
    clock(23)
    await grey_tank(admin, app, argus)
    r = await admin.get("/api/modules/announcements/settings")
    d = {**r.json()["values"]["destinations"][0], "quiet_hours": True, "quiet_start": "22:00", "quiet_end": "07:00", "quiet_allow": "critical"}
    assert (await admin.put("/api/modules/announcements/settings", json={"destinations": [d]})).status_code == 200
    await evaluate(admin)
    (d,) = await rows()
    assert (d.status, d.detail) == ("skipped", "Quiet hours.") and d.original_message is None
    assert await count(Activity) == 0
    await say_all(app)
    assert renderer.texts == [] and argus.calls == []


async def test_piper_fallback_says_what_atlas_would_have_said(admin, app, argus, renderer, clock):
    clock(8)
    renderer.error = httpx.ConnectError("offline")
    await grey_tank(admin, app, argus)
    await evaluate(admin)
    await say_all(app)
    (d,) = await rows()
    assert (d.status, d.voice_used, d.voice_reason) == ("accepted", "piper", "offline")
    assert [spoken(c) for c in argus.calls] == [d.message] and "Grey tank one" in d.message


async def test_a_full_tank_is_critical_and_keeps_its_original_words(admin, app, argus, renderer, monkeypatch):
    async def never(*a, **k):
        raise AssertionError("the personality engine was asked about a critical alert")

    for name in ("reword", "pronounce", "spoken"):
        monkeypatch.setitem(ann._wording, name, never)
    await grey_tank(admin, app, argus, level=100)
    await evaluate(admin)
    (d,) = await rows()
    assert d.severity == "critical" and d.message.startswith("Warning! Grey Tank 1 full") and d.original_message is None
    assert [r.status for r in await play(app)] == ["accepted"]  # in the first pass
    assert renderer.texts == [] and spoken(argus.calls[0]) == d.message


async def test_reword_itself_refuses_critical():
    assert await atlas.reword(ann.WordingRequest("alert", "critical", "Water under the sink.", ha_cache.now(), {})) is None


async def test_an_alert_that_becomes_critical_while_waiting_gets_its_original_words(admin, app, argus, renderer):
    await atlas_on(admin, app)
    await manual(admin, "Outside gate is open")
    async with db.session() as s:
        await s.execute(text("UPDATE cc_alerts SET severity = 'critical'"))
        await s.execute(update(Delivery).values(severity="critical"))
        await s.commit()
    await play(app)
    (d,) = await rows()
    assert (d.message, d.original_message, d.voice_reason) == ("Attention. Outside gate is open.", None, "critical")
    assert renderer.texts == [] and spoken(argus.calls[0]) == d.message


# ---- when the original words are used ----------------------------------------------------------------------
@pytest.mark.parametrize("case", ["module_off", "personality_off", "piper_speaker", "routine_off", "engine_fails", "engine_slow",
                                  "server_off"])
async def test_original_words_when_personality_is_not_in_use(admin, app, argus, renderer, monkeypatch, case):
    speaker = [dest(severities=["warning"])] if case == "piper_speaker" else [adest()]
    await atlas_on(admin, app, *speaker, atlas_routine=case != "routine_off")
    if case == "module_off":
        assert (await admin.post("/api/modules/atlas/disable")).status_code == 200
    elif case == "personality_off":
        await configure(admin, personality=False)
    elif case == "server_off":
        monkeypatch.setattr(get_settings(), "atlas_enabled", False)
    elif case.startswith("engine"):
        async def broken(*a, **k):
            if case == "engine_slow":
                await asyncio.sleep(5)
            raise RuntimeError("boom")
        monkeypatch.setattr(engine, "compose", broken)
        monkeypatch.setattr(ann, "WORDING_SECONDS", 0.2)
    await manual(admin, "Outside gate is open")
    (d,) = await rows()
    assert (d.message, d.original_message, d.status) == ("Attention. Outside gate is open.", None, "queued")


async def test_only_atlas_speakers_change_and_two_say_the_same(admin, app, argus, renderer):
    await atlas_on(admin, app, adest(), adest("bedroom", BEDROOM), dest("office", "media_player.office"),
                   adest("bath", "media_player.bath", message_template="Hey. {title}"))
    await manual(admin, "Outside gate is open")
    said = {d.destination_key: d for d in await rows()}
    assert said["kitchen"].message == said["bedroom"].message
    assert said["office"].wording_id is None  # one of Atlas's phrases happens to equal the original words
    assert said["kitchen"].wording_id == said["bedroom"].wording_id is not None
    assert said["office"].message == "Attention. Outside gate is open."
    assert said["bath"].message == "Hey. Outside gate is open"  # that speaker's own words
    assert await count(Activity) == 1


async def test_a_persons_words_are_kept_unless_framing_is_on(admin, app, argus, renderer):
    await atlas_on(admin, app)
    async with db.session() as s:
        (d,) = await ann.queue_text(s, "Laundry is done.", None, kind="manual", severity="info", authored=True)
    assert d.message == "Laundry is done." and d.original_message is None
    await configure(admin, frame_own_messages=True)
    async with db.session() as s:
        (d,) = await ann.queue_text(s, "Laundry is done.", None, kind="manual", severity="info", authored=True)
    assert "Laundry is done." in d.message
    r = await admin.post("/api/announcements/announce", json={"message": "Typed by hand"})
    assert r.json()["deliveries"][0]["message"] == "Typed by hand"  # typed messages never change


# ---- repetition ------------------------------------------------------------------------------------------------
async def compose(event="tank.grey.approaching", now=None, tz="UTC", style=None, registry=None, values=None, **kw):
    spec = EVENTS[event]
    async with db.session() as s:
        return await engine.compose(s, registry, style or tpl.Style(), Found(event, spec), values or spec.samples(), original="Original.",
                                    now=now or datetime(2026, 12, 26, 8, 48, tzinfo=UTC), tz=ZoneInfo(tz),
                                    **{"kind": "alert", "severity": spec.severity, "greet": True, **kw})


async def test_never_one_of_the_last_three_variations(app):
    t0, used = datetime(2026, 12, 1, 12, tzinfo=UTC), []
    for i in range(40):
        said = await compose(now=t0 + timedelta(hours=13 * i))
        async with db.session() as s:
            template = (await s.get(Activity, said.activity_id)).template_id
        assert template not in used[-3:]
        used.append(template)
    assert len(set(used)) >= 6


async def test_catchphrases_do_not_pile_up(app):
    t0 = datetime(2026, 12, 1, 12, tzinfo=UTC)
    texts = [(await compose("internet.restored", now=t0 + timedelta(hours=i), kind="recovery")).text.lower() for i in range(40)]
    in_a_row = sum(any(c in a and c in b for c in ("amaze", "good, good")) for a, b in zip(texts, texts[1:], strict=False))
    assert in_a_row <= 6


async def test_repeated_warnings_get_direct(app):
    t0 = datetime(2026, 12, 26, 12, tzinfo=UTC)
    got = []
    for i in range(4):
        said = await compose(now=t0 + timedelta(minutes=20 * i), alert_key="compass:tank:grey_1")
        async with db.session() as s:
            got.append(await s.scalar(select(Template.intensity).join(Activity, Activity.template_id == Template.id)
                                      .where(Activity.id == said.activity_id)))
    assert got[1] <= 40 and got[2] <= tpl.PLAIN and got[3] <= tpl.PLAIN


async def test_still_is_only_said_the_second_time(app):
    t0 = datetime(2026, 12, 1, 12, tzinfo=UTC)
    first = [(await compose(now=t0 + timedelta(days=i), alert_key=f"a:{i}")).text for i in range(25)]
    assert not any("still" in t for t in first)
    again = [(await compose(now=t0 + timedelta(days=i, minutes=30), alert_key=f"a:{i}")).text for i in range(25)]
    assert any("still needs attention" in t for t in again)


async def test_greets_once_per_part_of_the_day_and_never_at_night(app):
    day = datetime(2026, 12, 26, tzinfo=UTC)

    async def at(hour, minute=0):
        return (await compose(now=day + timedelta(hours=hour, minutes=minute))).text

    assert (await at(8, 48)).startswith("Good morning, humans. Grey tank one")
    assert not (await at(10)).startswith("Good")
    assert (await at(14)).startswith("Good afternoon, humans.")
    assert not (await at(14, 2)).startswith("Good")
    assert not (await at(23)).startswith("Good")
    said = await compose(now=day + timedelta(days=1, hours=9), style=tpl.Style(humans=False))
    assert said.text.startswith("Good morning, everybody.") and "human" not in said.text.lower()


async def test_say_again_repeats_the_exact_words(admin, app, argus, renderer):
    await add(person("Owen", pronunciation="Oh-wen"))
    await atlas_on(admin, app)
    await manual(admin, "Owen needs a towel")
    await say_all(app)
    (d,) = await rows()
    assert "Owen" in d.message and "Oh-wen" not in d.message and "Oh-wen" in d.speech_text and renderer.texts == [d.speech_text]
    ann._busy_until.clear()
    r = await admin.post(f"/api/announcements/deliveries/{d.id}/repeat")
    assert r.status_code == 202, r.text
    await say_all(app)
    assert renderer.texts == [d.speech_text] * 2 and (await rows())[-1].message == d.message
    assert await count(Activity) == 1  # no new choice was made


async def test_recovery_words(admin, app, argus, renderer):
    await atlas_on(admin, app, adest(announce_recovery=True))
    a = await manual(admin, "Outside gate is open")
    await say_all(app)
    assert (await admin.post(f"/api/alerts/{a['id']}/clear")).status_code in (200, 204)
    await drain()
    d = (await rows(kind="recovery"))[0]
    assert d.original_message and "outside gate is open" in d.message.lower()


# ---- facts and context ------------------------------------------------------------------------------------------
def test_alerts_are_recognised():
    assert identify("compass:tank:x", "compass", "warning", tank_type="black").id == "tank.black.approaching"
    assert identify("compass:tank:x", "compass", "info", tank_type="grey", recovery=True).id == "tank.recovered"
    new = identify("starlink:thermal_throttle", "starlink", "warning")
    assert new.is_new_type and not new.private and new.chain == ["starlink.thermal_throttle", "starlink.problem"]
    rule = identify(f"rule:{uuid.uuid4()}", "alerts", "warning", title="Erica's phone left home")
    assert rule.private and rule.spec.id == "notice.warning"


async def test_context_only_holds_what_is_known_now(admin, app, argus, monkeypatch):
    async with db.session() as s:
        c = await ctx.gather(s, app.state.registry, ha_cache.now(), ZoneInfo("UTC"))
    assert not c.flags - {ctx.part_of_day(c.local)} and set(c.values) == {"time_of_day"}

    async def broken(*a):
        raise RuntimeError("no")
    monkeypatch.setattr(ctx, "SOURCES", (broken,))
    async with db.session() as s:
        assert (await ctx.gather(s, app.state.registry, ha_cache.now(), ZoneInfo("UTC"))).values["time_of_day"]


async def test_a_value_nobody_knows_is_not_spoken(app):
    async with db.session() as s:
        found, values = await facts.find(s, None, facts.AlertInfo("compass:tank:grey_1", "compass", "warning", "Grey Tank 1 approaching full",
                                                                  "About 2/3 full (66%). The sensor reports in steps."))
    assert found.id == "notice.warning" and values == {"message": "Grey Tank 1 approaching full. About two thirds full"}


async def test_new_event_types_are_remembered_and_borrow_words(admin, app, argus, renderer):
    await atlas_on(admin, app)
    info = {"key": "starlink:thermal_throttle", "module": "starlink", "severity": "warning", "title": "Starlink: thermal throttle", "detail": ""}
    for _ in range(2):
        w = await atlas.reword(ann.WordingRequest("alert", "warning", "Attention. Starlink.", ha_cache.now(), info))
        assert "thermal throttle" in w.text.lower()
    async with db.session() as s:
        et = await s.get(EventType, "starlink.thermal_throttle")
    assert et.seen == 2 and et.parent == "starlink.problem" and et.generate_after is not None
    items = (await admin.get("/api/atlas/events")).json()["items"]
    assert next(i for i in items if i["id"] == et.id)["builtin"] is False


# ---- occasions -----------------------------------------------------------------------------------------------------
async def test_shore_power_is_announced_after_it_lasted(admin, app, argus, renderer, monkeypatch):
    on = {"v": True}

    async def shore(session, registry):
        return on["v"]
    monkeypatch.setattr(ctx, "shore_power", shore)
    await atlas_on(admin, app, atlas_settings={"shore_power": True})
    t = ha_cache.now()

    async def minute(n):
        async with db.session() as s:
            return await atlas.occasions(s, app.state.registry, t + timedelta(minutes=n))

    assert await minute(0) == [] and await minute(1) == []
    on["v"] = False
    assert await minute(2) == [] and await minute(3) == []
    on["v"] = True  # only a flicker
    assert await minute(4) == []
    on["v"] = False
    assert await minute(5) == [] and await minute(6) == [] and await minute(7) == ["power.shore_lost"] and await minute(8) == []
    on["v"] = None  # unknown says nothing
    assert await minute(9) == []
    on["v"] = True  # after a long gap: remembered, not announced
    assert await minute(60) == [] and await minute(63) == []
    (d,) = await rows()
    assert d.original_message == "Shore power stopped." and d.message != d.original_message and d.severity == "warning"
    await configure(admin, shore_power=False)
    on["v"] = False
    assert await minute(64) == [] and await minute(70) == []


async def test_good_morning_once_a_day(admin, app, argus, renderer, clock):
    tz = clock(8)
    await atlas_on(admin, app, atlas_settings={"morning": True, "morning_time": "08:00"})
    base = ha_cache.now().astimezone(tz).replace(hour=8, minute=0, second=0, microsecond=0)

    async def at(**k):
        async with db.session() as s:
            return await atlas.occasions(s, app.state.registry, base + timedelta(**k))

    assert await at(minutes=-1) == [] and await at(minutes=31) == []
    assert await at(minutes=1) == ["greeting.morning"] and await at(minutes=2) == [] and await at(days=1) == ["greeting.morning"]
    d = (await rows())[0]
    assert d.original_message == "Good morning." and "morning" in d.message.lower()


async def test_occasions_are_off_until_wanted(admin, app, argus, renderer):
    v = (await admin.get("/api/modules/atlas/settings")).json()["values"]
    assert (v["shore_power"], v["morning"], v["ai_enabled"], v["frame_own_messages"]) == (False, False, False, False)
    assert (v["intensity"], v["humor"], v["curiosity"], v["enthusiasm"], v["ai_monthly_budget_usd"]) == (75, "moderate", "high", "high", 5.0)


# ---- the API: library ------------------------------------------------------------------------------------------------
async def test_library_admin(admin, app, argus, renderer):
    items = (await admin.get("/api/atlas/templates", params={"event_id": "tank.grey.approaching"})).json()["items"]
    assert len(items) >= 5 and all(t["source"] == "builtin" and t["status"] == "approved" for t in items)
    first = items[0]
    url = f"/api/atlas/templates/{first['id']}"
    assert (await admin.patch(url, json={"text": "No tank here"})).status_code == 422
    r = await admin.patch(url, json={"text": "{tank} looks {level} full.", "enabled": False})
    assert r.json()["edited"] is True and r.json()["example"] == "Grey tank one looks two thirds full."
    assert (await admin.delete(url)).status_code == 409  # built in
    # An update of RVCC keeps the edited text.
    async with db.session() as s:
        await s.execute(update(Template).values(builtin_hash="old"))
        await s.commit()
        await engine.ensure_library(s)
        t = await s.get(Template, uuid.UUID(first["id"]))
        assert t.text == "{tank} looks {level} full." and t.enabled is False
    assert (await admin.post("/api/atlas/templates/restore", json={})).json() == {"restored": 1}
    assert next(t for t in (await admin.get("/api/atlas/templates", params={"event_id": first["event_id"]})).json()["items"]
                if t["id"] == first["id"])["text"] == first["text"]
    # Own variations.
    body = {"event_id": "tank.grey.approaching", "text": "{tank}: {level}, humans.", "intensity": 40, "conditions": ["cold"]}
    own = (await admin.post("/api/atlas/templates", json=body)).json()
    assert own["source"] == "custom" and own["status"] == "approved"
    assert (await admin.post("/api/atlas/templates", json={**body, "conditions": ["nope"]})).status_code == 422
    assert (await admin.post("/api/atlas/templates", json={**body, "event_id": "nope"})).status_code == 404
    assert (await admin.post(f"/api/atlas/templates/{own['id']}/review", json={"approve": True})).status_code == 409
    assert (await admin.delete(f"/api/atlas/templates/{own['id']}")).status_code == 204
    p = (await admin.post("/api/atlas/preview", json={"event_id": "tank.grey.approaching", "text": "{tank} {x}"})).json()
    assert p["problems"] and p["text"].startswith("Grey tank one")


async def test_listen_to_a_sample(admin, app, argus, renderer):
    await atlas_on(admin, app, atlas_routine=False)
    ann._busy_until.clear()
    r = await admin.post("/api/atlas/listen", json={"event_id": "tank.grey.approaching", "text": "{tank} is {level} full."})
    assert r.status_code == 202, r.text
    await say_all(app)
    assert renderer.texts == ["Grey tank one is two thirds full."]
    (d,) = await rows()
    assert (d.kind, d.voice_used) == ("test", "atlas")


async def test_status_explains_what_is_missing(admin, app, argus, renderer):
    s = (await admin.get("/api/atlas/status")).json()
    assert s["active"] is False and "Announcements module" in s["problem"]
    await atlas_on(admin, app, atlas_routine=False)
    assert "Atlas only speaks typed messages" in (await admin.get("/api/atlas/status")).json()["problem"]
    await admin.put("/api/modules/announcements/settings", json={"atlas_routine": True})
    s = (await admin.get("/api/atlas/status")).json()
    assert s["active"] is True and s["problem"] is None and s["speakers"] == ["Kitchen"]
    c = (await admin.get("/api/atlas/context")).json()
    assert any(f["group"] == "Time" for f in c["facts"])


async def test_only_admins_manage_atlas(admin, app, argus, renderer, make_client):
    await admin.post("/api/users", json={"username": "kid", "display_name": "Kid", "password": "family-pass-1", "role": "member"})
    kid = await make_client("kid", "family-pass-1")
    for path in ("status", "context", "events", "templates", "family", "activity", "intelligence"):
        assert (await kid.get(f"/api/atlas/{path}")).status_code == 403, path
    for path, body in (("templates", {"event_id": "x", "text": "x"}), ("templates/generate", {"event_id": "tank.recovered"}),
                       ("templates/restore", {}), ("listen", {"event_id": "x", "text": "x"}), ("family", {"name": "x"}),
                       ("intelligence/test", {})):
        assert (await kid.post(f"/api/atlas/{path}", json=body)).status_code == 403, path


# ---- the family ---------------------------------------------------------------------------------------------------------
async def test_family_profiles_and_messages(admin, app, argus, renderer):
    for name, role in (("Oliver", "child"), ("Owen", "child"), ("Phoebe", "pet")):
        r = await admin.post("/api/atlas/family", json={"name": name, "role": role})
        assert r.status_code == 201, r.text
    people = {m["name"]: m for m in r.json()["items"]}
    assert list(people) == ["Oliver", "Owen", "Phoebe"]
    body = {k: v for k, v in people["Owen"].items() if k != "id"}
    assert (await admin.put(f"/api/atlas/family/{people['Owen']['id']}", json={**body, "pronunciation": "Oh-wen"})).status_code == 200
    assert (await admin.post("/api/atlas/family", json={"name": "{x}"})).status_code == 422
    await atlas_on(admin, app, adest(), dest("office", "media_player.office"))
    assert len((await admin.get("/api/atlas/family-messages")).json()["messages"]) == len(FAMILY_PLAIN)

    async def send(**body):
        ann._busy_until.clear()
        r = await admin.post("/api/atlas/family-messages", json=body)
        assert r.status_code == 202, r.text
        return {d["destination_key"]: d["message"] for d in r.json()["deliveries"]}

    said = await send(message="family.dinner", people=[people["Oliver"]["id"], people["Owen"]["id"]])
    assert said["kitchen"].startswith("Oliver. Owen. ") and said["office"] == "Oliver. Owen. Dinner is ready."
    d = (await rows(destination_key="kitchen"))[0]
    assert d.speech_text.startswith("Oliver. Oh-wen. ")
    assert (await send(message="family.dinner"))["office"] == "Humans. Dinner is ready."
    await configure(admin, humans=False, family_names="never")
    assert (await send(message="family.dinner", people=[people["Oliver"]["id"]]))["office"] == "Everybody. Dinner is ready."
    assert (await admin.post("/api/atlas/family-messages", json={"message": "tank.recovered"})).status_code == 404
    assert len((await admin.delete(f"/api/atlas/family/{people['Phoebe']['id']}")).json()["items"]) == 2


# ---- OpenAI -----------------------------------------------------------------------------------------------------------------
class FakeOpenAI:
    def __init__(self):
        self.requests: list[dict] = []
        self.texts = ["{problem}. Dish has trouble. I observe closely.", "Humans. Dish reports {problem}. Curious."]
        self.usage = {"input_tokens": 900, "output_tokens": 700}
        self.status, self.error, self.gate = 200, None, None

    async def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.openai.com" and request.headers["authorization"] == f"Bearer {KEY}"
        if request.method == "GET":
            return httpx.Response(self.status, json={"id": "x"})
        self.requests.append(json.loads(request.content))
        if self.gate:
            await self.gate.wait()
        if self.error:
            raise self.error
        if self.status != 200:
            return httpx.Response(self.status, json={"error": {"message": f"bad key {KEY}"}})
        out = {"variations": [t if isinstance(t, dict) else {"text": t, "intensity": 60, "traits": ["curiosity"]} for t in self.texts]}
        return httpx.Response(200, json={"status": "completed", "usage": self.usage, "output": [
            {"type": "reasoning"}, {"type": "message", "content": [{"type": "output_text", "text": json.dumps(out)}]}]})


@pytest.fixture
def cloud(monkeypatch, tmp_path):
    fake = FakeOpenAI()
    transport = httpx.MockTransport(fake.handler)
    monkeypatch.setattr(openai, "generate", partial(openai.generate, transport=transport))
    monkeypatch.setattr(openai, "check", partial(openai.check, transport=transport))
    monkeypatch.setattr(get_settings(), "openai_api_key_file", str(tmp_path / "none"))
    monkeypatch.setattr(ai, "_one_at_a_time", asyncio.Lock())
    return fake


async def ai_on(admin, **more):
    await configure(admin, ai_enabled=True, openai_api_key=KEY, **more)


async def generate(admin, event="starlink.problem", **more):
    return await admin.post("/api/atlas/templates/generate", json={"event_id": event, **more})


async def test_generated_templates_wait_for_approval(admin, app, argus, renderer, cloud):
    await ai_on(admin)
    cloud.texts += ["No placeholder at all.", "{problem} for 5 hours.", "{problem}. Dish has trouble! I observe closely.", "{nope}"]
    r = await generate(admin)
    assert r.status_code == 200, r.text
    created = r.json()["created"]
    assert [t["status"] for t in created] == ["pending", "pending"] and len(r.json()["rejected"]) == 3  # the sixth is over the limit
    async with db.session() as s:
        assert not [t for t in await engine.candidates(s, "starlink.problem") if t.source == "ai"]  # never spoken yet
    for t, yes in zip(created, (True, False), strict=True):
        assert (await admin.post(f"/api/atlas/templates/{t['id']}/review", json={"approve": yes})).status_code == 200
    async with db.session() as s:
        assert [str(t.id) for t in await engine.candidates(s, "starlink.problem") if t.source == "ai"] == [created[0]["id"]]
    i = (await admin.get("/api/atlas/intelligence")).json()
    assert i["ready"] and i["requests_month"] == 1 and i["generated_templates"] == 2 and i["pending"] == 0 and i["last_success_at"]
    # 900 * 0.10 + 700 * 0.50 per million, plus the safety margin
    assert i["spent_usd"] == pytest.approx(0.000484, abs=2e-6) and i["by_model"][0]["model"] == "gpt-6-luna"
    assert i["remaining_usd"] == pytest.approx(5 - i["spent_usd"])


async def test_openai_is_told_nothing_private(admin, app, argus, renderer, cloud):
    """Everything that leaves the server, compared with what is allowed to."""
    await add(person("Lukas"), person("Phoebe", "pet"))
    await add(Template(id=uuid.uuid4(), event_id="starlink.problem", category="internet", severity="warning", text="{problem}, says Lukas in Moab.",
                       placeholders=["problem"], traits=[], conditions=[], intensity=30, language="en", enabled=True, status="approved",
                       source="custom", edited=False, usage_count=0))
    await ai_on(admin)
    await atlas_on(admin, app)
    await manual(admin, "Secret gate code 4711")
    assert (await generate(admin)).status_code == 200
    (sent,) = cloud.requests
    assert set(sent) == {"model", "store", "max_output_tokens", "reasoning", "input", "text"} and sent["store"] is False
    assert sent["input"][0]["content"] == ai.INSTRUCTIONS and sent["text"]["format"]["schema"] == ai.SCHEMA and sent["text"]["format"]["strict"]
    allowed = {library_line[0] for library_line in library.LIBRARY["starlink.problem"]}
    prompt = sent["input"][1]["content"]
    assert {line[2:] for line in prompt.split("Existing texts:\n")[1].splitlines()} <= allowed
    whole = json.dumps(sent)
    for private in ("Lukas", "Phoebe", "Moab", "4711", KEY, "sensor.", "10.100", "djonepl"):
        assert private not in whole


async def test_a_persons_event_needs_a_neutral_description(admin, app, argus, renderer, cloud):
    await add(person("Erica"), EventType(id="rule.abcd1234", parent="notice.warning", label="Erica's phone left home", private=True,
                                         first_seen_at=ha_cache.now(), last_seen_at=ha_cache.now(), seen=1))
    await ai_on(admin)
    cloud.texts = ["{message}. I noticed."]
    r = await generate(admin, "rule.abcd1234")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "needs_description"
    for private in ("Erica left", "at 38.5733, -109.5498", "mail a@b.example", "watch sensor.erica_phone", "host 10.100.0.20"):
        r = await generate(admin, "rule.abcd1234", description=private)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "private", private
    assert cloud.requests == []
    assert (await generate(admin, "rule.abcd1234", description="A phone left the camp site.")).status_code == 200
    assert "Erica" not in json.dumps(cloud.requests)


async def test_nothing_is_generated_without_key_price_or_switch(admin, app, cloud):
    async def why():
        i = (await admin.get("/api/atlas/intelligence")).json()
        r = await generate(admin)
        assert r.status_code == 409 and r.json()["detail"]["code"] == i["blocked"]["code"]
        return i["blocked"]["code"]

    assert await why() == "off"
    await configure(admin, ai_enabled=True)
    assert await why() == "no_key"
    await configure(admin, openai_api_key=KEY, ai_model="gpt-9-new")
    assert await why() == "no_price"
    await configure(admin, ai_prices={"gpt-9-new": {"input": 1, "output": 4}}, ai_daily_requests=0)
    assert await why() == "daily_limit"
    await configure(admin, ai_daily_requests=5, ai_monthly_budget_usd=0)
    assert await why() == "budget"
    await configure(admin, ai_monthly_budget_usd=0.001)  # some money, but not enough for the worst case
    r = await generate(admin)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "budget"
    assert cloud.requests == [] and await count(AIRequest) == 0
    await configure(admin, ai_monthly_budget_usd=1)
    assert (await generate(admin)).status_code == 200


async def test_concurrent_reservations_never_exceed_the_budget(app):
    s = atlas.AtlasSettings(ai_monthly_budget_usd=1, ai_daily_requests=100)

    async def take():
        async with db.session() as session:
            return await ai.reserve(session, s, model="m", event_id="e", trigger="manual", amount=Decimal("0.3"), now=ha_cache.now())

    got = await asyncio.gather(*(take() for _ in range(8)), return_exceptions=True)
    assert sum(isinstance(g, uuid.UUID) for g in got) == 3
    assert all(isinstance(g, uuid.UUID) or isinstance(g, ai.Blocked) for g in got)
    async with db.session() as session:
        assert await ai.spent(session, ai.month_of(ha_cache.now())) == Decimal("0.9")
    s = s.model_copy(update={"ai_monthly_budget_usd": 100, "ai_daily_requests": 5})
    got = await asyncio.gather(*(take() for _ in range(8)), return_exceptions=True)
    assert await count(AIRequest) == 5


async def test_a_new_month_starts_at_zero(admin, app, cloud):
    last = ha_cache.now() - timedelta(days=35)
    await add(AIRequest(id=uuid.uuid4(), at=last, month=ai.month_of(last), day=ai.day_of(last), model="m", event_id="e", trigger="auto",
                        status="done", reserved_usd=5, cost_usd=5, templates=0))
    await ai_on(admin)
    i = (await admin.get("/api/atlas/intelligence")).json()
    assert i["ready"] and i["spent_usd"] == 0
    assert (ai.month_of(datetime(2026, 12, 31, 23, 59, tzinfo=UTC)), ai.month_of(datetime(2027, 1, 1, tzinfo=UTC))) == ("2026-12", "2027-01")


@pytest.mark.parametrize("problem,status,counted", [
    (("status", 401), "failed", False), (("status", 429), "failed", False), (("status", 500), "unknown", True),
    (("error", httpx.ConnectError("x")), "failed", False), (("error", httpx.ReadTimeout("x")), "unknown", True),
    (("texts", None), "failed", True)])
async def test_failures_are_counted_conservatively(admin, app, cloud, caplog, problem, status, counted):
    await ai_on(admin)
    setattr(cloud, *problem) if problem[0] != "texts" else None
    if problem[0] == "texts":  # paid for, but unusable
        real = cloud.handler

        async def cut_off(request):
            r = await real(request)
            return httpx.Response(200, json={**json.loads(r.content), "status": "incomplete"})
        openai.generate.keywords["transport"].handler = cut_off
    r = await generate(admin)
    assert r.status_code == 502 and KEY not in r.text and KEY not in caplog.text
    assert len(cloud.requests) == 1  # never retried by itself
    async with db.session() as s:
        row = (await s.execute(select(AIRequest))).scalar_one()
        assert row.status == status and KEY not in (row.error or "")
        assert (await ai.spent(s, row.month) > 0) is counted


def test_estimate_covers_the_real_cost():
    p = ai.price(atlas.AtlasSettings(), ai.DEFAULT_MODEL)
    body = openai.request_body(model="m", instructions=ai.INSTRUCTIONS, prompt=ai.build_prompt(EVENTS["tank.grey.approaching"], "x", 5, []),
                               schema=ai.SCHEMA, schema_name="a", max_output_tokens=ai.MAX_OUTPUT_TOKENS)
    worst = openai.Usage(len(json.dumps(body)) // 3, ai.MAX_OUTPUT_TOKENS, len(json.dumps(body)) // 3)
    assert ai.cost(p, worst) <= ai.estimate(p, body) < Decimal("0.01")


async def test_background_generation_once_per_new_event_type(admin, app, argus, renderer, cloud):
    now = ha_cache.now()
    await add(EventType(id="starlink.thermal_throttle", parent="starlink.problem", label="Starlink: thermal throttle", private=False,
                        first_seen_at=now, last_seen_at=now, seen=1, generate_after=now - timedelta(minutes=1)),
              EventType(id="rule.abcd1234", parent="notice.warning", label="Erica left", private=True, first_seen_at=now, last_seen_at=now, seen=1))
    job = SimpleNamespace(registry=app.state.registry)
    await atlas.ai_job(job)
    assert cloud.requests == []  # off by default
    await ai_on(admin)
    cloud.status = 500
    await atlas.ai_job(job)
    await atlas.ai_job(job)
    assert len(cloud.requests) == 1  # an error waits hours before the next try
    cloud.status = 200
    async with db.session() as s:
        await s.execute(update(EventType).values(generate_after=now - timedelta(minutes=1)))
        await s.commit()
    await atlas.ai_job(job)
    await atlas.ai_job(job)
    assert len(cloud.requests) == 2 and await count(Template, Template.source == "ai", Template.status == "pending") == 2


async def test_announcements_never_wait_for_openai(admin, app, argus, renderer, cloud):
    """While a request hangs, an announcement is worded and spoken, with no cloud call of its own."""
    await ai_on(admin)
    await atlas_on(admin, app)
    cloud.gate = asyncio.Event()
    hanging = asyncio.create_task(generate(admin))
    while not cloud.requests:
        await asyncio.sleep(0.01)
    await manual(admin, "Outside gate is open")
    await say_all(app)
    (d,) = await rows()
    assert d.voice_used == "atlas" and d.original_message and len(cloud.requests) == 1
    cloud.gate.set()
    assert (await hanging).status_code == 200


async def test_key_is_never_returned_and_the_file_wins(admin, app, cloud, tmp_path, monkeypatch):
    await ai_on(admin)
    pages = [await admin.get(p) for p in ("/api/modules/atlas/settings", "/api/modules", "/api/atlas/intelligence", "/api/atlas/status")]
    assert all(r.status_code == 200 and KEY not in r.text for r in pages)
    assert pages[2].json()["key_source"] == "app"
    assert (await admin.post("/api/atlas/intelligence/test")).json()["ok"] is True and cloud.requests == []
    cloud.status = 401
    r = (await admin.post("/api/atlas/intelligence/test")).json()
    assert r["ok"] is False and KEY not in r["detail"]
    f = tmp_path / "key"
    f.write_text(KEY + "\n")
    monkeypatch.setattr(get_settings(), "openai_api_key_file", str(f))
    assert (await admin.get("/api/atlas/intelligence")).json()["key_source"] == "file"


async def test_old_activity_is_removed(admin, app, monkeypatch):
    await compose(now=ha_cache.now() - timedelta(days=100))
    await compose(now=ha_cache.now())
    atlas._pruned["day"] = ""
    await atlas.minute_job(SimpleNamespace(registry=app.state.registry))
    assert await count(Activity) == 1
