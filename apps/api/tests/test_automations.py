"""Automations and colored scenes (0.28.0), against a mocked Home Assistant.

Lukas's examples (2026-12-20): when the outside hatch opens, turn on a light, but only between sunset and
sunrise; when a specific hatch opens, flash a light; set the RGB lamp to a color when something happens.
"""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from rvcc.db import db
from rvcc.modules.automations import engine, sun
from rvcc.modules.automations.schemas import Condition, Trigger
from rvcc.modules.control_center import telemetry

from .test_homeassistant import poll
from .test_smart_devices import HATCH, LAMP, argus, set_state, setup  # noqa: F401  (fixture)

PORCH = "switch.gd_compass_porch_light"
CHI = ZoneInfo("America/Chicago")
NIGHT = datetime(2026, 12, 21, 3, 0, tzinfo=UTC)  # 21:00 in Chicago
DAY = datetime(2026, 12, 20, 18, 0, tzinfo=UTC)  # noon in Chicago


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    async def instant(_):
        return None

    monkeypatch.setattr(engine, "_sleep", instant)
    clock = {"now": NIGHT}
    monkeypatch.setattr(engine, "now_utc", lambda: clock["now"])
    return clock


async def chicago():
    async with db.session() as s:
        await telemetry.write(s, "location", [telemetry.Reading(
            "location.fix", {"latitude": 41.88, "longitude": -87.63, "timezone": "America/Chicago"})], broadcast=False)


async def ready(admin, app, fake):
    set_state(fake, PORCH, "off")
    await setup(admin, app)
    await chicago()


def state(fake, eid):
    return next(s for s in fake.states if s["entity_id"] == eid)


async def change(app, fake, eid, value, **attrs):
    set_state(fake, eid, value, **attrs)
    await poll(app)
    await engine.wait_idle()


HATCH_LIGHT = {
    "name": "Hatch light at night",
    "triggers": [{"type": "entity", "entity_id": HATCH, "operator": "equals", "value": "on"}],
    "conditions": [{"type": "dark"}],
    "actions": [{"type": "light", "device": "porch_light", "on": True}],
    "end": "restore",
}


# ---- sun and time ------------------------------------------------------------------------------
def test_sunrise_and_sunset_follow_the_position():
    d = sun.sun_day(date(2026, 12, 20), 41.88, -87.63)  # Chicago: 7:15 / 16:22
    assert d.sunrise.astimezone(CHI).strftime("%H:%M") in ("07:14", "07:15")
    assert d.sunset.astimezone(CHI).strftime("%H:%M") in ("16:21", "16:22", "16:23")
    p = sun.sun_day(date(2026, 6, 21), 33.45, -112.07)  # Phoenix: 5:19 / 19:42
    assert p.sunset.astimezone(ZoneInfo("America/Phoenix")).strftime("%H:%M") in ("19:41", "19:42")
    assert sun.is_dark(NIGHT, 41.88, -87.63) and not sun.is_dark(DAY, 41.88, -87.63)
    # Offsets: 16:40 is dark with "sunset", but not with "30 min after sunset".
    t = datetime(2026, 12, 20, 22, 40, tzinfo=UTC)
    assert sun.is_dark(t, 41.88, -87.63) and not sun.is_dark(t, 41.88, -87.63, sunset_offset_min=30)
    assert sun.sun_day(date(2026, 12, 20), 78.2, 15.6).polar == "night"  # Svalbard in December


@pytest.mark.parametrize("hhmm,days,inside", [
    ("23:30", [], True), ("06:59", [], True), ("07:00", [], False), ("12:00", [], False), ("22:00", [], True),
    ("01:00", [4], True),  # Saturday 01:00 belongs to Friday night's window
    ("01:00", [5], False),
])
def test_time_window_crosses_midnight(hhmm, days, inside):
    h, m = map(int, hhmm.split(":"))
    local = datetime(2026, 12, 19 if hhmm < "12:00" else 18, h, m, tzinfo=CHI)  # Sat 19th early, Fri 18th late
    assert engine.in_window(local, "22:00", "07:00", days) is inside


def test_sun_and_time_triggers_come_due_once():
    ctx = engine.Ctx(datetime(2026, 12, 20, 22, 30, tzinfo=UTC), 41.88, -87.63, CHI)
    t = Trigger(type="sun", event="sunset")
    assert engine.due(t, ctx, ctx.now - timedelta(minutes=10)) is not None
    assert engine.due(t, ctx, ctx.now - timedelta(seconds=5)) is None  # already past last check
    late = engine.Ctx(datetime(2026, 12, 20, 23, 0, tzinfo=UTC), 41.88, -87.63, CHI)
    assert engine.due(t, late, late.now - timedelta(hours=1)) is None  # missed by more than 15 min
    tt = Trigger(type="time", at="19:00")
    at = engine.Ctx(datetime(2026, 12, 21, 1, 0, 5, tzinfo=UTC), None, None, CHI)  # 19:00:05 Chicago
    assert engine.due(tt, at, at.now - timedelta(seconds=10)) is not None
    assert engine.condition_ok(Condition(type="dark"), engine.Ctx(NIGHT))[0] is False  # no position: never guessed


# ---- Lukas's examples ----------------------------------------------------------------------------
async def test_hatch_turns_porch_light_on_at_night_and_back_off_when_closed(admin, app, argus):  # noqa: F811
    await ready(admin, app, argus)
    assert state(argus, PORCH)["state"] == "off"
    r = await admin.post("/api/automations", json=HATCH_LIGHT)
    assert r.status_code == 201, r.text
    argus.calls.clear()
    await change(app, argus, HATCH, "on")
    assert ("switch", "turn_on", {"entity_id": PORCH}) in argus.calls
    a = (await admin.get("/api/automations")).json()[0]
    assert a["active"] and a["last_fired_at"]
    argus.calls.clear()
    await change(app, argus, HATCH, "off")
    assert ("switch", "turn_off", {"entity_id": PORCH}) in argus.calls
    a = (await admin.get("/api/automations")).json()[0]
    assert not a["active"] and "put 1 light back" in a["last_result"]


async def test_hatch_in_daylight_does_nothing(admin, app, argus, fast):  # noqa: F811
    fast["now"] = DAY
    await ready(admin, app, argus)
    await admin.post("/api/automations", json=HATCH_LIGHT)
    argus.calls.clear()
    await change(app, argus, HATCH, "on")
    assert not [c for c in argus.calls if c[2].get("entity_id") == PORCH]
    a = (await admin.get("/api/automations")).json()[0]
    assert not a["active"] and "isn't dark yet" in a["last_result"]


async def test_already_open_when_saved_does_not_fire(admin, app, argus):  # noqa: F811
    await ready(admin, app, argus)
    await change(app, argus, HATCH, "on")
    await admin.post("/api/automations", json=HATCH_LIGHT)
    argus.calls.clear()
    await poll(app)
    assert (await admin.post("/api/automations/evaluate")).status_code == 204
    await engine.wait_idle()
    assert argus.calls == []
    # It fires the next time the hatch opens.
    await change(app, argus, HATCH, "off")
    await change(app, argus, HATCH, "on")
    assert ("switch", "turn_on", {"entity_id": PORCH}) in argus.calls


async def test_lamp_turns_red_and_goes_back_to_its_warm_white(admin, app, argus):  # noqa: F811
    await ready(admin, app, argus)
    lamp = state(argus, LAMP)["attributes"]
    assert lamp["color_mode"] == "color_temp" and lamp["color_temp_kelvin"] == 2702
    r = await admin.post("/api/automations", json={
        "name": "Hatch: lamp red", "triggers": HATCH_LIGHT["triggers"],
        "actions": [{"type": "light", "device": "desk_lamp", "hs_color": [0, 100], "brightness_pct": 80}]})
    assert r.status_code == 201, r.text
    await change(app, argus, HATCH, "on")
    assert ("light", "turn_on", {"entity_id": LAMP, "brightness_pct": 80, "hs_color": [0, 100]}) in argus.calls
    argus.calls.clear()
    await change(app, argus, HATCH, "off")
    assert argus.calls[-1] == ("light", "turn_on", {"entity_id": LAMP, "brightness_pct": 100, "color_temp_kelvin": 2702})


async def test_flash_in_a_color_then_back(admin, app, argus):  # noqa: F811
    await ready(admin, app, argus)
    await admin.post("/api/automations", json={
        "name": "Hatch: flash", "end": "nothing", "triggers": HATCH_LIGHT["triggers"],
        "actions": [{"type": "flash", "device": "desk_lamp", "times": 2, "hs_color": [240, 100]}]})
    argus.calls.clear()
    await change(app, argus, HATCH, "on")
    lamp = [(c[1], c[2].get("hs_color"), c[2].get("color_temp_kelvin")) for c in argus.calls if c[2].get("entity_id") == LAMP]
    assert lamp == [("turn_on", [240, 100], None), ("turn_off", None, None)] * 2 + [("turn_on", None, 2702)]


async def test_flash_until_the_hatch_closes(admin, app, argus, fast, monkeypatch):  # noqa: F811
    await ready(admin, app, argus)
    r = await admin.post("/api/automations", json={
        "name": "Hatch: flash porch", "triggers": HATCH_LIGHT["triggers"],
        "actions": [{"type": "flash", "device": "porch_light", "until_end": True}]})
    assert r.status_code == 201, r.text
    # Each flash step moves the clock on, so "until it ends" stops at the 30-minute cap in this test.
    async def tick(_):
        fast["now"] += timedelta(minutes=5)

    monkeypatch.setattr(engine, "_sleep", tick)
    await change(app, argus, HATCH, "on")
    porch = [c[1] for c in argus.calls if c[2].get("entity_id") == PORCH]
    assert porch[:2] == ["turn_on", "turn_off"] and 2 <= porch.count("turn_on") <= 4
    assert state(argus, PORCH)["state"] == "off"


async def test_colored_scene_from_an_automation(admin, app, argus):  # noqa: F811
    await ready(admin, app, argus)
    r = await admin.put("/api/compass/scenes", json={"scenes": [{"key": "movie", "name": "Movie night", "actions": [
        {"device": "desk_lamp", "on": True, "brightness_pct": 30, "hs_color": [280, 90]},
        {"device": "kitchen_ceiling", "on": False}]}]})
    assert r.status_code == 200, r.text
    bad = await admin.put("/api/compass/scenes", json={"scenes": [{"key": "x", "name": "X", "actions": [
        {"device": "kitchen_ceiling", "on": True, "hs_color": [0, 100]}]}]})
    assert bad.status_code == 422 and "not a color light" in bad.text
    r = await admin.post("/api/automations", json={
        "name": "Sunset movie", "triggers": [{"type": "sun", "event": "sunset"}],
        "actions": [{"type": "scene", "scene": "movie"}]})
    assert r.status_code == 201, r.text
    aid = r.json()["id"]
    argus.calls.clear()
    res = (await admin.post(f"/api/automations/{aid}/run")).json()
    await engine.wait_idle()
    assert "Run by hand" in res["result"]
    assert ("light", "turn_on", {"entity_id": [LAMP], "brightness_pct": 30, "hs_color": [280, 90]}) in argus.calls
    assert ("light", "turn_off", {"entity_id": ["light.gd_compass_kitchen_ceiling_light"]}) in argus.calls
    a = (await admin.get("/api/automations")).json()[0]
    assert not a["active"]  # sunset trigger without "End after": nothing to wait for


async def test_sunset_trigger_fires_once_from_the_job(admin, app, argus, fast):  # noqa: F811
    await ready(admin, app, argus)
    await admin.post("/api/automations", json={
        "name": "Porch at sunset", "triggers": [{"type": "sun", "event": "sunset", "offset_minutes": 10}],
        "actions": [{"type": "light", "device": "porch_light"}], "end_after_minutes": 60})
    fast["now"] = datetime(2026, 12, 20, 22, 25, tzinfo=UTC)  # before sunset + 10
    await admin.post("/api/automations/evaluate")
    argus.calls.clear()
    fast["now"] = datetime(2026, 12, 20, 22, 35, tzinfo=UTC)
    await admin.post("/api/automations/evaluate")
    await engine.wait_idle()
    assert argus.calls == [("switch", "turn_on", {"entity_id": PORCH})]
    await admin.post("/api/automations/evaluate")
    await engine.wait_idle()
    assert len(argus.calls) == 1
    a = (await admin.get("/api/automations")).json()[0]
    assert a["active"] and a["ends_at"]
    # An hour later it ends and puts the porch light back off.
    fast["now"] += timedelta(minutes=61)
    await admin.post("/api/automations/evaluate")
    await engine.wait_idle()
    assert argus.calls[-1] == ("switch", "turn_off", {"entity_id": PORCH})


async def test_alert_trigger_and_stop(admin, app, argus):  # noqa: F811
    from rvcc.core.events import Event
    from rvcc.modules import automations

    await ready(admin, app, argus)
    r = await admin.post("/api/automations", json={
        "name": "Critical: lamp red", "triggers": [{"type": "alert", "severity": "critical"}],
        "actions": [{"type": "light", "device": "desk_lamp", "hs_color": [0, 100]}], "end_after_minutes": 5})
    aid = r.json()["id"]
    alert = (await admin.post("/api/alerts/manual", json={"title": "Smoke", "severity": "critical"})).json()
    automations._registry_ref["registry"] = app.state.registry
    argus.calls.clear()
    async with db.session() as s:
        await automations._on_alert(Event(id=alert["id"], type="alert.raised", payload={
            "id": alert["id"], "key": alert["key"], "severity": "critical", "title": "Smoke"},
            created_at=engine.now_utc()), s)
    await engine.wait_idle()
    assert argus.calls[0] == ("light", "turn_on", {"entity_id": LAMP, "hs_color": [0, 100]})
    argus.calls.clear()
    assert (await admin.post(f"/api/automations/{aid}/stop")).status_code == 200
    await engine.wait_idle()
    assert argus.calls[-1] == ("light", "turn_on", {"entity_id": LAMP, "brightness_pct": 100, "color_temp_kelvin": 2702})


async def test_validation(admin, app, argus):  # noqa: F811
    await ready(admin, app, argus)
    base = {"name": "X", "triggers": HATCH_LIGHT["triggers"]}
    r = await admin.post("/api/automations", json={**base, "actions": [{"type": "light", "device": "nope"}]})
    assert r.status_code == 422 and "No light" in r.text
    r = await admin.post("/api/automations", json={**base, "actions": [{"type": "light", "device": "porch_light",
                                                                         "hs_color": [0, 100]}]})
    assert r.status_code == 422 and "not a color light" in r.text
    r = await admin.post("/api/automations", json={**base, "actions": [{"type": "switch", "entity_id": "lock.door"}]})
    assert r.status_code == 422
    r = await admin.post("/api/automations", json={"name": "X", "triggers": [{"type": "time", "at": "19:00"}],
                                                   "actions": [{"type": "flash", "device": "porch_light", "until_end": True}]})
    assert r.status_code == 422 and "needs an end" in r.text
    opts = (await admin.get("/api/automations/options")).json()
    assert any(s["entity_id"] == HATCH and s["role"] == "contact" for s in opts["sensors"])
    lamp = next(x for x in opts["lights"] if x["key"] == "desk_lamp")
    assert lamp["color"] and lamp["white"] and opts["sun"]["known"] and opts["sun"]["sunset"]
