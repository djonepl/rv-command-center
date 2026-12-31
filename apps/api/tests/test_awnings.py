"""The Awnings module against a mocked Home Assistant and a real database."""

import json
from datetime import UTC, datetime, timedelta
from functools import partial

import httpx
import pytest
from sqlalchemy import select

from rvcc.adapters import homeassistant_ws as hws
from rvcc.adapters.homeassistant import HAClient
from rvcc.db import db
from rvcc.modules import awnings, notifications
from rvcc.modules import homeassistant as ha
from rvcc.modules.atlas import library
from rvcc.modules.awnings.models import AwningCommand, AwningCycle, AwningEvent, AwningMovement, AwningProfile, AwningState
from rvcc.modules.checklist.models import Cycle
from rvcc.modules.control_center import telemetry
from rvcc.modules.control_center.models import Alert
from rvcc.modules.homeassistant import cache as ha_cache
from rvcc.modules.notifications.models import Item

from .test_awnings_rules import weather as forecast
from .test_checklist import content, find, make_template, set_state, stage, start, task
from .test_compass import make_user
from .test_homeassistant import FakeArgus, connect

F, R = "sensor.gd_compass_front_awning", "sensor.gd_compass_rear_awning"
RAW = {"Opening": "0xC2", "Closing": "0xC3", "Stopped": "0xC0"}
START = datetime(2026, 12, 30, 18, 0, tzinfo=UTC)  # noon in Chicago


def state(entity, value, since, **attrs):
    a = {"friendly_name": entity, "raw_status": RAW.get(value, "0xC0"), "control_disabled": True, **attrs}
    return {"entity_id": entity, "state": value, "attributes": a, "last_changed": since.isoformat(), "last_updated": since.isoformat()}


class Rig:
    """Home Assistant with two awnings, on a clock the test moves. go() is the live stream, quietly() is what RVCC did not hear."""

    def __init__(self, app, fake, clock, admin):
        self.app, self.fake, self.clock, self.admin = app, fake, clock, admin
        self.now_state = {F: state(F, "Stopped", START - timedelta(hours=1)), R: state(R, "Stopped", START - timedelta(hours=1))}
        self.record = {F: [self.now_state[F]], R: [self.now_state[R]]}
        fake.history = []

    @property
    def now(self):
        return self.clock["now"]

    def _full(self):
        return self.app.state.registry

    def _event(self, entity, value, attrs):
        old = self.now_state[entity]
        new = state(entity, value, self.now if value != old["state"] else datetime.fromisoformat(old["last_changed"]), **attrs)
        new["last_updated"] = self.now.isoformat()
        self.now_state[entity] = new
        self.record[entity].append(new)
        return old, new

    async def go(self, seconds, entity=None, value=None, batch=True, **attrs):
        self.clock["now"] += timedelta(seconds=seconds)
        if entity:
            old, new = self._event(entity, value, attrs)
            ha_cache.transition(self._full(), entity, old, new)
            if batch:
                await ha.apply_live([new], [], self._full())
        else:
            async with db.session() as s:
                await awnings.process(s, self._full())

    def quietly(self, seconds, entity, value, **attrs):
        self.clock["now"] += timedelta(seconds=seconds)
        self._event(entity, value, attrs)

    async def poll(self, seconds=0, history=True):
        self.clock["now"] += timedelta(seconds=seconds)
        self.fake.states = list(self.now_state.values())
        self.fake.history = [[s for s in series] for series in self.record.values()] if history else []
        async with db.session() as s:
            reg = self._full()
            await ha.refresh(s, {**reg.settings_for("homeassistant"), **await reg.full_settings(s, "homeassistant")}, reg)

    async def run(self, entity, value, seconds, wait=5):
        await self.go(wait, entity, value)
        await self.go(seconds, entity, "Stopped")

    async def current(self, key="front"):
        r = await self.admin.get("/api/awnings/current")
        assert r.status_code == 200, r.text
        return next(a for a in r.json()["awnings"] if a["key"] == key)

    async def confirm(self, key, kind="retracted", **kw):
        r = await self.admin.post(f"/api/awnings/{key}/confirm", json={"kind": kind, **kw})
        assert r.status_code == 200, r.text
        return r.json()

    async def times(self, key="front", extend=20, retract=16):
        r = await self.admin.put(f"/api/awnings/{key}/times", json={"extend_seconds": extend, "retract_seconds": retract})
        assert r.status_code == 200, r.text

    async def weather(self, gust=5, wind=3, source="open_meteo", **kw):
        w = forecast(gust, wind, **kw)
        shift = self.now - START
        for h in w["hourly"]:
            h.update({k: (datetime.fromisoformat(h[k]) + shift).isoformat() for k in ("at", "until")})
        async with db.session() as s:
            await telemetry.write(s, "weather", [telemetry.Reading("weather.current", w, observed_at=self.now, source=source, freshness_seconds=3600)], broadcast=False)
            await s.commit()
            await awnings.weather_check(s, self._full())


@pytest.fixture
async def rig(app, admin, monkeypatch):
    fake, clock = FakeArgus([]), {"now": START}
    monkeypatch.setattr(ha, "HAClient", partial(HAClient, transport=httpx.MockTransport(fake.handler)))
    monkeypatch.setattr(ha_cache, "now", lambda: clock["now"])
    monkeypatch.setattr(telemetry, "now", lambda: clock["now"])
    monkeypatch.setitem(ha.live, "state", "connected")
    ha._backoff["until"] = 0.0
    awnings._live.clear()
    awnings._saved.clear()
    await connect(admin)
    r = Rig(app, fake, clock, admin)
    await r.poll()
    return r


async def rows(model, **where):
    async with db.session() as s:
        q = select(model)
        for k, v in where.items():
            q = q.where(getattr(model, k) == v)
        return list((await s.execute(q)).scalars())


# ---- following the motors ----------------------------------------------------------------------------------------------
async def test_at_first_nothing_is_known(rig):
    a = await rig.current()
    assert a["motor"] == "stopped" and a["status"] == "unknown" and a["position"] is None and a["connected"]
    assert a["control_disabled"] is True


async def test_both_awnings_are_followed_on_their_own(rig):
    await rig.times("front")
    await rig.times("rear", 10, 8)
    await rig.confirm("front")
    await rig.confirm("rear")
    await rig.go(5, F, "Opening")
    await rig.go(5, R, "Opening")
    await rig.go(5, F, "Stopped")
    f, r = await rig.current("front"), await rig.current("rear")
    assert (f["position"], f["status"], f["confidence"]) == (50, "partial", "estimated")
    assert r["status"] == "moving" and r["position"] == 50
    await rig.go(2, R, "Stopped")
    assert (await rig.current("rear"))["position"] == 70
    moves = await rows(AwningMovement)
    assert {(m.awning, m.seconds, m.to_position) for m in moves} == {("front", 10, 50), ("rear", 7, 70)}


async def test_a_push_shorter_than_a_batch_is_not_lost(rig):
    """Home Assistant's changes come in batches that keep only the newest state. The awnings see each of them."""
    await rig.times()
    await rig.confirm("front")
    await rig.go(5, F, "Opening", batch=False)
    await rig.go(0.2, F, "Stopped")
    a = await rig.current()
    assert a["position"] == 1 and a["last_direction"] == "opening"
    [m] = await rows(AwningMovement)
    assert m.seconds == pytest.approx(0.2)


async def test_the_stream_hands_over_every_change():
    class Conn:
        def __init__(self, messages):
            self.messages = [json.dumps(m) for m in messages]

        async def recv(self):
            if self.messages:
                return self.messages.pop(0)
            raise hws.websockets.ConnectionClosedOK(None, None)

    def event(old, new):
        return {"type": "event", "event": {"event_type": "state_changed", "data": {
            "entity_id": F, "old_state": state(F, old, START), "new_state": state(F, new, START)}}}

    seen, batches = [], []

    async def on_batch(states, removed):
        batches.append([s["state"] for s in states])

    def on_event(eid, old, new):
        seen.append((old["state"], new["state"]))
        raise RuntimeError("must not end the stream")

    await hws._pump(Conn([event("Stopped", "Opening"), event("Opening", "Stopped")]), on_batch, 0.05, on_event)
    assert batches == [["Stopped"]] and seen == [("Stopped", "Opening"), ("Opening", "Stopped")]


async def test_what_was_missed_comes_from_home_assistants_history(rig):
    await rig.times()
    await rig.confirm("front")
    rig.quietly(60, F, "Opening")
    rig.quietly(10, F, "Stopped")
    await rig.poll(30)
    a = await rig.current()
    assert a["position"] == 50 and a["confidence"] == "estimated"


async def test_without_a_history_the_position_is_not_trusted(rig):
    await rig.times()
    await rig.confirm("front")
    rig.quietly(60, F, "Opening")
    rig.quietly(10, F, "Stopped")
    await rig.poll(30, history=False)
    a = await rig.current()
    assert a["confidence"] == "uncertain" and a["reason"] == "missed" and a["status"] == "unknown" and a["exposure"] == "unsure"
    assert a["confirmed"]["holds"] is False


async def test_a_restart_of_rvcc_continues_where_it_was(rig):
    await rig.times()
    await rig.confirm("front")
    await rig.go(5, F, "Opening")
    awnings._live.clear()  # memory is gone
    awnings._saved.clear()
    rig.quietly(10, F, "Stopped")
    await rig.poll(120)
    a = await rig.current()
    assert a["position"] == 50 and a["confidence"] == "estimated"


async def test_nothing_changed_during_a_restart(rig):
    await rig.confirm("front")
    awnings._live.clear()
    awnings._saved.clear()
    await rig.poll(3600)
    assert (await rig.current())["status"] == "confirmed_retracted"  # Home Assistant watched all the time


async def test_a_restart_of_home_assistant_is_a_gap(rig):
    await rig.times()
    await rig.confirm("front")
    rig.quietly(100, F, "unavailable")
    rig.quietly(2, F, "Stopped")
    await rig.poll(5)
    a = await rig.current()
    assert a["confidence"] == "uncertain" and a["reason"] == "contact_lost"


async def test_a_bluetooth_drop_while_it_moves(rig):
    await rig.times()
    await rig.confirm("front")
    await rig.go(5, F, "Opening")
    await rig.go(5, F, "unavailable")
    a = await rig.current()
    assert a["connection"] == "unavailable" and a["confidence"] == "unknown" and a["position"] is None
    await rig.go(20, F, "Stopped")
    a = await rig.current()
    assert a["connected"] and a["status"] == "unknown" and a["reason"] == "lost_while_moving"
    kinds = [e.kind for e in await rows(AwningEvent)]
    assert "interrupted" in kinds and "resumed" in kinds


async def test_home_assistant_not_reachable(rig, monkeypatch):
    await rig.confirm("front")
    monkeypatch.setitem(ha.live, "state", "disconnected")
    rig.clock["now"] += timedelta(minutes=10)
    a = await rig.current()
    assert a["connection"] == "ha_down" and a["confidence"] == "uncertain" and a["status"] == "unknown"


async def test_an_unknown_motor_code_is_not_taken_for_stopped(rig):
    await rig.confirm("front")
    await rig.go(5, F, "Stopped", raw_status="0x81")
    await rig.go(30)
    a = await rig.current()
    assert a["motor"] == "unverified" and a["confidence"] == "uncertain"


async def test_readings_do_not_fill_the_database(rig):
    for _ in range(20):
        await rig.go(5)
    assert await rows(AwningMovement) == [] and {x.key for x in await rows(AwningState)} <= {"front", "rear", "weather"}
    assert len(await rows(AwningEvent)) == 0


# ---- what people say ------------------------------------------------------------------------------------------------------
async def test_who_may_confirm(rig, make_client):
    kid = await make_user(rig.admin, make_client, "kid", "member")
    for path, body in (("front/confirm", {"kind": "retracted"}), ("front/calibration", {"action": "start"})):
        assert (await kid.post(f"/api/awnings/{path}", json=body)).status_code == 403
    assert (await kid.get("/api/awnings/current")).status_code == 200
    assert (await kid.put("/api/awnings/front/times", json={"extend_seconds": 20})).status_code == 403
    out = await rig.confirm("front", "custom", position=40)
    assert out["awnings"][0]["position"] == 40 and out["awnings"][0]["confirmed"]["by"]
    assert (await rig.admin.post("/api/awnings/front/confirm", json={"kind": "custom"})).status_code == 422
    await rig.go(5, F, "Opening")
    r = await rig.admin.post("/api/awnings/front/confirm", json={"kind": "retracted"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "moving"


async def test_the_guided_calibration(rig):
    async def step(action, status=200):
        r = await rig.admin.post("/api/awnings/front/calibration", json={"action": action})
        assert r.status_code == status, r.text
        return (r.json()["awnings"][0] if status == 200 else r.json()["detail"])

    assert (await step("start"))["wizard"]["step"] == "confirm_retracted"
    a = await step("reached")
    assert a["wizard"]["step"] == "extend" and a["status"] == "confirmed_retracted"
    assert (await step("reached", 409))["code"] == "too_short"  # it has not moved yet
    for n, (out, back) in enumerate([(20, 16), (20.4, 16.2), (19.8, 15.9)]):
        await rig.go(5, F, "Opening")
        assert (await rig.current())["wizard"]["running_since"]
        await rig.go(out, F, "Stopped")
        a = await step("reached")
        assert a["wizard"]["step"] == "retract" and a["position"] == 100 and a["confidence"] == "visual"
        await rig.run(F, "Closing", back)
        a = await step("reached")
        assert a["wizard"]["step"] == "review" and a["status"] == "confirmed_retracted"
        if n < 2:
            assert (await step("cycle"))["wizard"]["step"] == "extend"
    a = await step("finish")
    assert a["wizard"] is None and a["calibration"]["status"] == "calibrated"
    assert a["calibration"]["extend"] == a["calibration"]["extend"] | {"seconds": 20, "samples": 3, "quality": "high"}
    assert a["calibration"]["retract"]["seconds"] == 16
    assert (await rig.current("rear"))["calibration"]["status"] == "none"  # each awning has its own
    # A correction by hand keeps what was used before.
    await rig.times("front", 21, 17)
    h = (await rig.admin.get("/api/awnings/front/calibrations")).json()
    assert len(h["cycles"]) == 6 and len(h["profiles"]) == 4 and sum(p["active"] for p in h["profiles"]) == 2
    assert (await rig.current())["calibration"]["extend"]["quality"] == "manual"


async def two_sessions(key="rear"):
    """What 0.50.0 left behind after two sessions: the rear extension of the first one took two pushes. Each has its own profile."""
    async with db.session() as s:
        for n, (session, out, parts, back) in enumerate([("first", 29.04, 2, 30.2), ("second", 23.91, 1, 30.49)]):
            at = START - timedelta(hours=3 - n)
            s.add(AwningCycle(awning=key, session_id=session, direction="opening", seconds=out, parts=parts, at=at))
            s.add(AwningCycle(awning=key, session_id=session, direction="closing", seconds=back, parts=1, at=at))
        s.add(AwningProfile(awning=key, direction="opening", seconds=23.9, samples=1, spread=0, quality="low", active=True, created_at=at))
        s.add(AwningProfile(awning=key, direction="closing", seconds=30.5, samples=1, spread=0, quality="low", active=True, created_at=at))
        await s.commit()


async def test_measurements_of_all_sessions_together(rig):
    url = "/api/awnings/rear/calibrations"
    await two_sessions()
    a = await rig.current("rear")
    assert a["calibration"]["update"] and a["calibration"]["review"] == 1 and a["calibration"]["measured"] == 4
    assert a["calibration"]["retract"]["samples"] == 1  # nothing changes by itself
    h = (await rig.admin.get(url)).json()
    out, back = h["combined"]["extend"], h["combined"]["retract"]
    assert (out["seconds"], out["samples"], out["quality"], out["differs"]) == (23.91, 1, "low", False)
    assert (back["seconds"], back["samples"], back["sessions"], back["quality"], back["consistency"], back["differs"]) == (30.34, 2, 2, "medium", "good", True)
    odd = next(c for c in h["cycles"] if c["seconds"] == 29.04)
    assert odd["flags"] == ["interrupted", "outlier"] and not odd["used"] and odd["diff_pct"] == 21.5 and odd["parts"] == 2

    r = await rig.admin.post(f"{url}/apply", json={"retract_seconds": 30.0})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "changed"
    assert (await rig.admin.post(f"{url}/apply", json={})).status_code == 422
    r = await rig.admin.post(f"{url}/apply", json={"retract_seconds": 30.34})
    assert r.status_code == 200, r.text
    c = (await rig.current("rear"))["calibration"]
    assert c["retract"] == c["retract"] | {"seconds": 30.34, "samples": 2, "quality": "medium", "consistency": "good", "method": "average", "sessions": 2}
    assert c["extend"]["seconds"] == 23.9 and not c["update"]
    h = (await rig.admin.get(url)).json()
    assert len(h["profiles"]) == 3 and sum(x["in_use"] for x in h["cycles"]) == 2


async def test_choosing_measurements_by_hand(rig, make_client):
    url = "/api/awnings/rear/calibrations"
    await two_sessions()
    ids = {c["seconds"]: c["id"] for c in (await rig.admin.get(url)).json()["cycles"]}

    async def choose(choice, *seconds):
        r = await rig.admin.put(f"{url}/choice", json={"ids": [ids[s] for s in seconds], "choice": choice})
        assert r.status_code == 200, r.text
        return r.json()

    h = await choose("exclude", 30.2, 29.04)
    assert h["combined"]["retract"]["seconds"] == 30.49 and h["combined"]["extend"]["review"] == 0 and len(h["cycles"]) == 4
    assert len(await rows(AwningCycle)) == 4  # left out, not deleted
    h = await choose("use", 29.04)
    assert h["combined"]["extend"]["samples"] == 2 and h["combined"]["extend"]["quality"] == "inconsistent"
    h = await choose("auto", 29.04, 30.2)
    assert h["combined"]["extend"]["seconds"] == 23.91 and h["combined"]["retract"]["samples"] == 2
    # Not through the other awning, and not by a child.
    assert (await rig.admin.put("/api/awnings/front/calibrations/choice", json={"ids": [ids[30.2]], "choice": "exclude"})).status_code == 404
    kid = await make_user(rig.admin, make_client, "kid", "member")
    assert (await kid.put(f"{url}/choice", json={"ids": [ids[30.2]], "choice": "exclude"})).status_code == 403
    assert (await kid.post(f"{url}/apply", json={"retract_seconds": 30.34})).status_code == 403
    # Not while it moves: the estimate would jump.
    await rig.go(5, R, "Opening")
    assert (await rig.admin.post(f"{url}/apply", json={"retract_seconds": 30.34})).json()["detail"]["code"] == "moving"
    assert not [q for q in rig.fake.requests if q.method != "GET"]


async def test_a_new_calibration_counts_with_the_earlier_ones(rig):
    await two_sessions("front")

    async def step(action):
        r = await rig.admin.post("/api/awnings/front/calibration", json={"action": action})
        assert r.status_code == 200, r.text
        return r.json()["awnings"][0]

    await step("start")
    await step("reached")
    await rig.run(F, "Opening", 23.95)
    await step("reached")
    await rig.run(F, "Closing", 30.3)
    w = (await step("reached"))["wizard"]
    assert w["cycles"] == {"extend": [23.95], "retract": [30.3]}
    assert (w["result"]["retract"]["seconds"], w["result"]["retract"]["samples"], w["result"]["retract"]["sessions"]) == (30.3, 3, 3)
    c = (await step("finish"))["calibration"]
    assert (c["extend"]["seconds"], c["extend"]["samples"], c["extend"]["quality"]) == (23.93, 2, "medium")
    assert (c["retract"]["seconds"], c["retract"]["quality"], c["retract"]["method"]) == (30.3, "high", "median")


async def test_a_calibration_step_that_went_wrong(rig):
    async def step(action):
        r = await rig.admin.post("/api/awnings/front/calibration", json={"action": action})
        return r

    await step("start")
    await step("reached")
    await rig.run(F, "Closing", 3)
    r = await step("reached")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "wrong_direction"
    assert (await step("again")).json()["awnings"][0]["wizard"]["step"] == "confirm_retracted"
    await step("reached")
    await rig.go(5, F, "Opening")
    await rig.go(5, F, "unavailable")
    await rig.go(3, F, "Stopped")
    assert (await step("reached")).json()["detail"]["code"] == "interrupted"
    r = await rig.admin.post("/api/awnings/front/confirm", json={"kind": "retracted"})
    assert r.status_code == 409  # not in the middle of a calibration
    assert (await step("cancel")).json()["awnings"][0]["wizard"] is None
    assert await rows(AwningProfile) == []


async def test_history(rig):
    await rig.times()
    await rig.confirm("front")
    await rig.run(F, "Opening", 10)
    items = (await rig.admin.get("/api/awnings/history?awning=front")).json()["items"]
    assert [i["type"] for i in items] == ["movement", "confirmed", "calibrated"]  # one line for each thing that happened
    m = next(i for i in items if i["type"] == "movement")
    assert (m["direction"], m["seconds"], m["from"], m["to"]) == ("extend", 10, 0, 50)
    assert (await rig.admin.get("/api/awnings/history?awning=rear")).json()["items"] == []


# ---- weather ----------------------------------------------------------------------------------------------------------------
async def notices():
    return sorted((i for i in await rows(Item, module="awnings")), key=lambda i: i.created_at)


async def test_weather_warnings_reach_the_notification_service(rig, monkeypatch):
    monkeypatch.setattr(notifications.service, "_own", {"awnings:weather"})
    await rig.times()
    await rig.confirm("rear")
    await rig.confirm("front")
    await rig.weather(45)
    assert await notices() == []  # both are in, and somebody looked
    await rig.run(F, "Opening", 20)
    [n] = await notices()
    assert n.severity == "critical" and n.category == "awnings" and "The front awning appears to be out." in n.text
    await rig.weather(46)
    assert len(await notices()) == 1  # not twice
    rig.clock["now"] += timedelta(minutes=11)
    await rig.weather(46)
    assert len(await notices()) == 2  # the reminder
    r = (await rig.admin.get("/api/awnings/current")).json()["weather"]
    assert r["level"] == 3 and r["warning"]["awnings"] == ["front"] and r["warning"]["when"] == "now"
    await rig.run(F, "Closing", 16)
    await rig.confirm("front")
    assert all(i.state != "active" for i in await notices())
    kinds = [e.kind for e in await rows(AwningEvent)]
    assert kinds.count("weather_warning") >= 2 and "weather_over" in kinds


async def test_a_forecast_uses_atlas_and_ends_with_an_all_clear(rig):
    await rig.times()
    await rig.confirm("rear")
    await rig.confirm("front", "extended")
    await rig.weather(hours=[(3, 32)])
    [n] = await notices()
    assert (n.event_id, n.severity) == ("awning.forecast", "warning") and n.values["awnings"] == "the front awning"
    await rig.weather()
    rig.clock["now"] += timedelta(minutes=31)
    await rig.weather()
    assert (await notices())[-1].event_id == "awning.clear"


async def test_a_reminder_somebody_has_seen_waits(rig):
    await rig.confirm("front", "extended")
    await rig.weather(21)
    async with db.session() as s:
        i = (await s.execute(select(Item).where(Item.module == "awnings"))).scalars().one()
        i.acknowledged_at = rig.now
        await s.commit()
    rig.clock["now"] += timedelta(minutes=121)
    await rig.weather(21)
    assert len(await notices()) == 1
    await rig.weather(40)
    assert len(await notices()) == 2  # worse


async def test_old_weather_means_degraded_protection(rig):
    await rig.confirm("front", "extended")
    await rig.weather()
    await rig.poll(3600)
    assert (await rig.admin.post("/api/alerts/evaluate")).status_code == 204
    keys = {a.key for a in await rows(Alert)}
    assert "awnings:no_weather" in keys and "awnings:weather" not in keys
    w = (await rig.admin.get("/api/awnings/current")).json()["weather"]
    assert w["known"] is False and w["problem"] == "old"


async def test_alert_when_the_motor_status_stays_away(rig):
    await rig.go(1, F, "unavailable")
    await rig.go(16 * 60)
    async with db.session() as s:
        found = {c.key: c for c in await awnings.alert_conditions(s, rig.app.state.registry)}
    assert "Front Awning" in found["awnings:contact"].title


# ---- travel --------------------------------------------------------------------------------------------------------------------
async def test_an_estimate_never_satisfies_the_departure_checklist(rig):
    admin = rig.admin
    await rig.times("front")
    await rig.times("rear")
    t = await make_template(admin, content(stage("hitch", task("hitch")), stage("travel", task("arrive"))))
    await rig.confirm("front", "extended")
    await rig.confirm("rear")
    rig.clock["now"] += timedelta(minutes=1)
    cycle = await start(admin, t["id"])
    async with db.session() as s:
        (await s.execute(select(Cycle))).scalars().one().started_at = rig.now
        await s.commit()
    await set_state(admin, find(cycle, "hitch"), "complete")
    url = f"/api/checklist/cycles/{cycle['id']}/stages/{cycle['stages'][0]['id']}/complete"

    async def complete():
        return await admin.post(url, json={})

    r = await complete()
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_ready_to_travel" and "Front Awning, Rear Awning" in r.text
    await rig.run(F, "Closing", 17)
    a = await rig.current()
    assert a["position"] == 0 and a["status"] == "estimated_retracted"
    ready = (await admin.get("/api/awnings/readiness")).json()
    assert not ready["ready"] and ready["items"][0]["text"] == "Probably retracted (estimate)"
    assert "before this departure" in ready["items"][1]["text"]  # confirmed, but not for this trip
    await rig.confirm("front")
    assert (await complete()).status_code == 409
    await rig.confirm("rear")
    await rig.run(R, "Opening", 1)  # somebody touched the switch
    assert (await complete()).status_code == 409
    await rig.confirm("rear")
    assert (await admin.get("/api/awnings/readiness")).json()["ready"]
    r = await complete()
    assert r.status_code == 200, r.text


async def test_an_rv_without_the_sensors_can_travel(admin):
    t = await make_template(admin, content(stage("hitch", task("hitch")), stage("travel", task("arrive"))))
    cycle = await start(admin, t["id"])
    await set_state(admin, find(cycle, "hitch"), "complete")
    r = await admin.post(f"/api/checklist/cycles/{cycle['id']}/stages/{cycle['stages'][0]['id']}/complete", json={})
    assert r.status_code == 200, r.text


# ---- Atlas -----------------------------------------------------------------------------------------------------------------------
async def ask(rig, text):
    r = await rig.admin.post("/api/atlas/chat/ask", json={"text": text})
    assert r.status_code == 200, r.text
    return r.json()["turn"]["answer"]


async def test_questions(rig):
    await rig.admin.put("/api/modules/atlas/settings", json={"intensity": 0, "family_names": "never", "chat_per_minute": 60})
    await rig.times()
    await rig.confirm("rear")
    await rig.confirm("front")
    await rig.run(F, "Opening", 14)
    await rig.weather(hours=[(1, 8), (3, 32)])
    both = await ask(rig, "Are my awnings out?")
    assert "front awning appears to be about seventy percent extended" in both and "rear awning is retracted" in both
    assert "I would bring the front awning in." in both
    assert "rear" not in await ask(rig, "Is the front awning extended?")
    assert "rear awning is retracted" in await ask(rig, "How far out is the rear awning?")
    assert "was confirmed retracted" in await ask(rig, "When did I last retract the awnings?")
    a = await ask(rig, "Should I bring my awnings in?")
    assert "thirty-two miles per hour are forecast around three PM" in a and "I would bring the front awning in." in a
    assert "I would bring the front awning in." in await ask(rig, "Are we expecting strong winds?")
    assert "I would bring the front awning in." in await ask(rig, "Do I need to worry about the weather today?")
    await rig.weather()
    a = await ask(rig, "Would it be a good idea to leave the awnings out overnight?")
    assert "until the morning" in a and "safer choice" in a
    a = await ask(rig, "Are we ready to leave?")
    assert "front awning" in a and "fully retracted" in a


async def test_atlas_never_moves_anything(rig):
    sent = len(rig.fake.requests)
    for text in ("Retract the front awning", "Please bring the awnings in", "Extend the awning", "Can you close the awning", "Retract the slides"):
        assert await ask(rig, text) in {x[0] for x in library.LIBRARY["answer.control"]}, text
    assert all(q.method == "GET" for q in rig.fake.requests[sent:])


# ---- nothing here can move a motor --------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("domain, service, data", [
    ("cover", "open_cover", {"entity_id": "cover.gd_compass_front_awning"}), ("cover", "close_cover", {"entity_id": "cover.gd_compass_slide_1"}),
    ("cover", "stop_cover", {"entity_id": "cover.gd_compass_front_awning"}), ("ha_onecontrol", "hold_cover", {"entity_id": "cover.gd_compass_front_awning"}),
    ("switch", "turn_on", {"entity_id": "switch.gd_compass_slide_2"}), ("switch", "turn_on", {"entity_id": ["switch.fan", "switch.auto_level"]}),
    ("button", "press", {"entity_id": "button.gd_compass_leveling_start"}), ("switch", "turn_off", {"entity_id": "switch.landing_gear"}),
    ("number", "set_value", {"entity_id": "number.gd_compass_front_awning_duration", "value": 5}), ("script", "turn_on", {"entity_id": "script.slides_out"}),
    ("script", "turn_on", {"entity_id": "script.good_night", "variables": {"target": "cover.gd_compass_rear_awning"}}),
    ("switch", "turn_on", {"entity_id": "switch.relay_7"}),  # called "Bedroom Slide-Out" in Home Assistant
])
async def test_heavy_equipment_is_refused_whoever_asks(rig, domain, service, data):
    rig.now_state["switch.relay_7"] = state("switch.relay_7", "off", START) | {"attributes": {"friendly_name": "Bedroom Slide-Out"}}
    await rig.poll()
    async with db.session() as s:
        for call in (ha.call_service, ha.call_service_response):
            with pytest.raises(ha.NotAllowed):
                await call(s, rig.app.state.registry, domain, service, data)
    assert all(q.method == "GET" for q in rig.fake.requests)


async def test_rules_and_automations_cannot_be_saved_with_heavy_equipment(rig):
    bad = {"type": "switch", "entity_id": "switch.gd_compass_slide_1", "on": True}
    trigger = {"type": "entity", "entity_id": F, "operator": "equals", "value": "Opening"}
    r = await rig.admin.post("/api/automations", json={"name": "No", "triggers": [trigger], "actions": [bad]})
    assert r.status_code == 422 and "never moves" in r.text
    r = await rig.admin.post("/api/alerts/rules", json={"name": "No", "entity_id": F, "operator": "equals", "value": "Opening", "actions": [
        {"type": "script", "entity_id": "script.retract_awnings"}]})
    assert r.status_code == 422 and "never moves" in r.text
    ok = {"type": "switch", "entity_id": "switch.gd_compass_awning_light", "on": True}
    r = await rig.admin.post("/api/automations", json={"name": "Yes", "triggers": [trigger], "actions": [ok]})
    assert r.status_code == 201, r.text


async def test_there_is_no_way_to_move_an_awning(rig):
    paths = rig.app.openapi()["paths"]
    mine = {p: set(m) for p, m in paths.items() if p.startswith("/api/awnings")}
    assert set(mine) == {"/api/awnings/current", "/api/awnings/readiness", "/api/awnings/history", "/api/awnings/places", "/api/awnings/{key}/confirm",
                         "/api/awnings/{key}/calibration", "/api/awnings/{key}/accuracy", "/api/awnings/{key}/loads", "/api/awnings/{key}/times", "/api/awnings/{key}/calibrations",
                         "/api/awnings/{key}/calibrations/choice", "/api/awnings/{key}/calibrations/apply",
                         # practice with simulated awnings: tests/test_awnings_control.py
                         *(f"/api/awnings/control{x}" for x in ("", "/arm", "/hold", "/renew", "/release", "/stop", "/scenario", "/log"))}
    assert not any(d in ("cover", "ha_onecontrol", "valve") for d, _ in ha.ALLOWED_SERVICES)
    for action in ("extend", "retract", "open", "close", "stop", "hold"):
        assert (await rig.admin.post(f"/api/awnings/front/{action}")).status_code in (404, 405)
    assert (await rig.admin.get("/api/awnings/current")).json()["controls"]["enabled"] is False
    assert awnings.control.CONTROLS_ENABLED is False and await rows(AwningCommand) == []


async def test_settings_are_checked(rig):
    url = "/api/modules/awnings/settings"
    assert (await rig.admin.put(url, json={"severe_wind_mph": 10})).status_code == 422
    assert (await rig.admin.put(url, json={"front": {"name": "Front", "entity_id": "switch.x", "place": {"x": 1, "y": 1, "width": 10}}})).status_code == 422
    r = await rig.admin.put("/api/awnings/places", json={"front": {"x": 10, "y": 20, "width": 30, "reach": 25, "side": "up"}})
    assert r.status_code == 200 and r.json()["awnings"][0]["place"]["side"] == "up"
    assert r.json()["awnings"][0]["entity_id"] == F


# ---- how good the estimate is ---------------------------------------------------------------------------------------------
async def test_every_look_is_compared_with_the_estimate(rig):
    await rig.times("front", 24.0, 30.1)
    await rig.confirm("front")
    await rig.run(F, "Opening", 0.651)
    await rig.run(F, "Opening", 4.715)
    a = await rig.current()
    assert a["position"] == 22.4 and 2 < a["error"] < 4 and not a["may_be_in"]
    await rig.run(F, "Closing", 5.757)
    a = await rig.current()
    assert a["position"] == 3.2 and a["may_be_in"]
    assert a["status"] == "partial" and a["exposure"] == "out"  # it may be in, and nobody has said so
    ready = (await rig.admin.get("/api/awnings/readiness")).json()["items"][0]
    assert not ready["ok"]
    r = (await rig.admin.get("/api/awnings/front/accuracy")).json()
    assert r["items"] == [] and r["all"]["count"] == 0

    await rig.go(30)
    await rig.confirm("front")
    r = (await rig.admin.get("/api/awnings/front/accuracy")).json()
    x = r["items"][0]
    assert (x["seen"], x["said"], x["estimate"], x["error"], x["movements"], x["note"]) == (0, 3.2, 3.2, 3.2, 3, None)
    assert x["seconds"] == pytest.approx({"extend": 5.37, "retract": 5.76}, abs=0.011) and x["by"] and x["margin"] > 3.2
    assert r["both"] == {"count": 1, "bias": 3.2, "typical": 3.2, "worst": 3.2, "within": 1} and r["scale"] == 1
    assert r["travel"]["extend"]["result"] == "too_few"
    said = next(i for i in (await rig.admin.get("/api/awnings/history?awning=front")).json()["items"] if i["type"] == "confirmed")
    assert round(said["estimate"], 1) == 3.2
    # The other awning has its own, and the report changes nothing.
    assert (await rig.admin.get("/api/awnings/rear/accuracy")).json()["items"] == []
    a = await rig.current()
    assert a["error"] == 0 and a["calibration"]["extend"]["seconds"] == 24.0
    assert not [q for q in rig.fake.requests if q.method != "GET"]


async def test_looks_from_before_the_report_existed(rig):
    """0.54.0 did not write the estimate down. The movement before the look has it."""
    await rig.times("front", 24.0, 30.1)
    for _ in range(2):
        await rig.go(30)
        await rig.confirm("front")
        await rig.run(F, "Opening", 6)
        await rig.run(F, "Closing", 5.96)
    await rig.go(30)
    await rig.confirm("front", "custom", position=0)
    async with db.session() as s:
        for e in (await s.execute(select(AwningEvent).where(AwningEvent.kind == "confirmed"))).scalars():
            e.data = {k: v for k, v in e.data.items() if k != "estimate"}
        await s.commit()
    r = (await rig.admin.get("/api/awnings/front/accuracy")).json()
    assert [(x["said"], x["error"], x["exact"]) for x in r["items"]] == [(5.2, 5.2, False), (5.2, 5.2, True)]


async def test_what_was_not_fully_seen_is_not_compared(rig):
    await rig.times("front")
    await rig.confirm("front")
    await rig.run(F, "Opening", 5)
    await rig.go(5, F, "unavailable")
    await rig.go(60, F, "Stopped")
    await rig.go(5)
    await rig.confirm("front", "custom", position=60)
    r = (await rig.admin.get("/api/awnings/front/accuracy")).json()
    assert r["items"] == [] and r["not_seen"] == 1


async def test_a_calibration_does_not_prove_itself(rig):
    async def step(action):
        assert (await rig.admin.post("/api/awnings/front/calibration", json={"action": action})).status_code == 200

    await step("start")
    await step("reached")
    await rig.run(F, "Opening", 20)
    await step("reached")
    await rig.run(F, "Closing", 16)
    await step("reached")
    await step("finish")
    r = (await rig.admin.get("/api/awnings/front/accuracy")).json()
    assert [x["note"] for x in r["items"]] == ["calibration", "calibration"] and r["all"]["count"] == 0


# ---- slower than calibrated (Luke's awnings, 2026-12-31) --------------------------------------------------------------------
async def test_a_motor_that_got_slower(rig):
    await rig.times("front", 24.0, 30.1)
    await rig.times("rear", 23.9, 30.49)
    await rig.confirm("front")
    await rig.run(F, "Opening", 26.519)
    await rig.go(5, F, "Closing")
    await rig.go(31)
    a = await rig.current()
    assert a["status"] == "moving" and a["position"] == 0 and a["past_end"]
    await rig.admin.put("/api/modules/atlas/settings", json={"intensity": 0, "family_names": "never", "chat_per_minute": 60})
    said = await ask(rig, "Is the front awning extended?")
    assert "still retracting" in said and "only a look can tell" in said
    await rig.go(2.629, F, "Stopped")
    a = await rig.current()
    v = a["calibration"]["speed"]
    assert v["change_pct"] == 11.1 and v["count"] == 2 and v["widened_pct"] == 11.7
    assert a["status"] == "estimated_retracted" and a["doubtful"] and not a["past_end"] and a["exposure"] == "unsure" and 20 < a["error"] < 25
    assert "may not be fully retracted" in await ask(rig, "Is the front awning extended?")
    assert not (await rig.admin.get("/api/awnings/readiness")).json()["items"][0]["ok"]
    assert a["calibration"]["extend"]["seconds"] == 24.0  # nothing is changed by itself
    h = (await rig.admin.get("/api/awnings/front/calibrations")).json()
    assert [(r["direction"], r["seconds"], r["change_pct"], r["confirmed"]) for r in h["speed"]["runs"]] == [("retract", 33.63, 11.7, False), ("extend", 26.52, 10.5, False)]
    # The other awning has its own.
    assert (await rig.current("rear"))["calibration"]["speed"] == {"change_pct": None, "count": 0, "widened_pct": None}
    # A look ends the doubt about the position, not about the speed.
    await rig.confirm("front")
    a = await rig.current()
    assert a["status"] == "confirmed_retracted" and a["error"] == 0 and a["calibration"]["speed"]["change_pct"] == 11.1
    # The next movement starts with the larger error.
    await rig.run(F, "Opening", 12)
    assert 5.5 < (await rig.current())["error"] < 7
    # New travel times: the runs before them say nothing about them.
    await rig.times("front", 26.5, 33.6)
    assert (await rig.current())["calibration"]["speed"]["change_pct"] is None
    assert not [q for q in rig.fake.requests if q.method != "GET"]


async def test_a_validated_calibration_replaces_the_earlier_ones(rig):
    await two_sessions("front")
    url = "/api/awnings/front/calibrations"

    async def step(action, status=200, **kw):
        r = await rig.admin.post("/api/awnings/front/calibration", json={"action": action, **kw})
        assert r.status_code == status, r.text
        return r.json()["awnings"][0] if status == 200 else r.json()["detail"]["code"]

    await step("start")
    await step("reached")
    await rig.run(F, "Opening", 26.519)
    await step("reached")
    await rig.run(F, "Closing", 33.629)
    w = (await step("reached"))["wizard"]
    assert w["alone"]["extend"] == {"seconds": 26.52, "samples": 1, "valid": False, "change_pct": 11.0, "differs": True} and not w["replace"]
    assert await step("finish", 409, replace=True) == "not_validated"
    await step("cycle")
    await rig.run(F, "Opening", 26.6)
    await step("reached")
    await rig.run(F, "Closing", 33.5)
    w = (await step("reached"))["wizard"]
    assert w["replace"] and w["alone"]["retract"]["valid"] and w["alone"]["retract"]["change_pct"] == 10.0
    c = (await step("finish", replace=True))["calibration"]
    assert (c["extend"]["seconds"], c["extend"]["samples"], c["extend"]["sessions"], c["extend"]["quality"]) == (26.56, 2, 1, "medium")
    assert c["retract"]["seconds"] == 33.56 and not c["update"] and c["speed"]["change_pct"] is None

    h = (await rig.admin.get(url)).json()
    assert len(h["cycles"]) == 8 and len(h["profiles"]) == 4  # everything is still there
    assert sum(x["used"] for x in h["cycles"]) == 4 and sum("superseded" in x["flags"] for x in h["cycles"]) == 4
    new = next(p for p in h["profiles"] if p["active"] and p["direction"] == "extend")
    assert new["change_pct"] == 11.1 and new["replaced"]
    items = (await rig.admin.get("/api/awnings/history?awning=front")).json()["items"]
    assert next(i for i in items if i["type"] == "calibrated")["replaced"]

    # It stays that way with the next calibration, and after times entered by hand.
    await rig.times("front", 25, 32)
    h = (await rig.admin.get(url)).json()
    assert h["combined"]["extend"]["seconds"] == 26.56 and not any(p["replaced"] for p in h["profiles"][:2])
    # An old measurement counts again when a person says so.
    old = next(x["id"] for x in h["cycles"] if x["seconds"] == 23.91)
    h = (await rig.admin.put(f"{url}/choice", json={"ids": [old], "choice": "use"})).json()
    assert next(x for x in h["cycles"] if x["id"] == old)["used"]
    r = await rig.admin.post(f"{url}/apply", json={"extend_seconds": h["combined"]["extend"]["seconds"]})
    assert r.status_code == 200, r.text


async def test_a_first_run_after_a_rest_is_kept_apart(rig):
    """The front awning on 2026-12-31: one full round, a rest, then a calibration with three cycles."""
    async def step(action):
        r = await rig.admin.post("/api/awnings/front/calibration", json={"action": action})
        assert r.status_code == 200, r.text
        return r.json()["awnings"][0]

    await rig.confirm("front")
    await rig.run(F, "Opening", 26.519)
    await rig.run(F, "Closing", 33.629)
    await rig.poll(2400)
    await rig.confirm("front")
    await step("start")
    await step("reached")
    for n, (out, back) in enumerate([(26.1, 30.78), (23.161, 29.909), (23.522, 30.351)]):
        if n:
            await step("cycle")
        await rig.run(F, "Opening", out)
        await step("reached")
        await rig.run(F, "Closing", back)
        await step("reached")
    c = (await step("finish"))["calibration"]
    assert (c["extend"]["seconds"], c["extend"]["samples"]) == (23.34, 2) and c["status"] == "calibrated"
    assert (c["retract"]["seconds"], c["retract"]["samples"], c["retract"]["quality"]) == (30.35, 3, "high")  # alike, so all of them count
    h = (await rig.admin.get("/api/awnings/front/calibrations")).json()
    first = next(x for x in h["cycles"] if x["seconds"] == 26.1)
    assert first["first"] and first["flags"] == ["after_rest"] and not first["used"] and 40 <= first["rest_minutes"] < 45
    assert sum(x["first"] for x in h["cycles"]) == 2 and len(h["cycles"]) == 6
    assert h["combined"]["extend"]["first_pct"] == 11.8 and h["combined"]["retract"]["first_pct"] == 2.2
    async with db.session() as s:
        prof = await awnings.profiles(s)
        cfg = awnings.config_for(awnings.settings_from(awnings._registry), "front", prof)
    assert cfg.extend_share == 0.118 and cfg.retract_share == 0.03 and cfg.reliable  # the next run may be a first one
    assert not [q for q in rig.fake.requests if q.method != "GET"]
