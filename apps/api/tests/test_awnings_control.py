"""Supervised awning controls with simulated motors: when a press starts, and every way it has to end."""

import ast
import uuid
from pathlib import Path

import httpx
import pytest

from rvcc.db import db
from rvcc.modules import awnings
from rvcc.modules.awnings import control, control_api, supervise
from rvcc.modules.awnings.models import AwningCommand, AwningEvent, AwningMovement
from rvcc.modules.awnings.supervise import Refused, SimulatedMotors, Supervisor

from .test_awnings import F, START, rig, rows  # noqa: F401
from .test_compass import make_user


class Bench:
    def __init__(self):
        self.t, self.told = 0.0, []
        self.m = SimulatedMotors(lambda: self.t, ("front", "rear"))
        self.s = Supervisor(self.m, lambda: self.t, self._tell)

    async def _tell(self, p):
        self.told.append((p.end, p.phase, p.stop_seen is not None))

    async def start(self, press="p1", awning="front"):
        self.s.arm(awning, "luke")
        p = self.s.claim(press, awning, "luke")
        await self.s.go(p)
        return p

    async def wait(self, seconds, hold=None):
        for _ in range(round(seconds * 10)):
            self.t += 0.1
            if hold is not None and self.s.press is hold and hold.end is None:
                self.s.renew(hold.id, "luke", hold.seq + 1)
            await self.s.tick()

    @property
    def running(self):
        return bool(self.m.since)


@pytest.fixture
def b():
    return Bench()


# ---- the state machine --------------------------------------------------------------------------------------------------
async def test_it_moves_only_while_the_button_is_held(b):
    p = await b.start()
    await b.wait(10, hold=p)
    assert b.s.phase == "moving" and b.running and 66 < b.m.position("front") < 68
    await b.s.release("p1")
    assert not b.running and p.end == "released"
    await b.wait(1)
    assert b.s.phase == "idle" and p.stop_seen is not None and b.told == [("released", "stopping", False), ("released", "stopping", True)]
    assert b.m.position("rear") == 100


async def test_silence_stops_it(b):
    p = await b.start()
    await b.wait(2, hold=p)
    await b.wait(1.5)  # the phone is gone
    assert p.end == "expired" and not b.running
    assert p.ended - p.renewed < supervise.LEASE + 0.2


async def test_a_late_or_repeated_command_moves_nothing(b):
    p = await b.start()
    await b.s.release("p1")
    await b.wait(1)
    for again in (lambda: b.s.renew("p1", "luke", 99), lambda: b.s.claim("p1", "front", "luke")):
        with pytest.raises(Refused, match="already ended"):
            again()
    await b.s.release("p2")  # the release overtook its own press
    with pytest.raises(Refused, match="already ended"):
        b.s.claim("p2", "front", "luke")
    assert not b.running and p.end == "released"
    p = await b.start("p3")
    b.t += supervise.LEASE + 0.05
    with pytest.raises(Refused):  # too late by a moment, before the watch has noticed
        b.s.renew("p3", "luke", 1)
    await b.s.tick()
    assert p.end == "expired" and not b.running


async def test_a_sign_of_life_that_was_overtaken_does_not_count(b):
    p = await b.start()
    b.s.renew("p1", "luke", 5)
    b.t += 1
    b.s.renew("p1", "luke", 4)
    assert p.renewed == 0


async def test_released_while_the_command_is_on_its_way(b):
    b.s.arm("front", "luke")
    p = b.s.claim("p1", "front", "luke")
    retract = b.m.retract

    async def slow(awning):
        await b.s.release("p1")  # the stop is sent first
        await retract(awning)  # and the start arrives after it

    b.m.retract = slow
    await b.s.go(p)
    assert not b.running and b.m.sent == [("stop", "front"), ("retract", "front"), ("stop", "front")]
    await b.wait(1)
    p = b.s.claim("p2", "front", "luke")
    await b.s.release("p2")  # while it is written down
    with pytest.raises(Refused):
        await b.s.go(p)
    assert not b.running


async def test_stop_goes_first(b):
    await b.s.stop(("front", "rear"))  # nothing is moving: sent all the same
    assert b.m.sent == [("stop", "front"), ("stop", "rear")]
    b.s.arm("front", "luke")
    with pytest.raises(Refused, match="STOP was pressed"):
        b.s.claim("p0", "front", "luke")
    b.t += 2
    p = await b.start()
    await b.wait(2, hold=p)
    await b.s.stop(("front", "rear"))
    assert p.end == "stop" and not b.running and b.s.armed is None
    await b.wait(1.5)
    with pytest.raises(Refused, match="Confirm first"):
        b.s.claim("p2", "front", "luke")


async def test_one_awning_one_person_at_a_time(b):
    p = await b.start()
    for press, awning, user in (("p2", "rear", "luke"), ("p3", "front", "erica")):
        with pytest.raises(Refused, match="One awning"):
            b.s.claim(press, awning, user)
    with pytest.raises(Refused):
        b.s.arm("rear", "luke")
    with pytest.raises(Refused):
        b.s.renew("p1", "erica", 1)
    await b.s.release("p1")
    await b.wait(1)
    with pytest.raises(Refused, match="Confirm first"):  # looking at the front awning says nothing about the rear one
        b.s.claim("p4", "rear", "luke")
    b.t += supervise.ARMED
    with pytest.raises(Refused, match="Confirm first"):
        b.s.claim("p5", "front", "luke")
    assert p.end == "released"


async def test_when_the_motor_does_not_answer(b):
    b.m.reset("no_response")
    p = await b.start()
    await b.wait(3.5, hold=p)
    assert p.end == "no_response" and ("stop", "front") in b.m.sent


async def test_when_the_contact_is_lost(b):
    b.m.reset("contact_lost")
    p = await b.start()
    await b.wait(3.5, hold=p)
    assert p.end == "contact_lost" and not b.running


async def test_a_motor_that_does_not_stop_is_a_fault_and_stop_is_repeated(b):
    b.m.reset("stop_ignored")
    p = await b.start()
    await b.wait(1, hold=p)
    await b.s.release("p1")
    await b.wait(5)
    assert b.s.phase == "fault" and b.running and b.told[-1] == ("released", "fault", False)
    assert b.m.sent.count(("stop", "front")) >= 8
    with pytest.raises(Refused):
        b.s.arm("rear", "luke")  # nothing else until it has stopped
    b.m.scenario = "normal"
    await b.wait(1)
    assert b.s.phase == "idle" and b.told[-1][2] is True


async def test_other_reasons_to_end(b):
    p = await b.start()
    await b.wait(1, hold=p)
    b.m._halt("front")  # somebody used the factory switch
    await b.wait(0.2, hold=p)
    assert p.end == "motor_stopped"
    await b.wait(1)
    p = await b.start("p2")
    await b.wait(supervise.LIMIT + 1, hold=p)
    assert p.end == "limit" and not b.running
    await b.wait(1)
    b.m.since["front"] = b.t  # already running
    with pytest.raises(Refused, match="standing still"):
        await b.start("p3")
    await b.wait(1)

    async def broken(_):
        raise OSError

    b.m.stop = broken
    p = await b.start("p4")
    await b.s.release("p4")  # an error does not end the attempts
    await b.wait(4)
    assert b.s.phase == "fault"


async def test_the_end_of_the_travel_is_seen_by_a_person_not_by_a_timer(b):
    p = await b.start()
    await b.wait(40, hold=p)
    assert b.m.position("front") == 0 and p.end is None and b.running


# ---- over the web -------------------------------------------------------------------------------------------------------
@pytest.fixture
def bench(monkeypatch):
    t = {"now": 1000.0}
    monkeypatch.setattr(control_api, "clock", lambda: t["now"])
    control_api.motors.reset("normal")
    control_api.motors.sent.clear()
    s = control_api.supervisor
    s.press = s.armed = None
    s.quiet_until = 0
    s.dead.clear()
    yield t
    s.press = None


URL = "/api/awnings/control"


async def test_a_press_from_start_to_log(rig, bench):  # noqa: F811
    press = str(uuid.uuid4())
    body = {"awning": "front", "practice": True, "press": press, "direction": "retract"}
    assert (await rig.admin.post(f"{URL}/hold", json=body)).json()["detail"]["code"] == "not_armed"
    assert (await rig.admin.post(f"{URL}/arm", json={"awning": "front", "practice": True})).status_code == 422
    r = await rig.admin.post(f"{URL}/arm", json={"awning": "front", "practice": True, "watching": True})
    assert r.status_code == 200 and r.json()["awnings"][0]["armed"]
    r = await rig.admin.post(f"{URL}/hold", json=body)
    assert r.status_code == 200 and r.json()["press"]["mine"] and r.json()["real_enabled"] is False
    assert [c.outcome for c in await rows(AwningCommand, action="retract")] == ["refused", "running"]
    bench["now"] += 1
    assert (await rig.admin.post(f"{URL}/renew", json={"press": press, "seq": 1})).status_code == 200
    r = await rig.admin.post(f"{URL}/release", json={"press": press})
    assert r.json()["phase"] == "stopping"
    bench["now"] += 1
    await control_api.supervisor.tick()
    assert (await rig.admin.post(f"{URL}/renew", json={"press": press, "seq": 2})).status_code == 409
    assert (await rig.admin.post(f"{URL}/hold", json=body)).json()["detail"]["code"] == "ended"
    items = (await rig.admin.get(f"{URL}/log")).json()["items"]
    assert [(i["action"], i["outcome"], i["why"]) for i in items] == [
        ("retract", "refused", "ended"), ("retract", "released", None), ("arm", "ok", None), ("retract", "refused", "not_armed")]
    assert items[1] == items[1] | {"seconds": 1.0, "stop_confirmed": True, "practice": True, "by": items[0]["by"]}


async def test_practice_leaves_the_real_awnings_alone(rig, bench):  # noqa: F811
    await rig.confirm("front")
    before = await rig.current(), await rows(AwningEvent)
    await rig.admin.post(f"{URL}/arm", json={"awning": "front", "practice": True, "watching": True})
    await rig.admin.post(f"{URL}/hold", json={"awning": "front", "practice": True, "press": str(uuid.uuid4()), "direction": "retract"})
    assert (await rig.admin.post(f"{URL}/stop")).status_code == 200
    after = await rig.current()
    assert (after["status"], after["position"], after["motor"]) == (before[0]["status"], before[0]["position"], before[0]["motor"])
    assert await rows(AwningMovement) == [] and len(await rows(AwningEvent)) == len(before[1])
    assert all(q.method == "GET" for q in rig.fake.requests)


async def test_a_real_awning_is_refused_and_written_down(rig, bench, monkeypatch):  # noqa: F811
    press = {"awning": "front", "press": str(uuid.uuid4()), "direction": "retract"}
    for path, body in (("arm", {"awning": "front", "watching": True}), ("hold", press), ("hold", {**press, "practice": False})):
        r = await rig.admin.post(f"{URL}/{path}", json=body)
        assert r.status_code == 403 and r.json()["detail"]["code"] == "disabled"
    # Even a changed constant does not connect a real motor.
    monkeypatch.setattr(control, "CONTROLS_ENABLED", True)
    monkeypatch.setattr(control, "GATES", tuple((i, t, True) for i, t, _ in control.GATES))
    assert (await rig.admin.post(f"{URL}/hold", json=press)).status_code == 403
    assert [r.detail["why"] for r in await rows(AwningCommand)] == ["disabled"] * 4
    assert control_api.motors.sent == [] and all(q.method == "GET" for q in rig.fake.requests)


async def test_who_may(rig, bench, make_client):  # noqa: F811
    member = await make_user(rig.admin, make_client, "erica", "adult")
    for path, body in (("arm", {"awning": "front", "practice": True, "watching": True}),
                       ("hold", {"awning": "front", "practice": True, "press": str(uuid.uuid4()), "direction": "retract"})):
        assert (await member.post(f"{URL}/{path}", json=body)).status_code == 403
    assert (await member.get(URL)).status_code == 403 and (await member.get(f"{URL}/log")).status_code == 403
    assert [r.detail["why"] for r in await rows(AwningCommand)] == ["not_allowed"] * 2
    assert (await member.post(f"{URL}/stop")).status_code == 200  # stopping is for everybody
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=rig.app), base_url="http://test") as nobody:
        assert (await nobody.post(f"{URL}/stop")).status_code == 401
    for body in ({"awning": "slide"}, {"awning": F}, {"awning": "front", "direction": "extend"}):
        r = await rig.admin.post(f"{URL}/hold", json={"practice": True, "press": str(uuid.uuid4()), "direction": "retract", **body})
        assert r.status_code == 422


async def test_a_press_cut_off_by_a_restart(rig, bench):  # noqa: F811
    async with db.session() as s:
        s.add(AwningCommand(at=START, awning="front", action="retract", outcome="running", detail={"practice": True}))
        await s.commit()
    assert (await rig.admin.get(f"{URL}/log")).json()["items"][0]["outcome"] == "restart"


def test_nothing_here_can_reach_home_assistant():
    """The control files import nothing that could send a command, and the switches are off."""
    assert control.CONTROLS_ENABLED is False and not control.allowed() and not any(ok for _, _, ok in control.GATES)
    here = Path(awnings.__file__).parent
    for name in ("control", "control_api", "supervise"):
        for n in ast.walk(ast.parse((here / f"{name}.py").read_text())):
            names = [a.name for a in n.names] + [getattr(n, "module", None) or ""] if isinstance(n, ast.Import | ast.ImportFrom) else []
            assert not any("homeassistant" in x or "httpx" in x or "adapters" in x or "engine" in x.split(".") for x in names), (name, names)
