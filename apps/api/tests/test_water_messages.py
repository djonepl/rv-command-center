"""The messages of a freshwater fill, and the newer water alerts. A stand-in for the notification service records what it is given."""

from datetime import timedelta
from types import SimpleNamespace

import pytest

from rvcc.db import db
from rvcc.modules.water import filltalk
from rvcc.modules.water.models import WaterEvent, WaterHour, WaterIntake, WaterSession

from .test_water import rig  # noqa: F401
from .test_water_alerts import flow, put, said, speakers, up  # noqa: F401
from .test_water_fills import GPM2, fill_rig  # noqa: F401


@pytest.fixture
def service(monkeypatch):
    log: list = []

    async def notify(session, registry, n, now=None):
        log.append(n)
        return "new"

    async def resolve(session, key, reason="", now=None):
        log.append(f"over {key.rsplit(':', 1)[1]}")
    monkeypatch.setattr(filltalk, "_service", lambda registry: SimpleNamespace(Notice=SimpleNamespace, notify=notify, resolve=resolve))
    return log


def told(log) -> list:
    """(severity, title) of the messages, without the refreshes of a warning that stays."""
    out = []
    for n in log:
        x = n if isinstance(n, str) else (n.severity, n.title)
        if not out or out[-1] != x:
            out.append(x)
    return out


async def test_a_fill_from_start_to_the_water_being_closed(admin, fill_rig, service):  # noqa: F811
    r = fill_rig
    await put(admin, address_name="Lukasz")
    await admin.post("/api/water/fill/start", json={"target_gallons": 60})
    await flow(r, 32)
    assert told(service)[:7] == [
        ("info", "Freshwater fill started"), ("info", "Water is flowing"), ("info", "Freshwater fill: 75%"), ("warning", "Freshwater fill: 90%"),
        ("warning", "Freshwater fill almost done"), ("urgent", "One minute left"), ("critical", "Freshwater fill target reached")]
    first = next(n for n in service if n.title == "Freshwater fill target reached")
    assert first.text == "Lukasz, the freshwater fill has reached 60 gallons. Shut off the water now." and first.ack_stops is False
    last = service[-1]
    assert (last.severity, last.title, last.repeat_seconds) == ("critical", "Water still running after the fill", 60)
    assert last.text.startswith("Urgent. Water is still flowing past the fill target. Shut off the water immediately.")
    level = next(n for n in service if n.title.endswith("75%"))
    assert level.written["percent"] == "75%" and level.values["percent"] == "seventy-five percent" and level.values["minutes"]
    service.clear()
    await r.read(30, flow=0)
    await r.read(60)
    assert told(service) == ["over target", "over over", ("info", "Freshwater fill complete")]
    assert "64 gallons added in 32 minutes" in service[-1].text or "gallons added in" in service[-1].text
    service.clear()
    await admin.post("/api/water/fill/stop")
    assert [n for n in service if not isinstance(n, str)] == []  # it was said already


async def test_a_small_fast_fill_does_not_talk_without_a_break(admin, fill_rig, service):  # noqa: F811
    await admin.post("/api/water/fill/start", json={"target_gallons": 2})
    await flow(fill_rig, 1)
    assert told(service) == [("info", "Freshwater fill started"), ("urgent", "One minute left"), ("critical", "Freshwater fill target reached")]


async def test_a_pause_holds_progress_back_but_never_the_warning(admin, fill_rig, service):  # noqa: F811
    await admin.post("/api/water/fill/start", json={"target_gallons": 10})
    await admin.post("/api/water/fill/pause")
    service.clear()
    await flow(fill_rig, 6)
    assert told(service)[0] == ("critical", "Freshwater fill target reached")


async def test_finishing_does_not_close_the_tap(admin, fill_rig, service):  # noqa: F811
    r = fill_rig
    await admin.post("/api/water/fill/start", json={"target_gallons": 10})
    await flow(r, 6)
    await admin.post("/api/water/fill/stop")
    service.clear()
    await flow(r, 3)
    assert told(service) == [("critical", "Water still running after the fill")]
    assert (await up(admin))["water:fill_full"]["severity"] == "critical"
    await r.read(30, flow=0)
    assert service[-1] == "over over" or "over over" in service
    assert await up(admin) == {}


async def test_water_that_stops_early(admin, fill_rig, service):  # noqa: F811
    r = fill_rig
    await admin.post("/api/water/fill/start", json={"target_gallons": 40})
    await flow(r, 5)
    service.clear()
    await r.read(30, flow=0)
    await r.read(5, counter=510)
    await r.read(30)
    assert told(service) == []  # the hose may just be moved
    for _ in range(5):
        await r.read(30)
    assert told(service) == [("warning", "Water stopped before the target")] and "About 10 gallons added. About 30 gallons are missing." in service[-1].text
    await flow(r, 2)  # it goes on in the same fill
    assert told(service)[1:] == []


@pytest.mark.parametrize("running", [True, False])
async def test_contact_lost_during_a_fill_is_critical_and_ends_with_contact(admin, fill_rig, service, running):  # noqa: F811
    r = fill_rig
    await admin.post("/api/water/fill/start", json={"target_gallons": 40})
    if running:
        await flow(r, 3)
    service.clear()
    await r.read(60, down=True)
    assert told(service) == [] and "water:fill_lost" not in await up(admin)
    await r.read(60, down=True)
    await r.read(30, down=True)
    assert told(service) == [("critical", "Contact with the water meter lost during the fill")]
    assert (await up(admin))["water:fill_lost"]["severity"] == "critical"
    n = len(service)
    for _ in range(15):
        await r.read(60, down=True)
    assert n < len(service) <= n + 11  # not for hours when the meter stays away
    await r.read(30)
    assert "over lost" in service and "water:fill_lost" not in await up(admin)


async def test_home_assistant_gone_during_a_fill(admin, fill_rig, service):  # noqa: F811
    from rvcc.modules import water

    r = fill_rig
    await admin.post("/api/water/fill/start", json={"target_gallons": 40})
    await flow(r, 2)
    service.clear()
    r.fake.fail = True
    from rvcc.modules.homeassistant.models import HAConnection

    async with db.session() as s:
        c = (await s.get(HAConnection, 1))
        c.state = "disconnected"
        await s.commit()
        r.clock["now"] += timedelta(minutes=3)
        assert await water.process(s, r.app.state.registry) is False
    assert told(service) == [("critical", "Contact with the water meter lost during the fill")]


async def test_another_target_takes_the_warning_back(admin, fill_rig, service):  # noqa: F811
    r = fill_rig
    await admin.post("/api/water/fill/start", json={"target_gallons": 10})
    await flow(r, 7)
    service.clear()
    await admin.patch("/api/water/fill", json={"target_gallons": 60})
    await r.read(30)
    assert "over over" in service and not any(getattr(n, "severity", "") == "critical" for n in service)
    assert "water:fill_full" not in await up(admin)


async def test_progress_can_be_off_while_warnings_stay(admin, fill_rig, service):  # noqa: F811
    await put(admin, announce_fill=False)
    await admin.post("/api/water/fill/start", json={"target_gallons": 6})
    await flow(fill_rig, 5)
    assert {x[0] for x in told(service)} == {"critical"}


async def test_through_the_real_service(admin, app, fill_rig):  # noqa: F811
    """Phones and speakers get one stream: the progress, then the warning that repeats although somebody has seen it."""
    from sqlalchemy import select

    from rvcc.modules import notifications
    from rvcc.modules.notifications.models import Item

    r = fill_rig
    assert app.state.registry.is_enabled("notifications")
    await admin.post("/api/water/fill/start", json={"target_gallons": 10})
    await flow(r, 5)

    async def items():
        async with db.session() as s:
            return (await s.execute(select(Item).where(Item.key.like("water:fill%")).order_by(Item.created_at))).scalars().all()
    await flow(r, 1)
    last = (await items())[-1]
    assert (last.key.rsplit(":", 1)[1], last.severity, last.state, last.repeat_seconds, last.ack_stops) == ("over", "critical", "active", 60, False)
    assert all(i.state != "active" for i in (await items())[:-1])  # nothing old is still waiting to be sent
    assert notifications.service.owned("water:fill_full") and notifications.service.owned("water:fill_lost")
    assert not notifications.service.owned("water:fill_long")
    await admin.post(f"/api/notifications/items/{last.id}/ack")
    await flow(r, 1)
    async with db.session() as s:
        assert (await s.get(Item, last.id)).state == "active"
    await r.read(30, flow=0)
    async with db.session() as s:
        assert (await s.get(Item, last.id)).state == "resolved"
    await admin.post("/api/water/fill/stop")
    end = (await items())[-1]
    assert end.event_id == "water.fill_complete" and end.state == "active"
    r.clock["now"] += timedelta(minutes=5)
    await admin.post("/api/water/fill/start", json={"target_gallons": 10})
    now = await items()
    assert now[-1].event_id == "water.fill_started" and [i.id for i in now if i.state == "active"] == [now[-1].id]


async def test_notifications_turned_off_leaves_the_speakers(admin, app, fill_rig, speakers):  # noqa: F811
    await admin.post("/api/water/fill/start", json={"target_gallons": 10})
    assert [m for *_, m in await said()] == ["Freshwater fill monitoring started. The target is 10 gallons."]


# ---- the newer alerts ----
async def test_very_high_flow(admin, rig):  # noqa: F811
    await put(admin, alert_high_gpm=3)
    await rig.read(30, flow=GPM2 * 2)
    assert "water:high" not in await up(admin)  # one reading proves nothing
    await rig.read(30)
    assert (await up(admin))["water:high"]["title"] == "Very high water flow: 4.0 gallons per minute"
    await rig.read(30, flow=0)
    assert "water:high" not in await up(admin)


async def test_many_short_runs(admin, rig):  # noqa: F811
    await put(admin, alert_cycles_count=5)
    for i in range(5):
        assert "water:cycles" not in await up(admin)
        await rig.read(60, flow=0.5)
        await rig.read(10, flow=0)
        await rig.read(130)
    assert "water:cycles" in await up(admin)
    for _ in range(60):
        await rig.read(60)
    assert "water:cycles" not in await up(admin)


async def test_no_hour_without_water_may_be_a_slow_leak(admin, rig):  # noqa: F811
    top = rig.now.replace(minute=0, second=0, microsecond=0)
    async with db.session() as s:
        for i in range(1, 25):
            s.add(WaterHour(hour=top - timedelta(hours=i), gallons=0.2, covered_seconds=3600))
        await s.commit()
    assert (await up(admin))["water:slow"]["title"] == "Possible slow leak"
    async with db.session() as s:
        (await s.get(WaterHour, top - timedelta(hours=4))).gallons = 0  # one quiet hour: nothing leaks
        await s.commit()
    assert await up(admin) == {}


async def test_a_counter_that_creeps_without_flow(admin, rig):  # noqa: F811
    async with db.session() as s:
        for i in range(1, 5):
            t = rig.now - timedelta(hours=i)
            s.add(WaterIntake(start_at=t, end_at=t, gallons=0.2, kind="flow", precision="hour", counter_from=0, counter_to=1))
        await s.commit()
    assert "counter keeps rising" in (await up(admin))["water:slow"]["detail"]


async def test_contact_lost_while_water_ran(admin, rig):  # noqa: F811
    await flow(rig, 2)
    for _ in range(4):
        await rig.read(60, down=True)
    assert "water:lost" not in await up(admin)
    for _ in range(16):
        await rig.read(60, down=True)
    assert set(await up(admin)) == {"water:lost"}  # and not a second one about the same silence
    await rig.read(30, flow=0)
    assert await up(admin) == {}


async def test_silence_and_counter_events(admin, rig):  # noqa: F811
    seen = rig.now
    await put(admin, alert_silent=True, quiet_hours=1)
    async with db.session() as s:
        s.add(WaterEvent(at=rig.now, kind="reset", detail={}))
        s.add(WaterSession(started_at=rig.now, ended_at=rig.now, gallons=1))
        await s.commit()
    for _ in range(63):
        await rig.read(60, reported=seen)
    got = await up(admin)
    assert "water:silent" in got and [a["severity"] for k, a in got.items() if k.startswith("water:counter:")] == ["info"]
