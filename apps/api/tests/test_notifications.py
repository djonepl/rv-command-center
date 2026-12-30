"""The notification service against a mocked Home Assistant: who gets what, when, and what happens when it fails."""

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import select, text

from rvcc.core.contract import AlertCondition
from rvcc.db import db
from rvcc.modules import announcements as ann
from rvcc.modules import atlas
from rvcc.modules import homeassistant as ha
from rvcc.modules import notifications as n
from rvcc.modules.announcements.models import Delivery as Spoken
from rvcc.modules.atlas import words
from rvcc.modules.control_center.models import Alert
from rvcc.modules.notifications import delivery, logic, service
from rvcc.modules.notifications.models import Delivery, Item

from .test_announcements import argus, dest, drain, setup  # noqa: F401
from .test_homeassistant import FakeArgus, connect, poll

PHONE = "mobile_app_djs_iphone"
NOW = datetime(2026, 12, 30, 18, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def fresh(argus, monkeypatch):  # noqa: F811
    n._reset()
    monkeypatch.setattr(service, "_own", set())
    monkeypatch.setattr(atlas, "_said", {})
    monkeypatch.setattr(delivery, "no_internet", online)
    phones = httpx.Response(200, json=[{"domain": "notify", "services": {PHONE: {}, "persistent_notification": {}}}, {"domain": "light", "services": {}}])
    inner = FakeArgus.handler
    monkeypatch.setattr(FakeArgus, "handler", lambda self, r: phones if r.method == "GET" and r.url.path == "/api/services" else inner(self, r))


async def online(session):
    return False


async def offline(session):
    return True


async def phone(admin, *, critical=True, **over):
    r = await admin.post("/api/notifications/recipients", json={
        "name": "Luke", "devices": [{"service": f"notify.{PHONE}", "name": "Luke's iPhone", "critical_alerts": critical}], **over})
    assert r.status_code == 201, r.text
    return r.json()


async def ready(admin, **over):
    await connect(admin)
    return await phone(admin, **over)


async def settings(admin, **values):
    r = await admin.put("/api/modules/notifications/settings", json=values)
    assert r.status_code == 200, r.text


async def tell(app, key="water:fill:1:target", severity="warning", now=NOW, **over):
    async with db.session() as s:
        out = await n.notify(s, app.state.registry, n.Notice(**{"module": "water", "key": key, "severity": severity, "title": "Fill target reached",
                                                                "text": "Shut off the water now.", **over}), now)
        await s.commit()
        return out


async def over(app, key, now=NOW):
    async with db.session() as s:
        count = await n.resolve(s, key, now=now)
        await s.commit()
        return count


async def work(app, now=NOW):
    async with db.session() as s:
        await delivery.process(s, app.state.registry, now, wait=True)


def pushed(argus):  # noqa: F811
    return [c[2] for c in argus.calls if c[0] == "notify"]


async def everything(model, **where):
    async with db.session() as s:
        q = select(model).order_by(model.created_at)
        for k, v in where.items():
            q = q.where(getattr(model, k) == v)
        return list((await s.execute(q)).scalars())


# ---- pure rules ---------------------------------------------------------------------------------------------------------
def test_what_a_phone_is_sent():
    kw = dict(title="Fill target reached", message="Shut off the water now.", tag="t", category="water", url="https://rv/x", volume=0.8)
    p = logic.payload(platform="ios", severity="critical", critical=True, **kw)
    assert p["title"] == "Fill target reached" and p["message"] == "Shut off the water now."
    assert p["data"]["push"] == {"interruption-level": "critical", "sound": {"name": "default", "critical": 1, "volume": 0.8}}
    assert p["data"]["url"] == "https://rv/x" and p["data"]["tag"] == "t"
    p = logic.payload(platform="ios", severity="critical", critical=False, **kw)
    assert p["data"]["push"] == {"interruption-level": "time-sensitive"}  # not permitted for this phone
    p = logic.payload(platform="ios", severity="info", critical=True, **kw)
    assert p["title"] == "Atlas" and p["data"]["push"] == {"interruption-level": "active"}
    p = logic.payload(platform="android", severity="critical", critical=True, **kw)
    assert p["data"]["channel"] == "alarm_stream" and p["data"]["ttl"] == 0 and p["data"]["clickAction"] == "https://rv/x"


@pytest.mark.parametrize("severity", list(logic.RANK))
@pytest.mark.parametrize("platform", ["ios", "android"])
def test_every_payload_passes_the_home_assistant_guard(severity, platform):
    p = logic.payload(platform=platform, severity=severity, title="command_dnd", message="command_dnd", tag="t", category="water",
                      url="https://rv/x", critical=True, volume=1)
    ha._check_service("notify", PHONE, p)
    ha._check_service("notify", PHONE, logic.clear_payload("t"))


def test_only_phones_and_no_commands():
    for service_name in ("persistent_notification", "smtp", "mobile_app_", "mobile_app_x/../../y"):
        with pytest.raises(ha.NotAllowed):
            ha._check_service("notify", service_name, {"message": "Hi"})
    for bad in ({"message": "command_volume_level"}, {"message": "request_location_update"}, {"message": "Hi", "target": "x"}, {"message": ""},
                {"message": "Hi", "data": {"actions": []}}, {"message": "Hi", "data": {"url": "javascript:x"}}):
        with pytest.raises(ha.NotAllowed):
            ha._check_service("notify", PHONE, bad)


def test_categories_of_alerts():
    c = logic.categorize
    assert c("compass:tank:gray1", "compass") == "tanks" and c("propane:drv:level", "propane") == "propane"
    assert c("propane:drv:battery", "propane") == "sensors" and c("smart:leak:sink", "smart_devices") == "security"
    assert c("smart:temperature_above:x", "smart_devices", "Refrigerator: too warm") == "fridge"
    assert c("smart:temperature_above:x", "smart_devices", "Bedroom: too warm") == "climate"
    assert c("network:offline", "network") == "internet" and c("rule:1", "alerts") == "other" and c("water:flow", "water") == "water"
    assert set(logic._MODULES.values()) <= set(logic.CATEGORIES)


def test_quiet_hours_let_urgent_things_through():
    night = datetime(2026, 1, 1, 23, 30)
    q = lambda sev, allow="urgent", at=night, on=True: logic.quiet(at, on, "22:00", "07:00", allow, sev)  # noqa: E731
    assert q("info") and q("warning") and not q("urgent") and not q("critical")
    assert q("urgent", "critical") and not q("critical", "critical") and q("critical", "none")
    assert not q("info", at=datetime(2026, 1, 1, 12)) and not q("info", on=False)


def test_numbers_are_digits_on_a_screen():
    d = words.digits
    assert d("sixty-six percent") == "66%" and d("forty-one degrees") == "41°" and d("twelve gallons") == "12 gallons"
    assert d("one thousand two hundred") == "1200" and d("two thirds") == "two thirds" and d("storage hatch") == "storage hatch"
    for i in (0, 7, 19, 20, 42, 100, 115, 999, 1000, 8421, 120000):
        assert d(words.number_words(i)) == str(i)
    assert words.written_value("message", "One of the doors is open") == "One of the doors is open"


# ---- sending --------------------------------------------------------------------------------------------------------------
async def test_a_notice_reaches_the_phone_and_accepted_is_not_received(admin, app, argus):  # noqa: F811
    await ready(admin)
    await settings(admin, public_url="https://rv.example.com/")
    assert await tell(app, severity="critical", url="/water") == "new"
    await work(app)
    p = pushed(argus)[0]
    assert p["message"] == "Shut off the water now." and p["data"]["push"]["sound"]["critical"] == 1
    d = (await everything(Delivery, channel="push"))[0]
    assert d.status == "accepted" and "does not confirm" in d.detail and d.opened_at is None
    assert p["data"]["url"] == f"https://rv.example.com/notifications?open={d.id}"
    r = await admin.post(f"/api/notifications/opened/{d.id}")
    assert r.json()["deliveries"][-1]["opened_at"] or any(x["opened_at"] for x in r.json()["deliveries"])
    assert (await admin.get("/api/notifications/status")).json()["last_success"]["opened_at"]


async def test_the_same_key_is_sent_once_and_gets_worse_at_once(admin, app, argus):  # noqa: F811
    await ready(admin)
    assert await tell(app) == "new"
    assert await tell(app) == "refreshed"
    await work(app)
    assert await tell(app, text="Newer words.") == "refreshed"
    await work(app, NOW + timedelta(seconds=30))
    assert len(pushed(argus)) == 1
    assert await tell(app, severity="critical", text="Now!") == "escalated"
    await work(app, NOW + timedelta(seconds=31))
    assert [p["message"] for p in pushed(argus)] == ["Shut off the water now.", "Now!"]


async def test_two_at_the_same_moment_make_one(admin, app, argus):  # noqa: F811
    await ready(admin)
    await asyncio.gather(*(tell(app) for _ in range(5)))
    await work(app)
    assert len(pushed(argus)) == 1 and len(await everything(Item)) == 1


async def test_once_and_cooldown(admin, app, argus):  # noqa: F811
    await ready(admin)
    await tell(app, key="a", once=True)
    await over(app, "a")
    assert await tell(app, key="a", once=True, now=NOW + timedelta(days=2)) == "suppressed"
    await tell(app, key="b")
    await work(app)
    await over(app, "b")
    assert await tell(app, key="b", now=NOW + timedelta(minutes=5)) == "suppressed"
    assert await tell(app, key="b", now=NOW + timedelta(minutes=11)) == "new"
    await tell(app, key="c", severity="critical")
    await over(app, "c")
    assert await tell(app, key="c", severity="critical", now=NOW + timedelta(seconds=30)) == "suppressed"
    assert await tell(app, key="c", severity="critical", now=NOW + timedelta(seconds=61)) == "new"  # urgent things wait a minute at most


async def test_repeats_go_on_after_seen_until_it_is_over(admin, app, argus):  # noqa: F811
    await ready(admin)
    kw = dict(severity="critical", repeat_seconds=60, ack_stops=False, group="water:fill:1")
    await tell(app, **kw)
    await work(app)
    item = (await everything(Item))[0]
    assert (await admin.post(f"/api/notifications/items/{item.id}/ack")).json()["acknowledged_at"]
    await work(app, NOW + timedelta(seconds=59))
    assert len(pushed(argus)) == 1
    for minute in (1, 2):
        await tell(app, now=NOW + timedelta(minutes=minute), text=f"Still running, {minute}.", **kw)
        await work(app, NOW + timedelta(minutes=minute))
    assert [p["message"] for p in pushed(argus)][1:] == ["Still running, 1.", "Still running, 2."]
    assert await over(app, "water:fill:1", NOW + timedelta(minutes=2, seconds=5)) == 1
    await work(app, NOW + timedelta(minutes=5))
    assert [p["message"] for p in pushed(argus)][3:] == ["clear_notification"]  # the old warning leaves the lock screen


async def test_seen_stops_ordinary_repeats(admin, app, argus):  # noqa: F811
    await ready(admin)
    await tell(app, repeat_seconds=60)
    await work(app)
    item = (await everything(Item))[0]
    await admin.post(f"/api/notifications/items/{item.id}/ack")
    await work(app, NOW + timedelta(minutes=2))
    assert len(pushed(argus)) == 1


async def test_repeats_end_when_nobody_confirms_them_any_more(admin, app, argus):  # noqa: F811
    await ready(admin)
    await tell(app, severity="critical", repeat_seconds=60)
    for m in range(12):
        await work(app, NOW + timedelta(minutes=m))
    assert len(pushed(argus)) == 5 and (await everything(Item))[0].state == "expired"


async def test_repeats_survive_a_restart(admin, app, argus):  # noqa: F811
    await ready(admin)
    await tell(app, severity="critical", repeat_seconds=60)
    await work(app)
    async with db.session() as s:  # killed while sending the next one
        await s.execute(text("update notifications_deliveries set status = 'sending'"))
        await s.commit()
    n._reset()
    await work(app, NOW + timedelta(seconds=10))
    assert len(pushed(argus)) == 2  # rather twice than not at all
    await work(app, NOW + timedelta(seconds=70))
    assert len(pushed(argus)) == 3


async def test_a_newer_notice_of_the_group_replaces_unsent_ones(admin, app, argus):  # noqa: F811
    await ready(admin)
    await tell(app, key="f:75", severity="info", group="f")
    await tell(app, key="f:95", group="f", text="Nearly full.")
    await work(app)
    assert [p["message"] for p in pushed(argus)] == ["Nearly full."]
    assert {i.key: i.state for i in await everything(Item)} == {"f:75": "superseded", "f:95": "active"}
    await tell(app, key="f:100", severity="critical", group="f")
    await tell(app, key="f:note", severity="info", group="f")
    assert {i.key: i.state for i in await everything(Item)}["f:100"] == "active"  # a lesser one never ends a critical one


async def test_failure_is_retried_later_and_said_in_the_rv(admin, app, argus):  # noqa: F811
    await setup(admin, app, dest())
    await phone(admin)
    await settings(admin, speech=False)
    argus.service_status = 500
    await tell(app)
    await work(app)
    d = (await everything(Delivery, channel="push"))[0]
    assert d.status == "queued" and d.attempts == 1 and "Trying again" in d.detail and d.next_attempt_at > datetime.now(UTC)
    said = await everything(Delivery, channel="speech")
    assert len(said) == 1 and said[0].fallback and "could not be reached" in said[0].detail
    argus.service_status = 200
    await work(app, datetime.now(UTC) - timedelta(seconds=5))
    assert len(pushed(argus)) == 1  # not before its time
    async with db.session() as s:
        await s.execute(text("update notifications_items set expires_at = now() + interval '1 hour'"))
        await s.commit()
    await work(app, datetime.now(UTC) + timedelta(seconds=30))
    assert (await everything(Delivery, channel="push"))[0].status == "accepted"
    assert len(await everything(Delivery, channel="speech")) == 1


async def test_gives_up_and_reports_the_failure(admin, app, argus):  # noqa: F811
    await ready(admin)
    await settings(admin, max_attempts=1)
    argus.service_status = 500
    await tell(app)
    await work(app)
    st = (await admin.get("/api/notifications/status")).json()
    assert st["last_failure"]["to"] == "Luke's iPhone" and "Sonos is offline" in st["last_failure"]["detail"] and st["last_success"] is None


async def test_nothing_outdated_is_sent(admin, app, argus):  # noqa: F811
    await ready(admin)
    argus.service_status = 500
    await tell(app, severity="critical")
    await work(app)
    await over(app, "water:fill:1:target")
    argus.service_status = 200
    argus.calls.clear()
    await work(app, NOW + timedelta(days=1))
    assert pushed(argus) == []
    await tell(app, key="late", severity="info")
    await work(app, NOW + timedelta(minutes=11))
    assert pushed(argus) == [] and (await everything(Item, key="late"))[0].state == "expired"


async def test_without_internet_atlas_says_it_and_the_phone_gets_it_later(admin, app, argus, monkeypatch):  # noqa: F811
    await setup(admin, app, dest())
    await phone(admin)
    await settings(admin, speech=False)
    monkeypatch.setattr(delivery, "no_internet", offline)
    now = datetime.now(UTC)
    await tell(app, now=now)
    await work(app, now)
    d = (await everything(Delivery, channel="push"))[0]
    assert d.status == "accepted" and d.offline and "may not have arrived" in d.detail
    assert (await everything(Delivery, channel="speech"))[0].fallback
    await work(app, now + timedelta(seconds=5))
    assert len(pushed(argus)) == 1
    monkeypatch.setattr(delivery, "no_internet", online)
    await work(app, now + timedelta(seconds=10))
    await work(app, now + timedelta(seconds=20))
    assert len(pushed(argus)) == 2


# ---- preferences --------------------------------------------------------------------------------------------------------------
async def test_who_gets_what(admin, app, argus, monkeypatch):  # noqa: F811
    r = await ready(admin, categories={"water": "urgent"})
    await tell(app, key="1")
    await tell(app, key="2", severity="urgent")
    await tell(app, key="3", module="propane")
    await tell(app, key="4", module="propane", severity="info")  # below the household's level
    await work(app)
    names = {i.id: i.key for i in await everything(Item)}
    assert sorted([names[d.item_id] for d in await everything(Delivery, channel="push")]) == ["2", "3"]
    body = {k: r[k] for k in ("name", "devices")} | {"quiet_hours": True, "quiet_start": "17:00", "quiet_end": "19:00"}
    body["devices"] = [{k: v for k, v in d.items() if k != "available"} for d in body["devices"]]
    assert (await admin.put(f"/api/notifications/recipients/{r['id']}", json=body)).status_code == 200
    argus.calls.clear()
    await tell(app, key="5")
    await tell(app, key="6", severity="critical")
    await work(app)
    assert len(pushed(argus)) == 1 and (await everything(Delivery, status="skipped", channel="push"))[0].detail == "Quiet hours."


async def test_people_set_their_own_preferences_but_not_their_phones(admin, app, make_client):
    r = await admin.post("/api/users", json={"username": "erica", "display_name": "Erica", "password": "erica-pass-1", "role": "adult"})
    assert r.status_code == 201, r.text
    erica = await make_client("erica", "erica-pass-1")
    r = await erica.put("/api/notifications/me", json={"quiet_hours": True, "categories": {"weather": "off", "nonsense": "off"}, "devices": [{"service": "x"}]})
    assert r.status_code == 200 and r.json()["devices"] == [] and r.json()["categories"] == {"weather": "off"}
    assert (await erica.get("/api/notifications/me")).json()["quiet_hours"] is True
    for call in (erica.get("/api/notifications/recipients"), erica.post("/api/notifications/test", json={"recipient_id": str(uuid.uuid4())})):
        assert (await call).status_code == 403


async def test_a_wrong_phone_is_refused(admin):
    r = await admin.post("/api/notifications/recipients", json={"name": "X", "devices": [{"service": "notify.smtp_everyone", "name": "X"}]})
    assert r.status_code == 422


async def test_off_means_off_and_the_caller_hears_it(admin, app, argus):  # noqa: F811
    await ready(admin)
    await settings(admin, active=False)
    assert await tell(app) == "off"
    await settings(admin, active=True)
    assert (await admin.post("/api/modules/notifications/disable")).status_code == 200
    assert await tell(app) == "off" and await everything(Item) == []


async def test_a_broken_notice_does_not_spoil_the_callers_work(admin, app):
    async with db.session() as s:
        s.add(Alert(id=uuid.uuid4(), key="x", severity="info", title="Kept", module="water", raised_at=NOW))
        assert await n.notify(s, app.state.registry, n.Notice(module="w" * 99, key="k", severity="info", title="t", text="t")) == "off"
        assert await n.notify(s, app.state.registry, n.Notice(module="w", key="k", severity="loud", title="t", text="t")) == "off"
        await s.commit()
    assert len(await everything_alert()) == 1


async def everything_alert():
    async with db.session() as s:
        return list((await s.execute(select(Alert))).scalars())


async def test_inbox_shows_current_notices_only(admin, app, argus):  # noqa: F811
    await ready(admin)
    await tell(app, key="1", severity="critical", ack_stops=False, repeat_seconds=60)
    await tell(app, key="2")
    await work(app)
    get = lambda: admin.get("/api/notifications/inbox")  # noqa: E731
    got = (await get()).json()["items"]
    assert [i["severity"] for i in got] == ["critical", "warning"]
    for i in got:
        await admin.post(f"/api/notifications/items/{i['id']}/ack")
    assert [i["severity"] for i in (await get()).json()["items"]] == ["critical"]  # still going on
    await over(app, "1")
    assert (await get()).json()["items"] == []


# ---- alerts from every module -----------------------------------------------------------------------------------------------------
async def manual(admin, title="Propane delivery", severity="warning"):
    r = await admin.post("/api/alerts/manual", json={"title": title, "severity": severity, "detail": "At the gate."})
    await drain()
    return r.json()


async def test_every_alert_reaches_phones_but_not_twice(admin, app, argus):  # noqa: F811
    await ready(admin)
    a = await manual(admin)
    now = datetime.now(UTC)
    await work(app, now)
    await work(app, now + timedelta(minutes=1))
    assert len(pushed(argus)) == 1 and "ropane delivery" in pushed(argus)[0]["message"]
    assert (await admin.get("/api/notifications/inbox")).json()["items"] == []  # RVCC shows the alert itself
    await admin.post(f"/api/alerts/{a['id']}/clear")
    await drain()
    assert (await everything(Item))[0].state == "resolved"


async def test_cleared_or_seen_before_it_was_sent(admin, app, argus):  # noqa: F811
    await ready(admin)
    a, b = await manual(admin, "One"), await manual(admin, "Two")
    await admin.post(f"/api/alerts/{a['id']}/clear")
    await admin.post(f"/api/alerts/{b['id']}/ack")
    await work(app, datetime.now(UTC))
    await drain()
    await work(app, datetime.now(UTC))
    assert pushed(argus) == []


async def test_critical_alert_repeats_until_seen_when_wanted(admin, app, argus):  # noqa: F811
    await ready(admin)
    await settings(admin, alert_repeat_minutes=5, push_recovery=True)
    a = await manual(admin, "Fire", "critical")
    now = datetime.now(UTC)
    await work(app, now)
    await work(app, now + timedelta(minutes=5))
    assert len(pushed(argus)) == 2 and pushed(argus)[0]["message"] == "Fire. At the gate."
    await admin.post(f"/api/alerts/{a['id']}/ack")
    await drain()
    await work(app, now + timedelta(minutes=10))
    assert len(pushed(argus)) == 2
    await admin.post(f"/api/alerts/{a['id']}/clear")
    await drain()
    await work(app, datetime.now(UTC))
    assert len(pushed(argus)) == 3 and "Fire" in pushed(argus)[2]["message"]


async def test_a_module_can_speak_for_its_own_alerts(admin, app, argus, monkeypatch):  # noqa: F811
    await setup(admin, app, dest())
    await phone(admin)
    n.own_alerts("water:fill_")
    water = app.state.registry.get("water")

    async def conditions(session, registry):
        return [AlertCondition("water:fill_full", "critical", "Tank reached its target", "Close the water.", "water")]

    monkeypatch.setattr(water, "alert_conditions", conditions)
    await admin.post("/api/alerts/evaluate")
    await drain()
    await work(app, datetime.now(UTC))
    assert len(await everything_alert()) == 1 and pushed(argus) == [] and await everything(Spoken) == []
    await settings(admin, active=False)  # then the alert is spoken as before
    async with db.session() as s:
        await s.execute(text("delete from cc_alerts"))
        await s.commit()
    await admin.post("/api/alerts/evaluate")
    await drain()
    assert len(await everything(Spoken)) == 1


# ---- Atlas ---------------------------------------------------------------------------------------------------------------------------
async def test_atlas_words_with_digits_on_the_phone(admin, app, argus):  # noqa: F811
    await ready(admin)
    await tell(app, severity="info", event_id="water.fill_level", text="The tank is about 75 percent full.", values={"percent": "seventy-five percent"})
    await work(app)
    p = pushed(argus)[0]
    assert "75%" in p["message"] and p["message"] != "The tank is about 75 percent full."


@pytest.mark.parametrize("why", ["module off", "personality off", "slow", "broken", "unknown event"])
async def test_without_atlas_the_plain_words_are_sent(admin, app, argus, monkeypatch, why):  # noqa: F811
    await ready(admin)
    if why == "module off":
        assert (await admin.post("/api/modules/atlas/disable")).status_code == 200
    elif why == "personality off":
        await settings(admin, personality=False)
    elif why in ("slow", "broken"):
        async def bad(r):
            if why == "slow":
                await asyncio.sleep(5)
            raise RuntimeError
        monkeypatch.setitem(ann._wording, "reword", bad)
        monkeypatch.setattr(ann, "WORDING_SECONDS", 0.05)
    await tell(app, severity="info", event_id="nope" if why == "unknown event" else "water.fill_level", text="Plain.", values={"percent": "ten percent"})
    await work(app)
    assert pushed(argus)[0]["message"] == "Plain."


@pytest.mark.parametrize("severity", ["urgent", "critical"])
async def test_urgent_words_never_depend_on_atlas(admin, app, argus, monkeypatch, severity):  # noqa: F811
    await ready(admin)

    async def never(r):
        raise AssertionError("Atlas was asked")
    monkeypatch.setitem(ann._wording, "reword", never)
    await tell(app, severity=severity, event_id="water.fill_full", values={"percent": "ninety percent"})
    await work(app)
    assert pushed(argus)[0]["message"] == "Shut off the water now."


async def test_an_alert_has_the_same_words_everywhere(admin, app):
    a = {"key": "network:offline", "module": "network", "severity": "warning", "title": "No internet connection", "detail": "",
         "entity_id": None, "raised_at": NOW, "cleared_at": None}
    async with db.session():
        r = ann.WordingRequest("alert", "warning", "No internet connection.", datetime.now(UTC), a)
        one, two = await atlas.reword(r), await atlas.reword(r)
    assert one is not None and one == two and one.written


async def test_spoken_through_announcements_and_taken_back(admin, app, argus):  # noqa: F811
    await setup(admin, app, dest())
    await tell(app, severity="critical", now=(now := datetime.now(UTC)))
    await work(app, now)
    s = await everything(Spoken)
    assert [(x.message, x.severity, x.status) for x in s] == [("Shut off the water now.", "critical", "queued")]
    await over(app, "water:fill:1:target")
    assert (await everything(Spoken))[0].status == "cancelled"


# ---- tests, history, set-up -----------------------------------------------------------------------------------------------------------
async def test_test_buttons(admin, app, argus):  # noqa: F811
    await setup(admin, app, dest())
    r = await phone(admin, quiet_hours=True, quiet_start="00:00", quiet_end="23:59")
    out = (await admin.post("/api/notifications/test", json={"recipient_id": r["id"], "critical": True})).json()
    assert out["deliveries"][0]["status"] == "accepted" and out["critical_allowed"]
    assert pushed(argus)[0]["data"]["push"]["interruption-level"] == "critical"
    argus.service_status = 500
    out = (await admin.post("/api/notifications/test", json={"recipient_id": r["id"]})).json()
    assert out["deliveries"][0]["status"] == "failed" and "Trying again" not in out["deliveries"][0]["detail"]
    argus.service_status = 200
    out = (await admin.post("/api/notifications/test-speech")).json()
    assert out["deliveries"][0]["status"] == "accepted"
    assert await everything(Delivery, channel="speech") == []


async def test_status_knows_the_phones_of_home_assistant(admin, app):
    await connect(admin)
    st = (await admin.get("/api/notifications/status")).json()
    assert "no connection to Home Assistant" in st["problem"]
    await poll(app)
    assert (await admin.post("/api/notifications/phones/refresh")).json() == {"phones": [PHONE], "error": None}
    r = await phone(admin)
    assert r["devices"][0]["available"] is True
    assert (await admin.get("/api/notifications/status")).json()["problem"] is None
    gone = await admin.post("/api/notifications/recipients", json={"name": "Old", "devices": [{"service": "mobile_app_old", "name": "Old phone"}]})
    assert gone.json()["devices"][0]["available"] is False
    assert "Old phone" in (await admin.get("/api/notifications/status")).json()["problem"]


async def test_history_tells_the_whole_story(admin, app, argus):  # noqa: F811
    await ready(admin)
    await tell(app)
    await tell(app, key="other", module="propane")
    await work(app)
    r = (await admin.get("/api/notifications/items?category=water")).json()
    assert len(r["items"]) == 1 and {d["channel"] for d in r["items"][0]["deliveries"]} == {"push", "in_app", "speech"}
    assert (await admin.get("/api/notifications/items?limit=1")).json()["more"] is True
    assert "token" not in json.dumps(r).lower()


async def test_old_history_goes_active_stays(admin, app):
    await tell(app, key="old", now=NOW - timedelta(days=200))
    await over(app, "old", NOW - timedelta(days=200))
    await tell(app, key="kept", now=NOW - timedelta(days=200), expires_at=NOW + timedelta(days=1))
    async with db.session() as s:
        await delivery.housekeeping(s, n.NotificationSettings(), NOW)
    assert [i.key for i in await everything(Item)] == ["kept"]


def test_zone_is_used():
    assert NOW.astimezone(ZoneInfo("America/Chicago")).hour == 12
