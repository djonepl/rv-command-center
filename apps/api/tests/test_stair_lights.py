"""The stair lights: one light with three steps, never above 50 %, with Home Assistant's schedule kept away by a timer.

Home Assistant is faked: the entity ids are the ones of Luke's stair lighting package (2026-12-31).
"""

import json
from datetime import timedelta
from functools import partial

import httpx
import pytest

from rvcc.adapters.homeassistant import HAClient
from rvcc.db import db
from rvcc.modules import compass
from rvcc.modules import homeassistant as ha
from rvcc.modules.alerts import rules
from rvcc.modules.atlas import chat, stairs as wishes
from rvcc.modules.atlas.intents import Intent, normalize, understand
from rvcc.modules.compass.stairs import MASTER, STAIR_LIGHTS, limited, merge
from rvcc.modules.homeassistant import cache as ha_cache

from .test_compass import FakeCompassArgus, argus, by_key, make_user, setup  # noqa: F401
from .test_homeassistant import iso, poll, st

TOP, MIDDLE, BOTTOM = (f"light.basement_led_controller_light_{n}" for n in (3, 2, 1))
STEPS = [TOP, MIDDLE, BOTTOM]
TIMER = "timer.stair_manual"
URL = "/api/compass/devices/stair_lights"


def entity(fake, eid):
    return next(s for s in fake.states if s["entity_id"] == eid)


def lamp(eid, pct=None):
    return st(eid, "on" if pct else "off", None, None, eid, None, supported_color_modes=["brightness"], effect_list=["Flash"],
              **({"brightness": round(pct * 2.55)} if pct else {}))


@pytest.fixture
def house(argus, monkeypatch):  # noqa: F811
    argus.states += [lamp(MASTER, 20), lamp(TOP, 20), lamp(MIDDLE, 20), lamp(BOTTOM, 20),
                     st(TIMER, "idle", None, None, "Stair manual", None, duration="1:00:00")]
    entity(argus, MASTER)["attributes"]["entity_id"] = [BOTTOM, MIDDLE, TOP]
    plain = FakeCompassArgus.handler

    def handler(self, request):
        """Adds timers, and a group that passes commands on to its lamps."""
        path = request.url.path
        if request.method == "POST" and path.startswith("/api/services/timer/"):
            self.calls.append(("timer", path.rsplit("/", 1)[1], json.loads(request.content)))
            if self.service_status != 200:
                return httpx.Response(self.service_status)
            t = entity(self, TIMER)
            if path.endswith("start"):
                t["state"] = "active"
                t["attributes"]["finishes_at"] = (ha_cache.now() + timedelta(hours=1)).isoformat()
            else:
                t["state"] = "idle"
                t["attributes"].pop("finishes_at", None)
            t["last_updated"] = t["last_reported"] = iso(ha_cache.now())
            return httpx.Response(200, json=[t])
        answer = plain(self, request)
        if request.method == "POST" and answer.status_code == 200 and self.calls and MASTER in str(self.calls[-1][2].get("entity_id")):
            for e in STEPS:
                x, m = entity(self, e), entity(self, MASTER)
                x["state"] = m["state"]
                x["attributes"] = {k: v for k, v in x["attributes"].items() if k != "brightness"} | {k: v for k, v in m["attributes"].items() if k == "brightness"}
                x["last_updated"] = x["last_reported"] = m["last_updated"]
            return httpx.Response(200, json=[entity(self, e) for e in [MASTER, *STEPS]])
        return answer

    monkeypatch.setattr(ha, "HAClient", partial(HAClient, transport=httpx.MockTransport(partial(handler, argus))))
    chat._reset()
    yield argus
    chat._reset()


async def now(admin):
    return by_key((await admin.get("/api/compass/current")).json())["stair_lights"]


async def send(admin, **body):
    compass._last_command.clear()
    return await admin.post(f"{URL}/command", json={"action": "on"} | body)


START = ("timer", "start", {"entity_id": TIMER, "duration": "01:00:00"})


# ---- the light --------------------------------------------------------------------------------------------------------
async def test_one_light_with_three_steps(admin, app, house):
    await setup(admin, app)
    snap = (await admin.get("/api/compass/current")).json()
    mine = [d for d in snap["devices"] if "stair" in d["name"].lower() or d["entity_id"] in [MASTER, *STEPS]]
    assert [d["key"] for d in mine] == ["stair_lights"]
    d = mine[0]
    assert (d["entity_id"], d["is_on"], d["brightness_pct"], d["max_brightness_pct"], d["can_control"]) == (MASTER, True, 20, 50, True)
    assert [(x["key"], x["entity_id"], x["is_on"], x["brightness_pct"]) for x in d["steps"]] == [
        ("top", TOP, True, 20), ("middle", MIDDLE, True, 20), ("bottom", BOTTOM, True, 20)]
    assert d["schedule"]["mode"] == "automatic" and d["effect_list"] == [] and d["floorplan"] is None and d["show_floorplan"]
    r = await admin.put("/api/compass/positions", json={"positions": {"stair_lights": {"x": 40, "y": 30}}})
    assert r.status_code == 200 and (await now(admin))["floorplan"] == {"x": 40, "y": 30}


async def test_the_timer_starts_before_the_light_changes(admin, app, house):
    await setup(admin, app)
    r = await send(admin, brightness_pct=30)
    assert r.status_code == 200, r.text
    assert house.calls == [START, ("light", "turn_on", {"entity_id": MASTER, "brightness_pct": 30})]
    s = r.json()["schedule"]
    assert s["mode"] == "override" and 3590 <= s["remaining_seconds"] <= 3600 and s["ends_at"]
    assert [x["brightness_pct"] for x in r.json()["steps"]] == [30, 30, 30]
    house.calls.clear()
    r = await send(admin, action="off", step="bottom")
    assert house.calls == [START, ("light", "turn_off", {"entity_id": BOTTOM})]  # another full hour
    assert [x["is_on"] for x in r.json()["steps"]] == [True, True, False]
    assert (await send(admin, step="attic")).status_code == 404


async def test_never_above_fifty_percent(admin, app, house):
    await setup(admin, app)
    await send(admin, brightness_pct=100)
    await send(admin, brightness_pct=80, step="top")
    assert [c[2]["brightness_pct"] for c in house.calls if c[0] == "light"] == [50, 50]
    # Somebody made them bright in Home Assistant itself: switching on again doesn't bring that back.
    house.calls.clear()
    for e in [MASTER, *STEPS]:
        entity(house, e)["attributes"]["brightness"] = 255
        entity(house, e)["last_updated"] = entity(house, e)["last_reported"] = iso(ha_cache.now())
    await poll(app)
    assert (await now(admin))["brightness_pct"] == 100  # shown as it is
    for body in ({}, {"step": "middle"}):
        await send(admin, action="off", **body)
        await send(admin, **body)
    assert {c[2]["brightness_pct"] for c in house.calls if c[1] == "turn_on"} == {50}
    assert (await send(admin, effect="Flash")).status_code == 409


async def test_the_limit_holds_for_every_sender(admin, app, house):
    await setup(admin, app)
    house.states.append(lamp("light.whole_basement"))
    entity(house, "light.whole_basement")["attributes"]["entity_id"] = [TOP, "light.ikea"]
    await poll(app)
    house.calls.clear()
    reg = app.state.registry
    async with db.session() as s:
        for eid in (MASTER, TOP, "light.whole_basement"):  # an alert rule can name any light
            await rules.run_action(s, reg, rules.Action(type="turn_on", entity_id=eid, brightness_pct=100), {})
            assert house.calls[-2:] == [START, ("light", "turn_on", {"entity_id": eid, "brightness_pct": 50})]
        await ha.call_service(s, reg, "light", "turn_on", {"entity_id": BOTTOM})  # no brightness named: one is
        assert house.calls[-1][2]["brightness_pct"] <= 50
        n = len(house.calls)
        for data in ({"entity_id": [TOP, "light.ikea"], "brightness_pct": 90}, {"entity_id": TOP, "effect": "Flash"}):
            with pytest.raises(ha.NotAllowed):
                await ha.call_service(s, reg, "light", "turn_on", data)
        for bad in ({"entity_id": TIMER, "duration": "99:00:00"}, {"entity_id": [TIMER]}):
            with pytest.raises(ha.NotAllowed):
                await ha.call_service(s, reg, "timer", "start", bad)
        assert len(house.calls) == n
        await compass.automation_command(s, reg, "stair_lights", compass.Command(action="on", brightness_pct=90), "test")
        assert house.calls[-2:] == [START, ("light", "turn_on", {"entity_id": MASTER, "brightness_pct": 50})]
    r = await admin.put("/api/compass/scenes", json={"scenes": [{"key": "party", "name": "Party", "actions": [
        {"device": "stair_lights", "brightness_pct": 100}, {"device": "bedroom", "brightness_pct": 100}]}]})
    assert r.status_code == 200, r.text
    await send(admin, brightness_pct=10)
    house.calls.clear()
    r = await admin.post("/api/compass/scenes/party/activate")
    assert sorted(r.json()["sent"]) == ["bedroom", "stair_lights"], r.text
    lights = {str(c[2]["entity_id"]): c[2]["brightness_pct"] for c in house.calls if c[0] == "light"}
    assert lights == {str([MASTER]): 50, "['light.gd_compass_bedroom_light']": 100}
    # The limit can't be set higher either.
    assert compass.DeviceConfig(key="x", kind="dimmable_light", entity_id=TOP, name="x", max_brightness_pct=90).max_brightness_pct == 50


async def test_without_the_timer_nothing_changes(admin, app, house):
    entity(house, TIMER)["state"] = "unavailable"
    await setup(admin, app)
    d = await now(admin)
    assert d["schedule"]["mode"] == "unknown" and d["control_blocked"]["code"] == "timer_unavailable"
    assert (await send(admin, brightness_pct=10)).status_code == 409
    r = await admin.post("/api/compass/lights/off")  # the other lights still go off
    assert "kitchen_ceiling" in r.json()["sent"] and "stair_lights" in [x["key"] for x in r.json()["skipped"]]
    assert not any(MASTER in str(c) or c[0] == "timer" for c in house.calls)
    entity(house, TIMER)["state"] = "idle"
    await poll(app)
    house.calls.clear()
    house.service_status = 500
    r = await send(admin, brightness_pct=10)
    assert r.status_code == 502 and "was not changed" in r.json()["detail"]["message"]
    assert [c[0] for c in house.calls] == ["timer"]


async def test_resume_cancels_the_timer(admin, make_client, app, house):
    await setup(admin, app)
    assert (await admin.post(f"{URL}/resume")).status_code == 200 and house.calls == []  # nothing to resume
    await send(admin, brightness_pct=5)
    house.calls.clear()
    viewer = await make_user(admin, make_client, "guest", "viewer")
    assert (await viewer.post(f"{URL}/resume")).status_code == 409 and house.calls == []
    r = await admin.post(f"{URL}/resume")
    assert r.status_code == 200 and r.json()["schedule"]["mode"] == "automatic"
    assert house.calls == [("timer", "cancel", {"entity_id": TIMER})]  # and no light command: the schedule is Home Assistant's
    assert (await admin.post("/api/compass/devices/bedroom/resume")).status_code == 404
    t = entity(house, TIMER)
    t["state"], t["attributes"]["remaining"] = "paused", "0:20:30"
    await poll(app)
    s = (await now(admin))["schedule"]
    assert (s["mode"], s["paused"], s["remaining_seconds"]) == ("override", True, 1230)


async def test_all_lights_off_includes_the_stairs_once(admin, app, house):
    await setup(admin, app)
    r = await admin.post("/api/compass/lights/off")
    assert r.json()["sent"].count("stair_lights") == 1
    i = house.calls.index(START)
    assert house.calls[i + 1] == ("light", "turn_off", {"entity_id": [MASTER]}) and not any(e in str(house.calls) for e in STEPS)


# ---- one entry only -----------------------------------------------------------------------------------------------------
async def test_the_registry_refuses_a_second_entry(admin, app, house):
    await setup(admin, app)
    ents = {e["entity_id"]: e for e in (await admin.get("/api/compass/lighting/discover")).json()["entities"]}
    assert all(ents[e]["used_by"] == "Compass: Stair Lights" for e in [MASTER, *STEPS])
    for e in [MASTER, *STEPS]:
        r = await admin.post("/api/compass/lighting/lights", json={"entity_id": e, "name": "Again", "dimmable": True})
        assert r.status_code == 409, r.text
    # An edit keeps the steps, and removing and adding again brings them back.
    assert (await admin.patch("/api/compass/lighting/lights/stair_lights", json={"room": "Hall"})).status_code == 200
    assert len((await now(admin))["steps"]) == 3
    assert (await admin.delete("/api/compass/lighting/lights/stair_lights")).status_code == 200
    r = await admin.post("/api/compass/lighting/lights", json={"entity_id": MASTER, "name": "Stair Lights", "dimmable": True})
    d = await now(admin)
    assert r.status_code == 201 and len(d["steps"]) == 3 and d["max_brightness_pct"] == 50 and d["schedule"]


def test_migration_merges_entries_that_exist():
    def dev(key, eid, **more):
        return {"key": key, "kind": "dimmable_light", "entity_id": eid, "name": key, "room": "Hall", "order": 10} | more

    fresh = merge({"devices": [dev("bedroom", "light.bed")], "scenes": []})
    assert [d["key"] for d in fresh["devices"]] == ["bedroom", "stair_lights"]
    before = {"devices": [dev("bottom", BOTTOM), dev("mine", MASTER, kind="color_light", floorplan={"x": 1, "y": 2}), dev("bed", "light.bed")],
              "scenes": [{"key": "a", "name": "A", "actions": [{"device": "bottom"}, {"device": "mine"}, {"device": "bed"}]}]}
    after = merge(json.loads(json.dumps(before)))
    assert [d["key"] for d in after["devices"]] == ["mine", "bed"]
    mine = after["devices"][0]
    assert (mine["name"], mine["room"], mine["floorplan"], len(mine["steps"])) == ("mine", "Hall", {"x": 1, "y": 2}, 3)
    assert [a["device"] for a in after["scenes"][0]["actions"]] == ["mine", "bed"]
    compass.CompassSettings.model_validate(after)
    compass.CompassSettings.model_validate(merge(json.loads(json.dumps(after))))  # twice is the same as once
    assert merge({}) == {} and STAIR_LIGHTS["max_brightness_pct"] == 50


def test_limited():
    assert [limited(*x) for x in ((None, None, None), (80, None, None), (80, None, 50), (None, 20, 50), (None, 90, 50), (None, None, 50))] == [None, 80, 50, 20, 50, 50]


# ---- Atlas: what is meant -------------------------------------------------------------------------------------------------
def wish(text):
    got = understand(text)
    assert len(got) == 1 and got[0].kind == "stairs", (text, got)
    return got[0].detail, got[0].area, got[0].number


@pytest.mark.parametrize(("text", "expected"), [
    ("Turn on the stairs.", ("on", (), None)),
    ("Dim the stairs to 10 percent.", ("set", (), 10)),
    ("Turn off the bottom step.", ("off", ("bottom",), None)),
    ("Resume automatic stair lighting.", ("resume", (), None)),
    ("Hey Atlas, could you please turn the stair lights on?", ("on", (), None)),
    ("Stairs off", ("off", (), None)),
    ("Turn off the lights on the stairs", ("off", (), None)),
    ("dim the lights on the top step to 5%", ("set", ("top",), 5)),
    ("Stair lights 25%", ("set", (), 25)),
    ("Set the middle step to twenty-five percent", ("set", ("middle",), 25)),
    ("Turn on the stairs at 20%", ("set", (), 20)),
    ("Lower the stair lights to 10 percent", ("set", (), 10)),
    ("Turn off the lower step", ("off", ("bottom",), None)),
    ("Turn on both the top and bottom steps", ("on", ("top", "bottom"), None)),
    ("Set the stairs to one hundred percent", ("set", (), 100)),
    ("Turn the stairs all the way up", ("set", (), 100)),
    ("Set the stairs to zero percent", ("off", (), 0)),
    ("Dim the stairs", ("dim", (), None)),
    ("Make the stairs brighter", ("brighten", (), None)),
    ("Dim the stair lights by ten percent", ("dim", (), 10)),
    ("Switch the stairs back to automatic", ("resume", (), None)),
    ("Cancel the manual override for the stairs", ("resume", (), None)),
    ("Turn off the automatic stair lighting", ("no_auto", (), None)),
    ("Włącz schody", ("on", (), None)), ("Ustaw schody na 10 procent", ("set", (), 10)), ("Zgaś dolny stopień", ("off", ("bottom",), None)),
])
def test_wishes(text, expected):
    detail, area, number = wish(text)
    assert (detail, area, None if detail == "off" else number) == (expected[0], expected[1], None if detail == "off" else expected[2])


@pytest.mark.parametrize(("text", "why"), [
    ("Don't turn on the stairs", "unclear"), ("Turn off all lights except the stairs", "unclear"), ("Turn on the top step and turn off the bottom step", "unclear"),
    ("Turn on the top two steps", "unclear"), ("Set the stairs to 300 percent", "unclear"), ("Set the stairs to -10%", "unclear"),
    ("Turn on the stairs at sunset", "later"), ("Turn off the stairs in ten minutes", "later"), ("Turn on the stairs at 9 pm", "later"),
    ("Turn on the stairs for five minutes", "later"), ("Turn off the stairs when we leave", "later"),
    ("Turn on the stairs and the porch light", "other"), ("Turn on the stairs and open the awning", "other"),
    ("Are the stairs on?", "status"), ("Did you turn off the bottom step?", "status"), ("Why did the stairs turn off?", "status"), ("How bright are the stair lights?", "status"),
])
def test_what_changes_nothing(text, why):
    assert wish(text)[0] == why


def test_other_requests_and_questions_stay_what_they_were():
    for text in ("Turn off all lights", "Raise the stairs", "Retract the steps", "Turn on the porch light", "Start the next step"):
        assert understand(text) == [Intent("control")] or understand(text) == [], text
    assert understand("Are the porch light and the stairs on?")[0].kind == "lights"
    assert wishes.request(normalize("What is the next step in the checklist?")) is None


# ---- Atlas: doing it --------------------------------------------------------------------------------------------------------
async def ask(client, text):
    compass._last_command.clear()
    chat._calls.clear()
    r = await client.post("/api/atlas/chat/ask", json={"text": text})
    assert r.status_code == 200, r.text
    return r.json()["turn"]


async def test_atlas_does_what_was_asked(admin, app, house):
    await setup(admin, app)
    a = (await ask(admin, "Dim the stairs to 10 percent."))["answer"]
    assert "Stair lights on, ten percent. The automatic schedule waits one hour." in a, a
    assert house.calls == [START, ("light", "turn_on", {"entity_id": MASTER, "brightness_pct": 10})]
    house.calls.clear()
    assert "Bottom step off." in (await ask(admin, "Turn off the bottom step"))["answer"]
    assert house.calls == [START, ("light", "turn_off", {"entity_id": BOTTOM})]
    house.calls.clear()
    a = (await ask(admin, "Dim the stairs"))["answer"]  # the bottom step stays off
    assert "Top and middle steps on, five percent." in a, a
    assert [c[2]["entity_id"] for c in house.calls if c[0] == "light"] == [TOP, MIDDLE]
    house.calls.clear()
    t = await ask(admin, "Is the bottom step on?")
    assert t["answer"].startswith(("Bottom step is off.", "Admin. Bottom step is off.")) and "takes over again in" in t["answer"], t
    assert house.calls == []
    a = (await ask(admin, "Set the stairs to 90 percent"))["answer"]
    assert "Fifty percent is the most I may give them." in a and house.calls[-1][2]["brightness_pct"] == 50, a
    house.calls.clear()
    assert "follow the automatic schedule again" in (await ask(admin, "Resume automatic stair lighting."))["answer"]
    assert house.calls == [("timer", "cancel", {"entity_id": TIMER})]
    assert "already follow" in (await ask(admin, "Resume automatic stair lighting."))["answer"]
    await ask(admin, "Turn on the stairs.")
    assert house.calls[-2:] == [START, ("light", "turn_on", {"entity_id": MASTER, "brightness_pct": 50})]


async def test_atlas_keeps_to_the_role_and_says_when_it_fails(admin, make_client, app, house):
    await setup(admin, app)
    viewer = await make_user(admin, make_client, "guest", "viewer")
    a = (await ask(viewer, "Turn off the stairs"))["answer"]
    assert "Your role cannot control Stair Lights" in a, a
    for text in ("Turn on the stairs at sunset", "Turn on the stairs and open the awning", "Turn on the porch light"):
        await ask(admin, text)
    assert house.calls == []
    house.service_status = 500
    a = (await ask(admin, "Turn off the stairs"))["answer"]
    assert "did not work" in a and "Stair lights off" not in a, a
