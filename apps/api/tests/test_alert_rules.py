"""Custom alert rules, alert actions (flash a light, run a Home Assistant script), manual alerts and Seen-all."""

import pytest

from rvcc.modules.alerts import rules as alert_rules

from .test_compass import GD, argus  # noqa: F401  (fixture)
from .test_homeassistant import connect, poll

VOLTS = f"sensor.{GD}_system_voltage"  # 14.06 V in the fake Home Assistant
KITCHEN = f"light.{GD}_kitchen_ceiling_light"  # on at 255
BEDROOM = f"light.{GD}_bedroom_light"  # off


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    async def instant(_):
        return None

    monkeypatch.setattr(alert_rules, "_sleep", instant)


async def _active(admin):
    return {a["title"]: a for a in (await admin.get("/api/alerts")).json()}


async def _check(admin):
    assert (await admin.post("/api/alerts/evaluate")).status_code == 204
    await alert_rules.wait_for_actions()


@pytest.mark.parametrize("op,value,state,found,hit", [
    ("above", "14", "14.06", True, True), ("above", "14.5", "14.06", True, False),
    ("below", "12.2", "11.9", True, True), ("equals", "on", "ON", True, True), ("not_equals", "on", "off", True, True),
    ("above", "1", "unavailable", True, False), ("not_equals", "on", "unknown", True, False),
    ("unavailable", "", "unavailable", True, True), ("unavailable", "", None, False, True),
    ("unavailable", "", "12", True, False), ("above", "x", "12", True, False),
])
def test_matches(op, value, state, found, hit):
    assert alert_rules.matches(op, value, state, found) is hit


async def test_entity_rule_raises_flashes_and_clears(admin, app, argus):  # noqa: F811
    await connect(admin)
    await poll(app)
    r = await admin.post("/api/alerts/rules", json={
        "name": "House battery high", "severity": "critical", "entity_id": VOLTS, "operator": "above", "value": "14",
        "actions": [{"type": "flash", "entity_id": KITCHEN, "times": 2}]})
    assert r.status_code == 201, r.text
    rule = r.json()
    await _check(admin)
    a = (await _active(admin))["House battery high"]
    assert a["severity"] == "critical" and "is above 14" in a["detail"] and "14.06 V" in a["detail"]
    # Kitchen was on at full brightness: off, on, off, on, then its brightness back.
    assert [(d, s) for d, s, _ in argus.calls] == [("light", "turn_off"), ("light", "turn_on")] * 2 + [("light", "turn_on")]
    assert argus.calls[-1][2] == {"entity_id": KITCHEN, "brightness_pct": 100}
    rules = (await admin.get("/api/alerts/rules")).json()
    assert rules[0]["last_result"] == "Ran 1 action." and rules[0]["last_fired_at"]

    # Still true on the next check: no repeat flashing.
    argus.calls.clear()
    await _check(admin)
    assert argus.calls == []

    # The condition goes away: the alert clears by itself.
    r = await admin.put(f"/api/alerts/rules/{rule['id']}", json={**rule, "value": "15"})
    assert r.status_code == 200, r.text
    await _check(admin)
    assert "House battery high" not in await _active(admin)


async def test_for_minutes_waits(admin, app, argus):  # noqa: F811
    await connect(admin)
    await poll(app)
    await admin.post("/api/alerts/rules", json={"name": "Volts", "entity_id": VOLTS, "operator": "above", "value": "1",
                                                "for_minutes": 10})
    await _check(admin)
    assert "Volts" not in await _active(admin)
    rule = (await admin.get("/api/alerts/rules")).json()[0]
    assert rule["condition_since"] is not None


async def test_alert_trigger_runs_script_on_matching_alerts_with_cooldown(admin, app, argus, make_client):  # noqa: F811
    await connect(admin)
    await poll(app)
    r = await admin.post("/api/alerts/rules", json={
        "name": "Wake the house", "trigger": "alert", "severity": "critical",
        "actions": [{"type": "script", "entity_id": "script.rv_alarm"}, {"type": "turn_on", "entity_id": BEDROOM,
                                                                         "brightness_pct": 40}]})
    assert r.status_code == 201, r.text
    # A warning is below the rule's level: nothing runs.
    assert (await admin.post("/api/alerts/manual", json={"title": "Low fuel", "severity": "warning"})).status_code == 201
    await alert_rules.wait_for_actions()
    assert argus.calls == []
    r = await admin.post("/api/alerts/manual", json={"title": "Smoke in the bunk room", "severity": "critical"})
    await alert_rules.wait_for_actions()
    assert argus.calls[0] == ("script", "turn_on", {"entity_id": "script.rv_alarm", "variables": {
        "title": "Smoke in the bunk room", "detail": "", "severity": "critical", "key": r.json()["key"], "module": "manual"}})
    assert argus.calls[1] == ("light", "turn_on", {"entity_id": BEDROOM, "brightness_pct": 40})
    # Cool-down: a second critical alert right away does not run it again.
    argus.calls.clear()
    await admin.post("/api/alerts/manual", json={"title": "Second", "severity": "critical"})
    await alert_rules.wait_for_actions()
    assert argus.calls == []


async def test_manual_alerts_stay_until_cleared(admin, app, make_client):
    r = await admin.post("/api/alerts/manual", json={"title": "Propane delivery at 3 PM", "detail": "Site 42"})
    assert r.status_code == 201
    a = r.json()
    await _check(admin)
    assert "Propane delivery at 3 PM" in await _active(admin)
    assert (await admin.post(f"/api/alerts/{a['id']}/clear")).json()["cleared_at"]
    assert "Propane delivery at 3 PM" not in await _active(admin)


async def test_only_manual_alerts_can_be_cleared(admin, app, argus):  # noqa: F811
    await connect(admin)
    await poll(app)
    await admin.post("/api/alerts/rules", json={"name": "Volts", "entity_id": VOLTS, "operator": "above", "value": "1"})
    await _check(admin)
    a = (await _active(admin))["Volts"]
    r = await admin.post(f"/api/alerts/{a['id']}/clear")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "clears_itself"


async def test_seen_all(admin):
    for t in ("One", "Two"):
        await admin.post("/api/alerts/manual", json={"title": t})
    assert (await admin.post("/api/alerts/ack-all")).json() == {"acknowledged": 2}
    assert all(a["acknowledged_at"] for a in (await admin.get("/api/alerts")).json())
    assert (await admin.post("/api/alerts/ack-all")).json() == {"acknowledged": 0}


@pytest.mark.parametrize("body", [
    {"name": "x", "trigger": "entity", "operator": "above", "value": "1"},  # no entity
    {"name": "x", "entity_id": VOLTS, "operator": "above", "value": "warm"},  # not a number
    {"name": "x", "trigger": "alert"},  # nothing to do
    {"name": "x", "trigger": "alert", "actions": [{"type": "flash", "entity_id": "script.x"}]},
    {"name": "x", "trigger": "alert", "actions": [{"type": "script", "entity_id": "light.x"}]},
    {"name": "x", "trigger": "alert", "actions": [{"type": "turn_on", "entity_id": "cover.garage"}]},
])
async def test_rule_validation(admin, body):
    assert (await admin.post("/api/alerts/rules", json=body)).status_code == 422


async def test_rules_need_admin(admin, make_client):
    await admin.post("/api/users", json={"username": "kid", "display_name": "Kid", "password": "kid-pass-11",
                                         "role": "member"})
    kid = await make_client("kid", "kid-pass-11")
    assert (await kid.get("/api/alerts/rules")).status_code == 403
    assert (await kid.post("/api/alerts/manual", json={"title": "Hi"})).status_code == 403
    assert (await kid.post("/api/alerts/ack-all")).status_code == 200


async def test_test_actions_button(admin, app, argus):  # noqa: F811
    await connect(admin)
    await poll(app)
    rule = (await admin.post("/api/alerts/rules", json={
        "name": "Try", "trigger": "alert", "actions": [{"type": "turn_off", "entity_id": KITCHEN}]})).json()
    r = await admin.post(f"/api/alerts/rules/{rule['id']}/test")
    assert r.json() == {"result": "Ran 1 action."}
    assert argus.calls == [("light", "turn_off", {"entity_id": KITCHEN})]
