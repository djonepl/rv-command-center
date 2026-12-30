"""Household presence: who is home, what the speakers may say, leaving, coming home and Pet Mode."""

import uuid
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from rvcc.db import db
from rvcc.modules import announcements as ann
from rvcc.modules import atlas
from rvcc.modules import notifications as nt
from rvcc.modules import presence as pr
from rvcc.modules.announcements.models import Delivery as Spoken
from rvcc.modules.control_center import telemetry
from rvcc.modules.control_center.models import Alert
from rvcc.modules.homeassistant import cache as ha_cache
from rvcc.modules.network.tracking import presence as net
from rvcc.modules.network.tracking.models import NetDevice
from rvcc.modules.notifications import delivery
from rvcc.modules.notifications.models import Delivery, Item
from rvcc.modules.presence import away, core, detect, pets, sources
from rvcc.modules.presence.detect import Health, Sighting, Timing
from rvcc.modules.presence.models import PresenceDevice, PresenceEvent, PresenceState
from rvcc.modules.presence.settings import PresenceSettings
from rvcc.modules.tbb_power.models import TBBSample

from .test_announcements import argus, dest, manual, setup  # noqa: F401
from .test_notifications import phone

LUKE, ERICA, TABLET = "a4:83:e7:00:00:01", "a4:83:e7:00:00:02", "a4:83:e7:00:00:09"
NEW = "da:11:22:33:44:55"  # a private Wi-Fi address
M = timedelta(minutes=1)


@pytest.fixture(autouse=True)
def fresh(argus, monkeypatch):  # noqa: F811
    nt._reset()
    net.connection.clear()
    monkeypatch.setattr(atlas, "_said", {})
    monkeypatch.setattr(delivery, "no_internet", online)


async def online(session):
    return False


@pytest.fixture
def t0():
    return ha_cache.now()


# ---- helpers ------------------------------------------------------------------------------------------------------------------
async def wifi(now, *macs, aps=2, names=None):
    """The UniFi controller's list at this moment."""
    async with db.session() as s:
        await telemetry.write(s, "unifi", [telemetry.Reading("unifi.status", {"aps_online": aps, "aps_total": 2}, source="unifi", observed_at=now, freshness_seconds=180,
                              raw={"clients": [{"mac": m, "name": (names or {}).get(m, m), "ap": "Bedroom", "wired": False} for m in macs]})], broadcast=False)


async def router(now, *clients):
    async with db.session() as s:
        await net.update_from_router(s, [{"mac": m, "online": True, "ip": "", "iface": iface} for m, iface in clients], now)


async def look(app, now):
    async with db.session() as s:
        row = await core.evaluate(s, app.state.registry, now)
        await away.pending(s, app.state.registry, now)
        return row.state


async def through(app, start, minutes, *macs, step=2, wifi_on=True):
    """Minutes pass with these phones on the Wi-Fi."""
    state = None
    for i in range(0, minutes + 1, step):
        now = start + i * M
        if wifi_on:
            await wifi(now, *macs)
        state = await look(app, now)
    return state


async def person(admin, name="Lukasz", mac=LUKE, **over):
    r = await admin.post("/api/presence/people", json={"name": name, "devices": [{"name": f"{name}'s iPhone", "macs": [mac] if mac else []}], **over})
    assert r.status_code == 201, r.text
    return r.json()["people"][-1]


async def configure(admin, **values):
    r = await admin.put("/api/modules/presence/settings", json=values)
    assert r.status_code == 200, r.text


async def home(app, admin, t0, *people):
    """Everybody listed is home and settled at t0."""
    for name, mac in people or (("Lukasz", LUKE),):
        await person(admin, name, mac)
    macs = [m for _, m in people] or [LUKE]
    await wifi(t0, *macs)
    await look(app, t0)
    assert await look(app, t0 + timedelta(seconds=31)) == "home"


async def every(model, **where):
    async with db.session() as s:
        q = select(model)
        for k, v in where.items():
            q = q.where(getattr(model, k) == v)
        return list((await s.execute(q)).scalars())


async def tell(app, now, severity, **over):
    async with db.session() as s:
        await nt.notify(s, app.state.registry, nt.Notice(**{"module": "water", "key": f"k:{uuid.uuid4()}", "severity": severity, "title": "Something", "text": "Something happened.", **over}), now)
        await s.commit()
        await delivery.process(s, app.state.registry, now, wait=True)


async def channels(now, severity):
    """What came of the notice that was just told: {channel: status}."""
    items = [i for i in await every(Item, severity=severity) if i.created_at == now]
    return {d.channel: d.status for d in await every(Delivery) if d.item_id == items[-1].id}


# ---- pure rules --------------------------------------------------------------------------------------------------------------
def dev(**over):
    return SimpleNamespace(**{"state": "home", "seen_since": None, "last_seen_at": None, "last_source": None, "link": None, "arrived_at": None, "departed_at": None, "counts": True, **over})


def test_a_sleeping_phone_is_home_until_the_grace_period_is_over(t0):
    d = dev(last_seen_at=t0, link="unifi", arrived_at=t0 - 60 * M)
    h = Health(ok={"unifi": t0 - 60 * M})
    assert detect.step(d, [], h, Timing(), t0 + 9 * M) is None and d.state == "home"
    assert detect.step(d, [], h, Timing(), t0 + 10 * M) == "left" and d.state == "away" and d.departed_at == t0


def test_time_without_monitoring_does_not_count_as_absence(t0):
    d = dev(last_seen_at=t0, link="unifi", arrived_at=t0 - 60 * M)
    h = Health(ok={"unifi": t0 + 30 * M})  # it came back only now
    detect.step(d, [], h, Timing(), t0 + 31 * M)
    assert d.state == "home"
    detect.step(d, [], h, Timing(), t0 + 40 * M)
    assert d.state == "away"


def test_without_any_source_it_becomes_unknown_never_away(t0):
    d = dev(last_seen_at=t0, link="unifi")
    h = Health(bad={"unifi": t0, "router": t0})
    detect.step(d, [], h, Timing(), t0 + 9 * M)
    assert d.state == "home"
    detect.step(d, [], h, Timing(), t0 + 11 * M)
    assert d.state == "unknown"


def test_the_router_alone_gets_more_time(t0):
    d = dev(last_seen_at=t0, link="unifi")
    h = Health(ok={"router": t0 - 60 * M})
    detect.step(d, [], h, Timing(), t0 + 15 * M)
    assert d.state == "home"
    detect.step(d, [], h, Timing(), t0 + 20 * M)
    assert d.state == "away"


def test_what_the_router_repeats_does_not_beat_the_access_points(t0):
    d = dev(last_seen_at=t0, link="unifi")
    h = Health(ok={"unifi": t0 - 60 * M, "router": t0 - 60 * M})
    now = t0 + 12 * M
    detect.step(d, [Sighting("router", now, weak=True), Sighting("traffic", now, current=False)], h, Timing(), now)
    assert d.state == "away"
    d = dev(last_seen_at=t0, link="unifi")  # the router's own Wi-Fi is a real connection
    detect.step(d, [Sighting("router", now, link="router")], h, Timing(), now)
    assert d.state == "home" and d.link == "router"


def test_arrival_needs_to_last(t0):
    d = dev(state="away", last_seen_at=t0 - 60 * M, arrived_at=t0 - 90 * M, departed_at=t0 - 60 * M)
    h = Health(ok={"unifi": t0 - 90 * M})
    here = lambda at: [Sighting("unifi", at, link="unifi")]  # noqa: E731
    assert detect.step(d, here(t0), h, Timing(), t0) is None and d.state == "away"
    detect.step(d, [], h, Timing(), t0 + timedelta(seconds=20))  # only passed by
    assert detect.step(d, here(t0 + M), h, Timing(), t0 + M) is None and d.state == "away"
    assert detect.step(d, here(t0 + 1.5 * M), h, Timing(), t0 + 1.5 * M) == "arrived" and d.arrived_at == t0 + M


def test_household():
    hh = detect.household
    assert hh([]) == "unset" and hh([("optional", "away")]) == "unset" and hh([("off", "home")]) == "unset"
    assert hh([("enabled", "away"), ("enabled", "home")]) == "home"
    assert hh([("enabled", "away"), ("optional", "home")]) == "home"
    assert hh([("enabled", "away"), ("optional", "unknown")]) == "away"  # nobody waits for an optional phone
    assert hh([("enabled", "away"), ("enabled", "unknown")]) == "unknown"
    assert detect.person_state([dev(state="away"), dev(state="home", counts=False)]) == "away"
    assert detect.person_state([dev(counts=False)]) is None


def test_names_that_recognise_a_phone():
    assert sources.telling("Lukaszs-iPhone") == "lukaszs-iphone"
    for generic in ("iPhone", "iphone-2", "android-1f3a9c", "", None, "*", "da:11:22:33:44:55"):
        assert sources.telling(generic) is None, generic
    assert sources.is_private(NEW) and not sources.is_private(LUKE)


# ---- the household -----------------------------------------------------------------------------------------------------------------
async def test_home_away_and_home_again(app, admin, t0):
    await home(app, admin, t0, ("Lukasz", LUKE), ("Erica", ERICA))
    assert await through(app, t0 + 2 * M, 14, ERICA) == "home"
    snap = (await admin.get("/api/presence")).json()
    assert [(p["name"], p["state"]) for p in snap["people"]] == [("Lukasz", "away"), ("Erica", "home")]
    assert snap["announcements"] == "both" and snap["people"][1]["source"] == "Wi-Fi access points"
    assert await through(app, t0 + 18 * M, 14, TABLET) == "away"  # a tablet that stayed doesn't count
    assert await through(app, t0 + 40 * M, 2, LUKE) == "home"
    kinds = [e.kind for e in await every(PresenceEvent)]
    assert kinds.count("left") == 2 and kinds.count("arrived") == 1 and kinds.count("away") == 1


async def test_a_restart_or_outage_is_not_a_departure(app, admin, t0):
    await home(app, admin, t0)
    later = t0 + 120 * M
    assert await look(app, later) == "home"  # RVCC was off for two hours; the sources have not reported yet
    await wifi(later + M, LUKE)
    assert await look(app, later + M) == "home"
    assert await through(app, later + 5 * M, 20, wifi_on=False) == "unknown"
    assert await through(app, later + 30 * M, 2, LUKE) == "home"
    assert not [e for e in await every(PresenceEvent) if e.kind in ("departure", "welcome", "left", "arrived")]


async def test_an_unknown_phone_keeps_everybody_from_being_away(app, admin, t0):
    await home(app, admin, t0)
    await person(admin, "Erica", ERICA)
    assert await through(app, t0 + 2 * M, 20) == "unknown"
    got = (await admin.get("/api/presence/people")).json()["people"][1]["devices"][0]
    assert "Not seen yet" in got["problem"]


async def test_router_list_and_neighbors_count_leases_do_not(app, admin, t0):
    await person(admin)
    async with db.session() as s:  # only a DHCP lease
        s.add(NetDevice(mac=LUKE, first_seen=t0, last_seen=t0, last_identity_at=t0, hidden=False, notes="", online_at=t0, online_source="nb:STALE"))
        await s.commit()
    assert await look(app, t0) == "unknown" and await look(app, t0 + M) == "unknown"
    await router(t0 + 2 * M, (LUKE, "5G"))
    await look(app, t0 + 2 * M)
    assert await look(app, t0 + 3 * M) == "home"
    assert (await every(PresenceDevice))[0].link == "router"
    async with db.session() as s:
        d = (await s.execute(select(NetDevice))).scalar_one()
        d.router_online, d.online_source, d.online_at = False, "nb:REACHABLE", t0 + 30 * M
        await s.commit()
    assert await look(app, t0 + 31 * M) == "home"


async def test_a_home_assistant_tracker_proves_home_but_never_away(app, admin, argus, t0):  # noqa: F811
    from .test_homeassistant import poll, st

    argus.states.append(st("device_tracker.djs_iphone", "home", source_type="router"))
    await setup(admin, app)
    await person(admin, mac=None)
    r = (await admin.get("/api/presence/people")).json()
    assert r["candidates"]["trackers"][0]["entity_id"] == "device_tracker.djs_iphone"
    p = r["people"][0]
    r = await admin.put(f"/api/presence/people/{p['id']}", json={"name": "Lukasz", "devices": [{"id": p["devices"][0]["id"], "name": "iPhone", "tracker": "device_tracker.djs_iphone"}]})
    assert r.status_code == 200, r.text
    assert await look(app, t0 + M) == "home"
    argus.states[-1]["state"] = "not_home"
    await poll(app)
    assert await through(app, t0 + 2 * M, 20, wifi_on=False) == "unknown"


async def test_a_new_private_address_is_recognised_by_its_name(app, admin, t0):
    await person(admin)
    names = {LUKE: "Lukaszs-iPhone", NEW: "Lukaszs-iPhone", ERICA: "iPhone"}
    await wifi(t0, LUKE, names=names)
    await look(app, t0)
    await wifi(t0 + M, NEW, ERICA, names=names)
    await look(app, t0 + M)
    for i in range(2, 20, 2):
        await wifi(t0 + i * M, NEW, names=names)
        assert await look(app, t0 + i * M) == "home"
    assert (await admin.get("/api/presence/people")).json()["people"][0]["devices"][0]["new_mac"] == NEW


async def test_manual_override(app, admin, t0):
    await home(app, admin, t0)
    r = (await admin.post("/api/presence/override", json={"state": "away", "minutes": 60})).json()
    assert r["state"] == "away" and r["announcements"] == "phones" and r["override"]["by"] == "Admin"
    await wifi(t0 + 2 * M, LUKE)
    assert await look(app, t0 + 2 * M) == "away"
    await wifi(t0 + 70 * M, LUKE)
    assert await look(app, t0 + 70 * M) == "home"  # it ended by itself
    assert not await every(PresenceEvent, kind="departure") and not await every(PresenceEvent, kind="welcome")
    await admin.post("/api/presence/override", json={"state": "home"})
    assert (await admin.delete("/api/presence/override")).json()["override"] is None


async def test_private_people_are_only_visible_to_themselves(app, admin, make_client, t0):
    ids = {}
    for name in ("kid", "other"):
        r = await admin.post("/api/users", json={"username": name, "display_name": name.title(), "password": "kid-pass-123", "role": "member"})
        assert r.status_code == 201, r.text
        ids[name] = r.json()["id"]
    await person(admin, "Kid", LUKE, user_id=ids["kid"])
    kid, other = await make_client("kid", "kid-pass-123"), await make_client("other", "kid-pass-123")
    assert (await kid.put("/api/presence/privacy", json={"on": True})).status_code == 200
    assert (await other.put("/api/presence/privacy", json={"on": True})).status_code == 404
    await wifi(t0, LUKE)
    await look(app, t0)
    await look(app, t0 + M)
    await through(app, t0 + 2 * M, 12)
    seen = lambda c: c.json()["people"][0]  # noqa: E731
    assert seen(await kid.get("/api/presence"))["state"] == "away" and seen(await admin.get("/api/presence"))["hidden"]
    p = seen(await other.get("/api/presence"))
    assert p["hidden"] and "state" not in p and "last_seen_at" not in p
    text = lambda c: " ".join(i["text"] for i in c.json()["items"])  # noqa: E731
    assert "Kid left" in text(await kid.get("/api/presence/history")) and "Kid" not in text(await other.get("/api/presence/history"))
    assert (await other.get("/api/presence/people")).status_code == 403
    assert (await other.post("/api/presence/override", json={"state": "home"})).status_code == 403


async def test_people_are_checked(app, admin):
    await person(admin)
    for body in ({"name": "X", "devices": [{"name": "P", "macs": [LUKE]}]}, {"name": "X", "devices": [{"name": "P", "macs": [ERICA]}, {"name": "Q", "macs": [ERICA]}]}):
        assert (await admin.post("/api/presence/people", json=body)).status_code == 400
    assert (await admin.post("/api/presence/people", json={"name": "X", "devices": [{"name": "P", "macs": ["nope"]}]})).status_code == 422


# ---- where Atlas speaks ----------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("state", ["home", "away", "unknown"])
async def test_the_routing_table(app, admin, t0, state):
    await setup(admin, app)
    await phone(admin)
    await home(app, admin, t0)
    now = t0 + 2 * M
    if state != "home":
        assert await through(app, now, 20, wifi_on=state == "away") == state
        now += 21 * M
    for i, severity in enumerate(("info", "warning", "urgent", "critical")):
        at = now + i * timedelta(seconds=1)
        await tell(app, at, severity)
        got = await channels(at, severity)
        assert got["in_app"] == "accepted"
        assert got["speech"] == ("accepted" if state == "home" or severity == "critical" else "skipped"), severity
        assert "push" in got, severity  # water: everything goes to phones
    if state == "away":
        assert "Nobody is home" in next(d.detail for d in await every(Delivery, channel="speech") if d.status == "skipped")


async def test_alerts_follow_the_same_rule_and_critical_ones_always_speak(app, admin, t0):
    await setup(admin, app)
    await home(app, admin, t0)
    await admin.post("/api/presence/override", json={"state": "away"})
    await manual(admin, "Grey tank full", "warning")
    await manual(admin, "Propane leak", "critical")
    got = {d.message.split(".")[0].split("! ")[-1]: (d.status, d.detail) for d in await every(Spoken)}
    assert got["Propane leak"][0] == "queued"
    assert next(v for k, v in got.items() if k != "Propane leak") == ("skipped", "Nobody is home. Only critical alerts are spoken.")
    assert len([a for a in await every(Alert) if a.cleared_at is None]) == 2  # still shown


async def test_a_failed_push_never_wakes_the_speakers_while_away(app, admin, argus, t0):  # noqa: F811
    await setup(admin, app)
    await phone(admin)
    await home(app, admin, t0)
    await admin.post("/api/presence/override", json={"state": "away"})
    argus.service_status = 500
    await nt_settings(admin, speech=False, max_attempts=1)
    await tell(app, t0 + 3 * M, "urgent")
    assert [(d.status, d.fallback) for d in await every(Delivery, channel="speech")] == [("skipped", True)]
    assert all(s.status == "skipped" for s in await every(Spoken))


async def nt_settings(admin, **values):
    assert (await admin.put("/api/modules/notifications/settings", json=values)).status_code == 200


async def test_what_a_person_asks_for_is_spoken_while_away(app, admin, t0):
    await setup(admin, app)
    await home(app, admin, t0)
    await admin.post("/api/presence/override", json={"state": "away"})
    assert (await admin.post("/api/announcements/announce", json={"message": "Hello"})).status_code == 202
    async with db.session() as s:
        out = await ann.queue_text(s, "Test.", None, kind="manual", asked=True)
        assert out[0].status == "queued"
        out = await ann.queue_text(s, "Good morning.", None, kind="manual", event_id="greeting.morning")
        assert out[0].status == "skipped"  # a briefing is not said to an empty RV


async def test_only_the_built_in_level_gives_way_while_away(app, admin, t0):
    await setup(admin, app)
    await phone(admin, categories={"power": "warning"})
    await home(app, admin, t0)
    await nt_settings(admin, categories={"propane": "warning"})
    await tell(app, t0 + 2 * M, "info", module="network")
    assert "push" not in await channels(t0 + 2 * M, "info")  # at home the speakers said it
    await admin.post("/api/presence/override", json={"state": "away"})
    for i, (module, sent) in enumerate((("network", True), ("power", False), ("propane", False))):
        at = t0 + (3 + i) * M
        await tell(app, at, "info", module=module)
        assert ("push" in await channels(at, "info")) == sent, module


async def test_without_set_up_nothing_changes(app, admin, t0):
    await setup(admin, app)
    await look(app, t0)
    await tell(app, t0 + M, "info")
    assert (await channels(t0 + M, "info"))["speech"] == "accepted"
    await home(app, admin, t0 + 2 * M)
    await admin.post("/api/presence/override", json={"state": "away"})
    await configure(admin, routing=False)
    await tell(app, t0 + 4 * M, "info")
    assert (await channels(t0 + 4 * M, "info"))["speech"] == "accepted"


async def test_an_old_evaluation_is_not_trusted(app, admin, t0):
    await home(app, admin, t0)
    async with db.session() as s:
        assert await core.gate(s, "warning", None, t0 + 2 * M) is None
        assert "not certain" in (await core.gate(s, "warning", None, t0 + 10 * M)).reason


# ---- leaving ------------------------------------------------------------------------------------------------------------------------------
def finding(text="The front awning is still extended.", kind="awnings"):
    async def check(session, registry, s, now):
        return [away.Finding(kind, text)]
    return check


async def nothing(*a):
    return []


async def blind(*a):
    raise away.NoData


async def test_one_message_when_something_was_left_behind(app, admin, t0, monkeypatch):
    monkeypatch.setattr(away, "CHECKS", [("Awnings", None, finding()), ("Doors", None, finding("Outside Kitchen Hatch is open.", "doors")), ("Water", None, blind)])
    await phone(admin)
    await home(app, admin, t0)
    await configure(admin, address_name="Lukasz")
    assert await through(app, t0 + 2 * M, 30) == "away"
    items = await every(Item, key=away.KEY)
    assert len(items) == 1 and items[0].severity == "warning" and items[0].category == "presence"
    assert "Lukasz, it looks like everyone has left." in items[0].text and "Hatch is open" in items[0].text
    event = (await every(PresenceEvent, kind="departure"))[0]
    assert event.detail["unchecked"] == ["Water"] and len(event.detail["findings"]) == 2
    assert await through(app, t0 + 40 * M, 2, LUKE) == "home"
    assert (await every(Item, key=away.KEY))[0].state == "resolved"


async def test_no_message_when_all_is_well_unless_wanted(app, admin, t0, monkeypatch):
    monkeypatch.setattr(away, "CHECKS", [("Awnings", None, nothing)])
    await home(app, admin, t0)
    await through(app, t0 + 2 * M, 14)
    assert not await every(Item) and len(await every(PresenceEvent, kind="departure")) == 1
    await through(app, t0 + 20 * M, 2, LUKE)
    await configure(admin, departure_summary=True)
    await through(app, t0 + 24 * M, 14)
    assert [i.severity for i in await every(Item)] == ["info"]


async def test_the_real_checks_run_and_say_what_they_could_not_see(app, admin, t0):
    async with db.session() as s:
        s.add(Alert(id=uuid.uuid4(), key="x:1", severity="critical", title="Battery empty", module="power", raised_at=t0))
        await s.commit()
    r = await admin.post("/api/presence/check")
    assert r.status_code == 200, r.text
    assert {"kind": "alert", "text": "Still open: Battery empty."} in r.json()["findings"]
    assert "Shore power" in r.json()["unchecked"] and "Leak sensors" in r.json()["checked"]
    assert not await every(Item)  # nobody is told


async def test_running_water_and_filling(app, admin, t0, monkeypatch):
    from rvcc.modules import water

    w = {"status": "online", "flow_gpm": 1.2, "flow_stale": False, "running": True, "fill": None, "current": {"started_at": t0 - 12 * M, "start_known": True}}

    async def snap(*a):
        return w

    monkeypatch.setattr(water, "snapshot", snap)
    async with db.session() as s:
        run = lambda: away._water(s, app.state.registry, PresenceSettings(), t0)  # noqa: E731
        assert (await run())[0].text == "Water is still running inside the RV. It has been running for 12 minutes."
        w["fill"] = {"id": 1}
        assert [f.kind for f in await run()] == ["fill"]
        w.update(fill=None, flow_stale=True)
        with pytest.raises(away.NoData):
            await run()


def test_what_is_said_aloud():
    assert away.aloud("Wind gusts up to 32 mph are forecast. It is 91° in Bunk Room.") == \
        "Wind gusts up to thirty-two miles per hour are forecast. It is ninety-one degrees in Bunk Room."


def test_presence_cannot_operate_anything():
    """No service call, no automation trigger, no event that something could react to."""
    from pathlib import Path

    for f in Path(pr.__file__).parent.glob("*.py"):
        code = f.read_text()
        for word in ("call_service", "emit(", "run_action", "cover.", "async_turn", "/api/services"):
            assert word not in code, (f.name, word)
    assert not pr.manifest.event_handlers


# ---- coming home ------------------------------------------------------------------------------------------------------------------------------
async def test_shore_outages(t0):
    s = lambda *v: [(t0 + i * M, x) for i, x in enumerate(v)]  # noqa: E731
    assert away.outages(s(120, 0, 0, 120), t0 + 5 * M) == ([2 * M], False)
    assert away.outages(s(0, 0), t0 + 5 * M) == ([], False)  # it was never there
    assert away.outages(s(120, 0), t0 + 5 * M) == ([4 * M], True)


async def test_welcome_home_once_with_the_news(app, admin, t0, monkeypatch):
    monkeypatch.setattr(away, "CHECKS", [])
    await setup(admin, app)
    await configure(admin, welcome=True, address_name="Lukasz")
    await home(app, admin, t0, ("Lukasz", LUKE), ("Erica", ERICA))
    await through(app, t0 + 2 * M, 90, step=2)
    async with db.session() as s:
        s.add_all([TBBSample(device_key="inverter", at=t0 + (30 + i) * M, values={"ac_input_voltage": v}, units={}, source="live") for i, v in enumerate([120, 0, 0, 0, 0, 0, 0, 120])])
        await s.commit()
    await wifi(t0 + 100 * M, LUKE)
    await look(app, t0 + 100 * M)
    await look(app, t0 + 101 * M)
    assert not await every(Item, key="presence:welcome")  # waits for the others
    await through(app, t0 + 102 * M, 6, LUKE, ERICA)
    items = await every(Item, key="presence:welcome")
    assert len(items) == 1
    assert items[0].text == "Welcome back, Lukasz. Shore power dropped for 6 minutes while you were away. It is back now."
    async with db.session() as s:
        await delivery.process(s, app.state.registry, items[0].created_at, wait=True)
    assert [d.status for d in await every(Delivery, channel="speech")] == ["accepted"]


async def test_no_welcome_after_a_short_walk_or_when_off(app, admin, t0, monkeypatch):
    monkeypatch.setattr(away, "CHECKS", [])
    await configure(admin, welcome=True)
    await home(app, admin, t0)
    await through(app, t0 + 2 * M, 20)
    await through(app, t0 + 24 * M, 6, LUKE)
    assert not await every(Item) and not await every(PresenceEvent, kind="welcome")


# ---- Pet Mode ------------------------------------------------------------------------------------------------------------------------------------
def readings(temp=72.0, **over):
    return pets.Readings(**{"rooms": [("Bedroom", temp)] if temp is not None else [], "sensors": 1, "shore": True, "has_inverter": True, "battery_v": 13.2, **over})


def judged(r, mem=None, now=None):
    return {p.kind: p.severity for p in pets.judge(r, PresenceSettings(), {} if mem is None else mem, now or ha_cache.now())}


def test_pet_limits(t0):
    assert judged(readings()) == {}
    assert judged(readings(81)) == {"hot": "urgent"} and judged(readings(86)) == {"hot": "critical"}
    assert judged(readings(81, shore=False)) == {"hot": "critical", "shore": "urgent"}
    assert judged(readings(48)) == {"cold": "urgent"} and judged(readings(39)) == {"cold": "critical"}
    assert judged(readings(shore=False)) == {"shore": "urgent"}
    assert judged(readings(battery_v=11.8)) == {"battery": "urgent"} and judged(readings(output_lost=True)) == {"inverter": "urgent"}
    assert judged(readings(79), {"kinds": ["hot"]}) == {"hot": "urgent"}  # only over when it is clearly cooler
    assert judged(readings(77.5), {"kinds": ["hot"]}) == {}


def test_pet_climbing_and_blind(t0):
    mem = {}
    assert judged(readings(72), mem, t0) == {}
    assert judged(readings(76.5), mem, t0 + 20 * M) == {"climbing": "warning"}
    assert judged(readings(76.5, shore=False), mem, t0 + 21 * M) == {"climbing": "critical", "shore": "urgent"}
    mem = {}
    assert judged(readings(None), mem, t0) == {}
    assert judged(readings(None), mem, t0 + 5 * M) == {"blind": "urgent"}
    assert judged(readings(None, shore=False), mem, t0 + 6 * M)["blind"] == "critical"
    mem = {}
    judged(readings(78, ac="off"), mem, t0)
    assert judged(readings(78, ac="off"), mem, t0 + 5 * M)["ac"] == "urgent"
    assert judged(readings(70, ac="off"), {}, t0) == {}  # it may rest when it is cool


async def pet(app, monkeypatch, now, r):
    async def read(*a):
        return r
    monkeypatch.setattr(pets, "read", read)
    async with db.session() as s:
        await pets.check(s, app.state.registry, now)
        await delivery.process(s, app.state.registry, now, wait=True)
    return [i for i in await every(Item, category="pets") if i.state == "active"]


async def test_pet_mode_alerts_repeat_escalate_and_end(app, admin, t0, monkeypatch):
    await setup(admin, app)
    await phone(admin)
    await configure(admin, address_name="Lukasz")
    assert await pet(app, monkeypatch, t0, readings(90)) == []  # off
    r = (await admin.post("/api/presence/pet", json={"on": True})).json()
    assert r["pet"]["on"] and r["pet"]["by"] == "Admin" and r["pet"]["gaps"]
    for i in await every(Item):
        assert i.category == "pets"
    a = await pet(app, monkeypatch, t0 + 2 * M, readings(81))
    assert len(a) == 1 and a[0].severity == "urgent" and a[0].repeat_seconds == 300
    assert "Please check on the dog immediately." in a[0].text
    key = a[0].key
    a = await pet(app, monkeypatch, t0 + 4 * M, readings(82))
    assert [i.key for i in a] == [key] and "82°" in a[0].text  # the same alert with the current temperature
    a = await pet(app, monkeypatch, t0 + 5 * M, readings(83, shore=False))
    assert len(a) == 1 and a[0].key != key and a[0].severity == "critical" and not a[0].ack_stops and a[0].repeat_seconds == 120
    assert a[0].text == "Lukasz, the temperature inside the RV is 83° in Bedroom and shore power is offline. Pet Mode is active. Please check on the dog immediately."
    assert any(d.status == "accepted" for d in await every(Delivery, item_id=a[0].id, channel="speech"))
    a = await pet(app, monkeypatch, t0 + 9 * M, readings(74))
    assert [i.severity for i in a] == ["info"] and "looks fine again" in a[0].text
    assert (await admin.post("/api/presence/pet", json={"on": False})).json()["pet"]["on"] is False


async def test_an_urgent_pet_alert_nobody_sees_becomes_critical(app, admin, t0, monkeypatch):
    await phone(admin)
    async with db.session() as s:
        row = await core.locked(s)
        row.data = {"pet": {"on": True}}
        await s.commit()
    a = await pet(app, monkeypatch, t0, readings(shore=False))
    assert a[0].severity == "urgent"
    a = await pet(app, monkeypatch, t0 + 14 * M, readings(shore=False))
    assert a[0].severity == "urgent"
    a = await pet(app, monkeypatch, t0 + 15 * M, readings(shore=False))
    assert len(a) == 1 and a[0].severity == "critical"
    a = await pet(app, monkeypatch, t0 + 16 * M, readings(shore=False))
    assert a[0].severity == "critical"


async def test_a_seen_urgent_pet_alert_does_not_escalate_but_a_new_problem_is_told(app, admin, t0, monkeypatch):
    async with db.session() as s:
        row = await core.locked(s)
        row.data = {"pet": {"on": True}}
        await s.commit()
    a = await pet(app, monkeypatch, t0, readings(shore=False))
    assert (await admin.post(f"/api/notifications/items/{a[0].id}/ack")).status_code == 200
    a = await pet(app, monkeypatch, t0 + 20 * M, readings(shore=False))
    assert a[0].severity == "urgent" and a[0].next_at is None
    b = await pet(app, monkeypatch, t0 + 21 * M, readings(battery_v=11.5, shore=False))
    assert len(b) == 1 and b[0].id != a[0].id and b[0].acknowledged_at is None


async def test_pet_mode_survives_presence_changes_and_restarts(app, admin, t0):
    await admin.post("/api/presence/pet", json={"on": True})
    await home(app, admin, t0)
    await through(app, t0 + 2 * M, 14)
    await through(app, t0 + 20 * M, 2, LUKE)
    assert (await every(PresenceState))[0].data["pet"]["on"]


async def test_settings_are_checked(app, admin):
    for bad in ({"pet_high_f": 90}, {"grace_minutes": 0}, {"pet_ac_entity": "lock.door"}):
        assert (await admin.put("/api/modules/presence/settings", json=bad)).status_code == 422, bad


async def test_nothing_is_claimed_before_it_is_set_up(app, admin):
    r = (await admin.get("/api/presence")).json()
    assert r["state"] == "unset" and not r["health"]["ok"]


async def test_pet_mode_speaks_when_the_notification_service_is_off(app, admin, t0, monkeypatch):
    await setup(admin, app)
    assert (await admin.post("/api/modules/notifications/disable")).status_code == 200
    async with db.session() as s:
        row = await core.locked(s)
        row.data = {"pet": {"on": True}}
        await s.commit()
    await pet(app, monkeypatch, t0, readings(90))
    await pet(app, monkeypatch, t0 + M, readings(90))
    assert [(d.severity, d.status) for d in await every(Spoken)] == [("critical", "queued")]
