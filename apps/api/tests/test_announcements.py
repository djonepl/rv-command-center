"""Announcements module: spoken alerts on Home Assistant speakers, against a mocked Home Assistant.

Only simulated Home Assistant here. A 200 from Home Assistant means it accepted the playback request.
"""

import json
import uuid
from datetime import datetime, timedelta
from functools import partial
from urllib.parse import unquote
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import select

from rvcc.adapters.homeassistant import HAClient
from rvcc.core.events import Event, dispatcher
from rvcc.core.models import OutboxEvent
from rvcc.db import db
from rvcc.modules import announcements as ann
from rvcc.modules import homeassistant as ha
from rvcc.modules.announcements import logic
from rvcc.modules.announcements.models import Delivery
from rvcc.modules.homeassistant import cache as ha_cache

from .test_homeassistant import TOKEN, FakeArgus, argus_states, connect, poll, st

KITCHEN = "media_player.kitchen_kitchen"
BEDROOM = "media_player.bedroom_sonos"
GRAY = "sensor.gray_water_tank"


class FakeSpeakers(FakeArgus):
    """Home Assistant with two Sonos speakers, Piper TTS and a gray tank sensor; records service calls."""

    def __init__(self):
        super().__init__(argus_states() + [
            st(KITCHEN, "playing", name="Kitchen"), st(BEDROOM, "idle", name="Bedroom"),
            st("tts.piper", "unknown", name="Piper"), st(GRAY, 95, "%", None, "Gray water tank"),
        ])
        self.calls: list[tuple[str, str, dict]] = []
        self.service_status = 200

    def handler(self, request):
        if request.method == "POST" and request.url.path.startswith("/api/services/"):
            if request.headers.get("Authorization") != f"Bearer {TOKEN}":
                return httpx.Response(401)
            _, _, _, domain, service = request.url.path.split("/")
            self.calls.append((domain, service, json.loads(request.content)))
            if self.status != 200:
                return httpx.Response(self.status)
            if self.service_status != 200:
                return httpx.Response(self.service_status, json={"message": "Sonos is offline"})
            return httpx.Response(200, json=[])
        return super().handler(request)


@pytest.fixture
def argus(monkeypatch):
    fake = FakeSpeakers()
    monkeypatch.setattr(ha, "HAClient", partial(HAClient, transport=httpx.MockTransport(fake.handler)))
    ha._backoff["until"] = 0.0
    ann._reset()
    ann._queue_lock = __import__("asyncio").Lock()
    monkeypatch.setattr(ann, "local_tz", _utc)
    return fake


async def _utc(session, registry=None):
    return ZoneInfo("UTC")


def dest(key="kitchen", player=KITCHEN, **over):
    return {"key": key, "name": key.title(), "media_player": player, "tts_entity": "tts.piper", "volume": 40,
            "severities": ["warning", "critical"], "cooldown_minutes": 10, **over}


async def setup(admin, app, *destinations, **settings):
    await connect(admin)
    await poll(app)
    r = await admin.post("/api/modules/announcements/enable")
    assert r.status_code == 200, r.text
    r = await admin.put("/api/modules/announcements/settings",
                        json={"destinations": list(destinations) or [dest()], **settings})
    assert r.status_code == 200, r.text
    await drain()


async def drain():
    dispatcher._session_factory = db.sessionmaker
    while await dispatcher.drain():
        pass


async def play(app, now=None, free=True):
    if free:
        ann._busy_until.clear()
    async with db.session() as s:
        return await ann.process_queue(s, app.state.registry, now)


async def manual(admin, title, severity="warning", detail=""):
    r = await admin.post("/api/alerts/manual", json={"title": title, "severity": severity, "detail": detail})
    assert r.status_code == 201, r.text
    await drain()
    return r.json()


async def rows(**where) -> list[Delivery]:
    async with db.session() as s:
        q = select(Delivery).order_by(Delivery.created_at, Delivery.priority.desc())
        for k, v in where.items():
            q = q.where(getattr(Delivery, k) == v)
        return list((await s.execute(q)).scalars().all())


def spoken(call) -> str:
    return unquote(call[2]["media_content_id"].split("message=", 1)[1])


# ---- pure logic -------------------------------------------------------------------------------------------
def test_media_id_encodes_any_text():
    text = "Attention. Gray tank 95% & rising? #2 / café"
    url = logic.build_media_id("tts.piper", text)
    assert url.startswith("media-source://tts/tts.piper?message=")
    assert " " not in url and "&" not in url.split("message=")[1] and "#" not in url and "?" not in url.split("?", 1)[1]
    assert logic.parse_media_id(url) == ("tts.piper", text)
    assert logic.MEDIA_ID.match(logic.build_media_id("tts.piper", "Hi", "en_US"))
    with pytest.raises(ValueError):
        logic.build_media_id("tts.piper/../x", "Hi")
    assert logic.parse_media_id("http://evil/x.mp3") is None


def test_templates():
    v = {"title": "Gray water tank: 95%", "detail": "", "severity": "warning"}
    assert logic.render("Attention. {title}. {detail}", v) == "Attention. Gray water tank: 95%."
    assert logic.render("{title}. {detail}", {**v, "detail": "95% is at or above 90%"}) == \
        "Gray water tank: 95%. 95% is at or above 90%"
    assert logic.render("{title.__class__} {nope}", v) == "{title.__class__}"  # nothing is evaluated
    assert logic.render("a\x00b\n\nc", {}) == "a b c"
    assert len(logic.render("{title}", {"title": "word " * 200})) <= logic.MAX_TEXT + 1
    with pytest.raises(ValueError):
        logic.check_template("Hello {name}")


@pytest.mark.parametrize("hhmm,start,end,quiet", [
    ("23:30", "22:00", "07:00", True), ("02:00", "22:00", "07:00", True), ("06:59", "22:00", "07:00", True),
    ("07:00", "22:00", "07:00", False), ("21:59", "22:00", "07:00", False), ("12:00", "22:00", "07:00", False),
    ("13:00", "12:00", "14:00", True), ("14:00", "12:00", "14:00", False), ("03:00", "05:00", "05:00", False),
    ("00:00", "22:00", "07:00", True),
])
def test_quiet_hours_across_midnight(hhmm, start, end, quiet):
    h, m = map(int, hhmm.split(":"))
    assert logic.in_quiet_hours(datetime(2026, 12, 16, h, m), start, end) is quiet


def test_quiet_rules_and_priorities():
    night = datetime(2026, 12, 16, 2, 0)
    assert logic.quiet_blocks(night, True, "22:00", "07:00", "critical", "warning", "alert")
    assert not logic.quiet_blocks(night, True, "22:00", "07:00", "critical", "critical", "alert")
    assert not logic.quiet_blocks(night, True, "22:00", "07:00", "critical", "critical", "repeat")
    assert logic.quiet_blocks(night, True, "22:00", "07:00", "none", "critical", "alert")
    assert logic.quiet_blocks(night, True, "22:00", "07:00", "critical", "info", "recovery")
    assert not logic.quiet_blocks(night, True, "22:00", "07:00", "none", "info", "manual")
    assert not logic.quiet_blocks(night, False, "22:00", "07:00", "none", "warning", "alert")
    order = ["test", "critical", "repeat", "warning", "manual", "info", "recovery"]
    ps = [logic.priority(k if k in ("test", "repeat", "manual", "recovery") else "alert", k) for k in order]
    assert ps == sorted(ps, reverse=True)
    now = datetime(2026, 12, 16, 12)
    assert logic.cooldown_active(now - timedelta(minutes=5), now, 10)
    assert not logic.cooldown_active(now - timedelta(minutes=11), now, 10)
    assert not logic.cooldown_active(now, now, 0)
    assert logic.repeat_due(now - timedelta(minutes=5), now, 5, 0, 3)
    assert not logic.repeat_due(now - timedelta(minutes=5), now, 5, 3, 3)


# ---- the Home Assistant allow-list --------------------------------------------------------------------------
GOOD = {"entity_id": KITCHEN, "announce": True, "media_content_type": "music",
        "media_content_id": logic.build_media_id("tts.piper", "Attention. Your gray water tank is full."),
        "extra": {"volume": 40}}


def test_play_media_allowed_only_for_tts_announcements():
    ha._check_service("media_player", "play_media", GOOD)
    ha._check_service("media_player", "play_media", {k: v for k, v in GOOD.items() if k != "extra"})
    bad = [
        {"media_content_id": "http://10.100.0.5/siren.mp3"},
        {"media_content_id": "media-source://media_source/local/x.mp3"},
        {"media_content_id": GOOD["media_content_id"] + "&cache=false"},
        {"announce": False}, {"announce": "true"},
        {"media_content_type": "video"},
        {"extra": {"volume": 101}}, {"extra": {"volume": -1}}, {"extra": {"volume": True}}, {"extra": {"volume": "40"}},
        {"extra": {"volume": 40, "url": "x"}}, {"extra": "loud"},
        {"entity_id": [KITCHEN, BEDROOM]}, {"entity_id": "light.kitchen"},
        {"enqueue": "play"},
    ]
    for change in bad:
        with pytest.raises(ha.NotAllowed):
            ha._check_service("media_player", "play_media", {**GOOD, **change})
    for other in (("media_player", "volume_set"), ("tts", "speak"), ("media_player", "turn_off")):
        with pytest.raises(ha.NotAllowed):
            ha._check_service(*other, {"entity_id": KITCHEN})


# ---- end to end -------------------------------------------------------------------------------------------
async def test_alert_is_announced_once_with_the_verified_call(admin, app, argus):
    await setup(admin, app)
    a = await manual(admin, "Gray water tank full", "warning", "95% is at or above 90%")
    queued = await rows()
    assert [(d.kind, d.status, d.destination_key) for d in queued] == [("alert", "queued", "kitchen")]
    await play(app)
    assert len(argus.calls) == 1
    domain, service, data = argus.calls[0]
    assert (domain, service) == ("media_player", "play_media")
    assert data["entity_id"] == KITCHEN and data["announce"] is True and data["media_content_type"] == "music"
    assert data["extra"] == {"volume": 40}
    assert data["media_content_id"].startswith("media-source://tts/tts.piper?message=Attention.%20Gray%20water")
    assert spoken(argus.calls[0]) == "Attention. Gray water tank full. 95% is at or above 90%"
    d = (await rows())[0]
    assert d.status == "accepted" and "does not confirm it was heard" in d.detail

    # The same event delivered again (outbox redelivery) and further passes: nothing new.
    async with db.session() as s:
        row = (await s.execute(select(OutboxEvent).where(OutboxEvent.event_type == "alert.raised"))).scalar_one()
        evt = Event(id=row.event_id, type=row.event_type, payload=row.payload, created_at=row.created_at)
    async with db.session() as s:
        assert await ann.handle_raised(s, evt) == []
    async with db.session() as s:  # also a different event for the same alert at the same severity
        assert await ann.handle_raised(s, evt.model_copy(update={"id": uuid.uuid4()})) == []
    await play(app)
    assert len(argus.calls) == 1 and len(await rows()) == 1

    # History over the API (adult+).
    h = (await admin.get("/api/announcements/history")).json()["items"]
    assert h[0]["status"] == "accepted" and h[0]["alert_id"] == a["id"]


async def test_alerts_from_before_turning_on_or_old_events_are_never_announced(admin, app, argus):
    await connect(admin)
    await poll(app)
    await admin.post("/api/alerts/manual", json={"title": "Raised while off", "severity": "critical"})
    await drain()  # delivered while the module is off
    await admin.post("/api/alerts/manual", json={"title": "Still in the outbox", "severity": "critical"})
    r = await admin.post("/api/modules/announcements/enable")  # enabled before that event was delivered
    assert r.status_code == 200
    await drain()
    await play(app)
    assert argus.calls == [] and await rows() == []

    # An event older than max_event_age_seconds (for example after a restart).
    a = await manual(admin, "Fresh", "critical")
    async with db.session() as s:
        old = Event(id=uuid.uuid4(), type="alert.raised", payload={"id": a["id"]},
                    created_at=ha_cache.now() - timedelta(minutes=10))
        await s.execute(Delivery.__table__.delete())
        await s.commit()
    async with db.session() as s:
        from rvcc.modules.announcements.models import AlertState
        await s.execute(AlertState.__table__.delete())
        await s.commit()
        assert await ann.handle_raised(s, old) == []


async def test_filters_and_multiple_destinations(admin, app, argus):
    await setup(admin, app, dest(), dest("bedroom", BEDROOM, severities=["critical"], volume=None),
                dest("porch", BEDROOM, enabled=False), dest("garage", KITCHEN, modules=["propane"]))
    await manual(admin, "Info only", "info")
    await manual(admin, "Low fuel", "warning")
    await manual(admin, "Smoke", "critical")
    got = sorted((d.destination_key, d.severity) for d in await rows())
    assert got == [("bedroom", "critical"), ("kitchen", "critical"), ("kitchen", "warning")]
    await play(app)
    by_player = {c[2]["entity_id"]: c[2] for c in argus.calls}
    assert "extra" not in by_player[BEDROOM]  # no volume set: the speaker's own volume
    assert spoken(argus.calls[0]).startswith("Warning! Smoke")


async def test_priority_queue_never_overlaps(admin, app, argus):
    await setup(admin, app, dest(cooldown_minutes=0))
    await manual(admin, "First warning", "warning")
    await manual(admin, "Second warning", "warning")
    await manual(admin, "Critical one", "critical")
    await play(app)  # one at a time per speaker: the critical one first
    assert [spoken(c) for c in argus.calls] == ["Warning! Critical one."]
    await play(app, free=False)  # still speaking: nothing else is sent
    assert len(argus.calls) == 1
    await play(app)
    await play(app)
    assert [spoken(c) for c in argus.calls][1:] == ["Attention. First warning.", "Attention. Second warning."]
    status = (await admin.get("/api/announcements/status")).json()
    assert status["queue"] == [] and status["destinations"][0]["problem"] is None


async def test_cleared_or_acknowledged_alerts_do_not_play(admin, app, argus):
    await setup(admin, app)
    a = await manual(admin, "Door open", "warning")
    b = await manual(admin, "Fridge warm", "warning")
    assert (await admin.post(f"/api/alerts/{a['id']}/clear")).status_code == 200
    assert (await admin.post(f"/api/alerts/{b['id']}/ack")).status_code == 200
    await drain()
    await play(app)
    assert argus.calls == []
    assert sorted((d.status, d.detail) for d in await rows()) == [
        ("cancelled", "Acknowledged before it was announced."), ("cancelled", "The alert cleared before it was announced.")]

    # Even if the events had not been handled yet, the check right before playing catches it.
    c = await manual(admin, "Slide out", "critical")
    async with db.session() as s:
        from rvcc.modules.control_center.models import Alert
        row = await s.get(Alert, uuid.UUID(c["id"]))
        row.cleared_at = ha_cache.now()
        await s.commit()
    await play(app)
    assert argus.calls == [] and (await rows(alert_id=uuid.UUID(c["id"])))[0].status == "cancelled"


async def test_recovery_is_announced_only_where_the_alert_was_heard(admin, app, argus):
    await setup(admin, app, dest(announce_recovery=True), dest("bedroom", BEDROOM, announce_recovery=False))
    a = await manual(admin, "Shore power lost", "warning")
    await play(app)
    assert len(argus.calls) == 2
    await admin.post(f"/api/alerts/{a['id']}/clear")
    await drain()
    await play(app)
    assert len(argus.calls) == 3 and argus.calls[2][2]["entity_id"] == KITCHEN
    assert spoken(argus.calls[2]) == "Resolved. Shore power lost."
    # A second delivery of the cleared event does nothing.
    await drain()
    await play(app)
    assert len(argus.calls) == 3

    # Cleared before it was ever played: no "resolved" message for something nobody heard.
    b = await manual(admin, "Brief blip", "warning")
    await admin.post(f"/api/alerts/{b['id']}/clear")
    await drain()
    await play(app)
    assert len(argus.calls) == 3


async def test_unacknowledged_critical_alerts_repeat_until_acknowledged(admin, app, argus):
    await setup(admin, app, dest(repeat_critical=True, repeat_minutes=5, repeat_max=2),
                dest("bedroom", BEDROOM, repeat_critical=False))
    a = await manual(admin, "Leak under sink", "critical")
    await play(app)
    assert len(argus.calls) == 2
    t0 = ha_cache.now()
    await play(app, t0 + timedelta(minutes=2))
    assert len(argus.calls) == 2  # not yet
    await play(app, t0 + timedelta(minutes=6))
    assert len(argus.calls) == 3 and argus.calls[2][2]["entity_id"] == KITCHEN
    assert spoken(argus.calls[2]) == "Reminder. Leak under sink. Please acknowledge the alert."
    await play(app, t0 + timedelta(minutes=12))
    await play(app, t0 + timedelta(minutes=18))
    assert len(argus.calls) == 4  # repeat_max reached
    assert [d.kind for d in await rows(destination_key="kitchen")] == ["alert", "repeat", "repeat"]

    b = await manual(admin, "CO detected", "critical")
    await play(app)
    n = len(argus.calls)
    await admin.post(f"/api/alerts/{b['id']}/ack")
    await drain()
    await play(app, ha_cache.now() + timedelta(minutes=6))
    assert len(argus.calls) == n  # acknowledged: no more reminders
    assert a  # first alert untouched


async def test_escalation_announces_again_and_cooldown_suppresses_flapping(admin, app, argus):
    await setup(admin, app, dest(cooldown_minutes=10))
    rule = (await admin.post("/api/alerts/rules", json={
        "name": "Gray water tank", "severity": "warning", "entity_id": GRAY, "operator": "above", "value": "90"})).json()
    await admin.post("/api/alerts/evaluate")
    await drain()
    await play(app)
    assert [spoken(c) for c in argus.calls] == ["Attention. Gray water tank. Gray water tank is above 90 (now 95 %)"]
    # Same level reported again: nothing.
    await admin.post("/api/alerts/evaluate")
    await drain()
    await play(app)
    assert len(argus.calls) == 1
    # Escalation to critical: announced again, even inside the cool-down.
    r = await admin.put(f"/api/alerts/rules/{rule['id']}", json={**rule, "severity": "critical"})
    assert r.status_code == 200, r.text
    await admin.post("/api/alerts/evaluate")
    await drain()
    await play(app)
    assert len(argus.calls) == 2 and spoken(argus.calls[1]).startswith("Warning! Gray water tank")
    # It clears and comes straight back (a new alert with the same key): the cool-down holds it back.
    rule = (await admin.get("/api/alerts/rules")).json()[0]
    await admin.put(f"/api/alerts/rules/{rule['id']}", json={**rule, "value": "99"})
    await admin.post("/api/alerts/evaluate")
    await admin.put(f"/api/alerts/rules/{rule['id']}", json={**rule, "value": "90"})
    await admin.post("/api/alerts/evaluate")
    await drain()
    await play(app)
    assert len(argus.calls) == 2
    assert (await rows())[-1].status == "skipped" and "Cool-down" in (await rows())[-1].detail


async def test_quiet_hours(admin, app, argus):
    now = ha_cache.now()
    start, end = (now - timedelta(hours=1)).strftime("%H:%M"), (now + timedelta(hours=1)).strftime("%H:%M")
    await setup(admin, app, dest(quiet_hours=True, quiet_start=start, quiet_end=end, quiet_allow="critical"))
    await manual(admin, "Low battery", "warning")
    await manual(admin, "Fire", "critical")
    await play(app)
    assert [spoken(c) for c in argus.calls] == ["Warning! Fire."]
    skipped = [d for d in await rows() if d.status == "skipped"]
    assert [(d.severity, d.detail) for d in skipped] == [("warning", "Quiet hours.")]
    # Manual announcements are asked for on the spot and play anyway.
    r = await admin.post("/api/announcements/announce", json={"message": "Dinner is ready"})
    assert r.status_code == 202, r.text
    await play(app)
    assert spoken(argus.calls[-1]) == "Dinner is ready"


async def test_home_assistant_failures_stay_isolated(admin, app, argus, monkeypatch):
    await setup(admin, app)
    argus.service_status = 500
    await manual(admin, "Black tank full", "critical")
    await play(app)
    d = (await rows())[0]
    assert d.status == "failed" and "Sonos is offline" in d.detail
    # Alerts work as before.
    assert any(a["title"] == "Black tank full" for a in (await admin.get("/api/alerts")).json())

    # Home Assistant unreachable.
    argus.service_status = 200
    argus.status = 503
    await manual(admin, "Second", "critical")
    await play(app)
    assert (await rows())[-1].status == "failed"
    argus.status = 200

    # A crash inside a handler never blocks the outbox for everything else.
    async def boom(session, evt):
        raise RuntimeError("bug")
    monkeypatch.setattr(ann.manifest, "event_handlers", {**ann.manifest.event_handlers,
                                                         "alert.raised": ann._isolated(boom)})
    await admin.post("/api/alerts/manual", json={"title": "Third", "severity": "critical"})
    dispatcher._session_factory = db.sessionmaker
    assert await dispatcher.drain() >= 1
    async with db.session() as s:
        pending = (await s.execute(select(OutboxEvent).where(OutboxEvent.delivered_at.is_(None)))).scalars().all()
    assert pending == []

    # A speaker missing from Home Assistant fails clearly, without calling Home Assistant.
    monkeypatch.setattr(ann.manifest, "event_handlers", {**ann.manifest.event_handlers,
                                                         "alert.raised": ann._isolated(ann.handle_raised)})
    r = await admin.put("/api/modules/announcements/settings", json={"destinations": [dest(player="media_player.gone")]})
    assert r.status_code == 200
    n = len(argus.calls)
    r = await admin.post("/api/announcements/destinations/kitchen/test")
    assert r.json()["deliveries"][0]["status"] == "failed"
    assert "not in Home Assistant" in r.json()["deliveries"][0]["detail"] and len(argus.calls) == n


async def test_disabling_the_module(admin, app, argus):
    await setup(admin, app)
    await manual(admin, "Queued then off", "warning")
    assert (await admin.post("/api/modules/announcements/disable")).status_code == 200
    assert (await admin.get("/api/announcements/status")).status_code == 403
    await manual(admin, "While off", "critical")
    assert len(await rows()) == 1  # nothing queued while off
    assert (await admin.post("/api/modules/announcements/enable")).status_code == 200
    await drain()
    await play(app)
    assert argus.calls == []  # the old queue entry is dropped, not played late
    assert (await rows())[0].status == "expired"


async def test_manual_and_test_announcements_and_permissions(admin, app, argus, make_client):
    await setup(admin, app, dest(), dest("bedroom", BEDROOM, enabled=False))
    for name, role in (("parent", "adult"), ("kid", "member")):
        assert (await admin.post("/api/users", json={"username": name, "display_name": name, "role": role,
                                                     "password": "family-pass-1"})).status_code == 201
    parent, kid = await make_client("parent", "family-pass-1"), await make_client("kid", "family-pass-1")
    assert (await kid.get("/api/announcements/status")).status_code == 403
    assert (await kid.get("/api/announcements/history")).status_code == 403
    assert (await kid.post("/api/announcements/announce", json={"message": "hi"})).status_code == 403
    assert (await parent.post("/api/announcements/destinations/kitchen/test")).status_code == 403
    assert (await parent.put("/api/modules/announcements/settings", json={"template_info": "x"})).status_code == 403

    r = await parent.post("/api/announcements/announce", json={"message": "Leaving in 10 minutes & bring jackets?"})
    assert r.status_code == 202, r.text
    assert [d["status"] for d in r.json()["deliveries"]] == ["accepted"]  # only enabled destinations
    assert spoken(argus.calls[-1]) == "Leaving in 10 minutes & bring jackets?"
    status = (await parent.get("/api/announcements/status")).json()
    assert status["can_announce"] and not status["can_test"]

    # Tests work on a destination that is still turned off, so it can be tried before enabling.
    ann._busy_until.clear()
    r = await admin.post("/api/announcements/destinations/bedroom/test", json={"message": "Testing one two"})
    assert r.json()["deliveries"][0]["status"] == "accepted"
    assert argus.calls[-1][2]["entity_id"] == BEDROOM and spoken(argus.calls[-1]) == "Testing one two"
    assert (await admin.post("/api/announcements/destinations/nope/test")).status_code == 404

    # Manual role is configurable.
    await admin.put("/api/modules/announcements/settings", json={"manual_role": "member"})
    ann._busy_until.clear()
    assert (await kid.post("/api/announcements/announce", json={"message": "hi"})).status_code == 202
    assert (await kid.post("/api/announcements/announce", json={"message": "hi", "destinations": ["x"]})).status_code == 400

    # Waiting announcements can be cleared.
    await manual(admin, "Waiting", "warning")
    assert (await parent.post("/api/announcements/queue/clear")).json() == {"cancelled": 1}


async def test_settings_are_validated(admin, app, argus):
    await setup(admin, app)
    for bad in ({"destinations": [dest(player="light.kitchen")]}, {"destinations": [dest(tts_entity="piper")]},
                {"destinations": [dest(volume=150)]}, {"destinations": [dest(), dest()]},
                {"destinations": [dest(quiet_start="25:00")]}, {"template_warning": "Hi {password}"},
                {"destinations": [dest(language="en US; rm")]}):
        r = await admin.put("/api/modules/announcements/settings", json=bad)
        assert r.status_code == 422, (bad, r.text)
    # No token or Home Assistant address ever reaches the browser from this module.
    body = json.dumps((await admin.get("/api/announcements/status")).json())
    assert TOKEN not in body
