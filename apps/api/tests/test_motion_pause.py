"""No automation runs while the RV is moving (Luke, 2027-01-01)."""

from datetime import UTC, datetime, timedelta

from rvcc.db import db
from rvcc.modules import outlets
from rvcc.modules.alerts import rules as alert_rules
from rvcc.modules.automations import engine
from rvcc.modules.control_center import telemetry
from rvcc.modules.location import motion
from rvcc.modules.outlets.models import OutletRun

from .test_automations import HATCH_LIGHT, NIGHT, PORCH, change, fast, ready, state  # noqa: F401  (fixture)
from .test_homeassistant import poll
from .test_outlets import BLOWUPS, CT, LIGHTS, wyze  # noqa: F401  (fixture)
from .test_outlets import setup as setup_outlets
from .test_smart_devices import HATCH, argus, set_state  # noqa: F401  (fixture)

MIN = timedelta(minutes=1)


async def gps(moving, at, source="gpsd"):
    async with db.session() as s:
        await motion.record(s, telemetry.Reading("location.fix", {"moving": moving}, source=source, observed_at=at))


async def tick(app):
    async with db.session() as s:
        await engine.evaluate(s, app.state.registry)
    await engine.wait_idle()


async def rule(admin):
    return (await admin.get("/api/automations")).json()[0]


def test_hold_survives_red_lights_and_tunnels_but_not_forever():
    v = {"moving": False, "last_moving_at": NIGHT.isoformat()}
    assert motion.judge(None, NIGHT, 5 * MIN) is None
    assert motion.judge({"moving": False, "last_moving_at": None}, NIGHT, 5 * MIN) is None
    assert motion.judge(v, NIGHT + 4 * MIN, 5 * MIN) == motion.Hold(False, NIGHT + 5 * MIN)
    assert motion.judge(v, NIGHT + 5 * MIN, 5 * MIN) is None
    lost = {**v, "moving": True}  # no fix since: still on the road
    assert motion.judge(lost, NIGHT + 30 * MIN, 5 * MIN).moving
    assert motion.judge(lost, NIGHT + 61 * MIN, 5 * MIN) is None


async def test_only_a_gps_in_the_rv_counts(admin, app):
    await gps(True, NIGHT, source="phone")
    async with db.session() as s:
        assert await motion.hold(s, app.state.registry, NIGHT) is None


async def test_nothing_runs_while_moving_nor_is_caught_up_on(admin, app, argus, fast):  # noqa: F811
    await ready(admin, app, argus)
    assert (await admin.post("/api/automations", json=HATCH_LIGHT)).status_code == 201
    aid = (await rule(admin))["id"]
    await gps(True, NIGHT)
    argus.calls.clear()
    await change(app, argus, HATCH, "on")
    assert (await admin.post(f"/api/automations/{aid}/run")).json()["result"] == "Not run: the RV is moving."
    assert (await admin.get("/api/automations/pause")).json()["paused"] is True
    await gps(False, NIGHT + MIN)  # a red light
    fast["now"] = NIGHT + 2 * MIN
    await tick(app)
    fast["now"] = NIGHT + 10 * MIN  # parked, hatch still open
    await tick(app)
    assert argus.calls == [] and not (await rule(admin))["active"]
    assert (await admin.get("/api/automations/pause")).json()["paused"] is False
    await change(app, argus, HATCH, "off")
    await change(app, argus, HATCH, "on")
    assert argus.calls == [("switch", "turn_on", {"entity_id": PORCH})]


async def test_sunset_and_alerts_on_the_road(admin, app, argus, fast):  # noqa: F811
    await ready(admin, app, argus)
    for name, trig in (("eve", {"type": "time", "at": "21:01"}), ("al", {"type": "alert", "severity": "critical"})):
        body = {"name": name, "triggers": [trig], "actions": [{"type": "light", "device": "porch_light", "on": True}], "end": "nothing"}
        assert (await admin.post("/api/automations", json=body)).status_code == 201
    await tick(app)
    await gps(True, NIGHT)
    argus.calls.clear()
    fast["now"] = NIGHT + 2 * MIN
    await tick(app)
    async with db.session() as s:
        await engine.on_alert(s, app.state.registry, {"title": "x", "severity": "critical", "module": "m"})
    await engine.wait_idle()
    await gps(False, NIGHT + 2 * MIN)
    fast["now"] = NIGHT + 8 * MIN
    await tick(app)
    assert argus.calls == []


async def test_driving_off_stops_what_runs_and_turns_its_light_off(admin, app, argus, fast):  # noqa: F811
    await ready(admin, app, argus)
    body = {**HATCH_LIGHT, "end": "actions", "end_actions": [{"type": "switch", "entity_id": "switch.other", "on": True}]}
    assert (await admin.post("/api/automations", json=body)).status_code == 201
    await change(app, argus, HATCH, "on")
    assert (await rule(admin))["active"]
    set_state(argus, PORCH, "on")
    await poll(app)
    argus.calls.clear()
    await gps(True, NIGHT)
    await tick(app)
    await change(app, argus, HATCH, "off")
    assert argus.calls == [("switch", "turn_off", {"entity_id": PORCH})]  # once, and not the Afterwards
    a = await rule(admin)
    assert not a["active"] and "the RV is moving" in a["last_result"]


async def test_can_be_turned_off(admin, app, argus):  # noqa: F811
    await ready(admin, app, argus)
    assert (await admin.put("/api/modules/location/settings", json={"pause_while_moving": False})).status_code == 200
    assert (await admin.post("/api/automations", json=HATCH_LIGHT)).status_code == 201
    await gps(True, NIGHT)
    argus.calls.clear()
    await change(app, argus, HATCH, "on")
    assert argus.calls == [("switch", "turn_on", {"entity_id": PORCH})]


async def test_alert_rules_switch_only_for_critical_alerts(admin, app, argus):  # noqa: F811
    await ready(admin, app, argus)
    r = await admin.post("/api/alerts/rules", json={"name": "r", "trigger": "alert", "severity": "warning", "cooldown_minutes": 0,
                                                    "actions": [{"type": "turn_on", "entity_id": PORCH}]})
    assert r.status_code == 201, r.text
    await gps(True, datetime.now(UTC))
    argus.calls.clear()
    await admin.post("/api/alerts/manual", json={"title": "Low", "severity": "warning"})
    await alert_rules.wait_for_actions()
    assert argus.calls == []
    assert "Low" in [a["title"] for a in (await admin.get("/api/alerts")).json()]  # the alert itself is raised
    await admin.post("/api/alerts/manual", json={"title": "Smoke", "severity": "critical"})
    await alert_rules.wait_for_actions()
    assert argus.calls == [("switch", "turn_on", {"entity_id": PORCH})]


async def test_outlet_schedules_and_timers(admin, app, wyze):  # noqa: F811
    await setup_outlets(admin, app, schedules=[{"key": "eve", "name": "Eve", "action": "on", "outlets": ["holiday_lights"],
                                                "trigger": "time", "at": "18:00", "enabled": True}])
    for key, action in (("holiday_lights", "on"), ("blowups", "off")):
        r = await admin.post(f"/api/outlets/outlets/{key}/timers", json={"action": action, "minutes": 1})
        assert r.status_code in (200, 201), r.text
    wyze.calls.clear()
    now = datetime.now(UTC) + 2 * MIN
    six = datetime(2026, 12, 15, 18, 1, tzinfo=CT)
    async with db.session() as s:
        await gps(True, now)
        await outlets.run_due(s, app.state.registry, now)
        assert wyze.calls == [("switch", "turn_off", {"entity_id": BLOWUPS})]
        await gps(True, six)
        assert await outlets.run_due(s, app.state.registry, six) == []
        assert (await s.get(OutletRun, "schedule:eve")).last_result == "Skipped: the RV is moving"
    assert len(wyze.calls) == 1
