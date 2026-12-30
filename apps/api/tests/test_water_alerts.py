"""Water alerts: when they are raised, held and cleared, and what is said about a fill."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from rvcc.db import db
from rvcc.modules import announcements as ann
from rvcc.modules.announcements.models import Delivery
from rvcc.modules.atlas import facts
from rvcc.modules.control_center.models import Alert
from rvcc.modules.homeassistant import cache as ha_cache
from rvcc.modules.water import alerts
from rvcc.modules.water.models import WaterDay, WaterFill, WaterState

from .test_announcements import dest, drain, setup
from .test_water import START, now, rig  # noqa: F401  (rig is a fixture)
from .test_water_fills import GPM2, fill_rig  # noqa: F401

CHI = ZoneInfo("America/Chicago")


async def put(admin, **values):
    r = await admin.put("/api/modules/water/settings", json=values)
    assert r.status_code == 200, r.text


async def up(admin) -> dict[str, dict]:
    """The water alerts that are up after a check."""
    assert (await admin.post("/api/alerts/evaluate")).status_code == 204
    return {a["key"]: a for a in (await admin.get("/api/alerts")).json() if a["module"] == "water"}


async def flow(rig, minutes, **first):  # noqa: F811
    await rig.read(30, flow=GPM2, **first)
    for _ in range(round(minutes * 2)):
        await rig.read(30)


# ---- running water ----
async def test_warning_after_ten_minutes_and_critical_after_twenty(admin, rig):  # noqa: F811
    await flow(rig, 9)
    assert await up(admin) == {}
    await flow(rig, 1)
    a = (await up(admin))["water:flow"]
    assert (a["severity"], a["title"]) == ("warning", "Water running for 10 minutes")
    assert "gallons so far" in a["detail"] and "leak" not in (a["title"] + a["detail"]).lower()
    assert (await admin.post(f"/api/alerts/{a['id']}/ack")).status_code == 200
    await flow(rig, 5)
    same = (await up(admin))["water:flow"]
    assert same["id"] == a["id"] and same["acknowledged_at"]  # seen: it stays seen while it doesn't get worse
    await flow(rig, 5)
    worse = (await up(admin))["water:flow"]
    assert (worse["severity"], worse["acknowledged_at"]) == ("critical", None) and "20 minutes" in worse["title"]
    await rig.read(30, flow=0)
    assert "water:flow" in await up(admin)  # maybe only a pause
    await rig.read(35)
    assert "water:flow" not in await up(admin)


async def test_each_alert_can_be_turned_off_and_has_its_own_threshold(admin, rig):  # noqa: F811
    await put(admin, alert_flow=False, alert_long_minutes=12, alert_session=False)
    await flow(rig, 11)
    assert await up(admin) == {}
    await flow(rig, 1)
    assert (await up(admin))["water:flow"]["severity"] == "critical"
    await put(admin, alert_long=False)
    assert await up(admin) == {}
    r = await admin.put("/api/modules/water/settings", json={"alert_flow": True, "alert_long": True, "alert_flow_minutes": 30, "alert_long_minutes": 20})
    assert r.status_code == 422


async def test_stale_readings_raise_nothing(admin, rig):  # noqa: F811
    await flow(rig, 8)
    seen = rig.now
    for _ in range(20):  # Home Assistant repeats the last value; the meter said nothing new
        await rig.read(30, reported=seen)
    assert set(await up(admin)) <= {"water:lost"}  # nothing about running water, only that nobody can see it


async def test_an_alert_is_held_while_contact_is_lost(admin, rig):  # noqa: F811
    await flow(rig, 11)
    first = (await up(admin))["water:flow"]
    for _ in range(12):
        await rig.read(30, down=True)
    held = (await up(admin))["water:flow"]
    assert held["id"] == first["id"] and held["severity"] == "warning"  # nobody saw it run for 20 minutes
    await rig.read(30, flow=0)
    await rig.read(60)
    assert "water:flow" not in await up(admin)


async def test_large_session_and_pause(admin, rig):  # noqa: F811
    await put(admin, alert_flow=False, alert_long=False)
    await flow(rig, 11)
    a = (await up(admin))["water:session"]
    assert a["title"] == "More than 20 gallons in one go"
    d = (await admin.post("/api/water/alerts/pause", json={"minutes": 60})).json()
    assert d["alerts_paused_until"]
    assert await up(admin) == {}
    await admin.post("/api/water/alerts/pause", json={"minutes": 0})
    assert "water:session" in await up(admin)
    await rig.read(30, flow=0)
    await rig.read(35, counter=523)
    assert (await up(admin))["water:session"]["detail"] == "It was 23 gallons."
    for _ in range(21):
        await rig.read(30)
    assert await up(admin) == {}


# ---- night ----
def test_night_minutes():
    def at(h, m=0, d=29):
        return datetime(2026, 12, d, h, m, tzinfo=CHI)
    need = timedelta(minutes=3)
    assert alerts.night_since(at(22, 50), at(23, 2), "23:00", "06:00", need, CHI) is None
    assert alerts.night_since(at(22, 50), at(23, 4), "23:00", "06:00", need, CHI) == at(23, 3)
    assert alerts.night_since(at(2, 0, 30), at(2, 5, 30), "23:00", "06:00", need, CHI) == at(2, 3, 30)
    assert alerts.night_since(at(5, 58), at(6, 30), "23:00", "06:00", need, CHI) is None
    assert alerts.night_since(at(13, 0), at(13, 9), "12:00", "14:00", need, CHI) == at(13, 3)
    assert alerts.night_since(at(2), at(3), "00:00", "00:00", need, CHI) is None


async def test_water_at_night_is_one_alert_that_escalates(admin, rig):  # noqa: F811
    rig.clock["now"] = datetime(2026, 12, 30, 8, 0, tzinfo=UTC)  # 2:00 in Chicago
    await rig.read(30)
    await flow(rig, 3)
    got = await up(admin)
    assert set(got) == {"water:overnight"} and got["water:overnight"]["title"] == "Water running at night for 3 minutes"
    await put(admin, alert_session=False)
    await flow(rig, 17)
    got = await up(admin)
    assert set(got) == {"water:overnight"} and got["water:overnight"]["severity"] == "critical"


# ---- the day ----
async def test_daily_limit_leaves_tank_fills_out(admin, fill_rig):  # noqa: F811
    r = fill_rig
    await put(admin, alert_day_gallons=15, alert_flow=False, alert_long=False)
    await admin.post("/api/water/fill/start")
    await r.run(9, 518)
    await admin.post("/api/water/fill/stop")
    assert await up(admin) == {}
    await r.run(8, 534)
    got = await up(admin)
    assert set(got) == {"water:daily:2026-12-29"} and got["water:daily:2026-12-29"]["detail"] == "16 gallons used so far."


async def test_unusual_needs_an_established_average_of_full_days(admin, rig):  # noqa: F811
    await put(admin, alert_flow=False, alert_long=False)
    async with db.session() as s:
        (await s.get(WaterState, 1)).tracking_since = START - timedelta(days=20)
        for i in range(1, 9):  # two of them were hardly read: they don't count
            s.add(WaterDay(timezone="America/Chicago", day=date(2026, 12, 29) - timedelta(days=i), gallons=10 if i > 2 else 0, covered_seconds=86000 if i > 2 else 9000))
        await s.commit()
    await rig.run(8, 516)
    assert await up(admin) == {}  # six full days are too few
    await put(admin, alert_unusual_days=6)
    a = (await up(admin))["water:unusual:2026-12-29"]
    assert a["detail"] == "16 gallons used so far. A usual day is 10 gallons."
    await put(admin, alert_unusual_pct=100)
    assert await up(admin) == {}


# ---- the meter ----
async def test_battery_is_only_judged_when_it_is_known(admin, rig):  # noqa: F811
    await rig.read(30, battery="unknown")
    assert await up(admin) == {}
    await rig.read(30, battery=19)
    assert (await up(admin))["water:battery"]["title"] == "Water meter battery low: 19%"
    await rig.read(30, battery="unknown")
    assert "water:battery" in await up(admin)
    await rig.read(30, battery=22)
    assert "water:battery" in await up(admin)  # no back and forth around the limit
    await rig.read(30, battery=90)
    assert await up(admin) == {}


async def test_disconnected_after_fifteen_minutes(admin, rig):  # noqa: F811
    for _ in range(28):
        await rig.read(30, down=True)
    assert await up(admin) == {}
    for _ in range(4):
        await rig.read(30, down=True)
    assert set(await up(admin)) == {"water:offline"}
    await admin.post("/api/water/alerts/pause", json={"minutes": 60})
    assert set(await up(admin)) == {"water:offline"}  # a pause is about water use
    await rig.read(30)
    assert await up(admin) == {}


# ---- filling ----
async def test_a_fill_raises_no_usage_alerts_but_warns_when_full(admin, fill_rig):  # noqa: F811
    r = fill_rig
    await admin.post("/api/water/fill/start", json={"target_pct": 60})
    await flow(r, 25)
    assert await up(admin) == {}
    r.tank = 33
    await flow(r, 15)
    got = await up(admin)
    assert set(got) == {"water:fill_full"} and got["water:fill_full"]["title"] == "Freshwater tank reached 60%, water still running"
    assert got["water:fill_full"]["severity"] == "critical"
    await admin.post("/api/water/fill/stop")
    assert await up(admin) == {}  # finished: a moment to walk to the tap
    await flow(r, 2)
    got = await up(admin)  # and then it is watched until the water is off
    assert set(got) == {"water:fill_full"} and got["water:fill_full"]["severity"] == "critical"
    await r.read(30, flow=0)
    await r.read(60)
    assert await up(admin) == {}


async def test_a_forgotten_fill_is_noticed_without_any_level(admin, rig):  # noqa: F811
    await put(admin, fill_max_minutes=30)
    await admin.post("/api/water/fill/start")
    await flow(rig, 28)
    assert await up(admin) == {}
    await flow(rig, 2)
    assert (await up(admin))["water:fill_long"]["title"] == "Freshwater fill running for 30 minutes"


# ---- what is said ----
@pytest.fixture
async def speakers(admin, app, monkeypatch):
    async def utc(session, registry=None):
        return ZoneInfo("UTC")
    monkeypatch.setattr(ann, "local_tz", utc)
    await setup(admin, app, dest(announce_recovery=True))
    assert (await admin.put("/api/modules/notifications/settings", json={"active": False})).status_code == 200  # the speakers alone


async def said():
    async with db.session() as s:
        return [(d.kind, d.status, d.message) for d in (await s.execute(select(Delivery).order_by(Delivery.created_at))).scalars()]


async def test_fill_progress_is_said_once(admin, fill_rig, speakers):  # noqa: F811
    """Without the notification service the speakers get the progress, and the warnings come from the alerts."""
    r = fill_rig
    await admin.post("/api/water/fill/start", json={"target_gallons": 40})
    await flow(r, 21)
    await r.read(30, flow=0)
    await r.read(60)
    await admin.post("/api/water/fill/stop")
    got = [m for *_, m in await said()]
    assert got[0] == "Freshwater fill monitoring started. The target is 40 gallons."
    assert [m.split(".")[0] for m in got[1:]] == [
        "Water is flowing into the freshwater tank", "The freshwater fill is 75 percent done", "The freshwater fill has about 2 minutes left",
        "About 1 minute left on the freshwater fill", "Freshwater fill complete"]


async def test_fill_announcements_can_be_off_and_keep_quiet_hours(admin, app, fill_rig, speakers):  # noqa: F811
    r = fill_rig
    await put(admin, announce_fill=False)
    await admin.post("/api/water/fill/start")
    await flow(r, 3)
    await admin.post("/api/water/fill/stop")
    assert await said() == []
    again = (await admin.post("/api/water/fill/start")).json()["fill"]
    assert again["gallons"] > 5  # finished by mistake while the water ran on: the same fill goes on
    await admin.post("/api/water/fill/stop")
    await r.read(30, flow=0)
    await put(admin, announce_fill=True)
    await setup(admin, app, dest(quiet_hours=True, quiet_start="00:00", quiet_end="23:59"))
    await admin.post("/api/water/fill/start")
    await flow(r, 3)
    await admin.post("/api/water/fill/stop")
    assert {x[1] for x in await said()} == {"skipped"}


async def test_water_alerts_can_be_silent(admin, rig, speakers):  # noqa: F811
    await put(admin, announce_alerts=False)
    await flow(rig, 10)
    await up(admin)
    await drain()
    assert await said() == []
    await flow(rig, 10)
    await up(admin)
    await drain()
    assert [m for *_, m in await said()][0].startswith("Warning! Water still running after 20 minutes.")  # critical is never silent


async def test_atlas_facts(admin, app, rig):  # noqa: F811
    await put(admin, address_name="Lukas")
    await flow(rig, 10)
    await up(admin)
    reg = app.state.registry

    async def find(recovery=False):
        async with db.session() as s:
            a = (await s.execute(select(Alert).where(Alert.key == "water:flow"))).scalars().one()
            info = facts.AlertInfo(a.key, a.module, a.severity, a.title, a.detail, a.entity_id, a.raised_at, ha_cache.now() if recovery else None)
            return await facts.find(s, reg, info, recovery=recovery)
    found, v = await find()
    assert found.id == "water.flow" and (v["person"], v["duration"]) == ("Lukas", "ten minutes") and v["gallons"].endswith(" gallons")
    # The alert can end while water still runs (a pause): then nothing about an amount is claimed.
    found, v = await find(recovery=True)
    assert found.id == "water.stopped" and "gallons" not in v and "duration" not in v
    await rig.read(30, flow=0)
    await rig.read(35, counter=523)
    _, v = await find(recovery=True)
    assert v["gallons"] == "twenty-three gallons"


async def test_only_family_members_pause(admin, rig, make_client):  # noqa: F811
    assert (await admin.post("/api/water/alerts/pause", json={"minutes": 5000})).status_code == 422
    r = await admin.post("/api/users", json={"username": "guest", "display_name": "Guest", "password": "guest-pass-1", "role": "viewer"})
    assert r.status_code == 201, r.text
    viewer = await make_client("guest", "guest-pass-1")
    assert (await viewer.post("/api/water/alerts/pause", json={"minutes": 60})).status_code == 403
    assert (await now(viewer))["alerts_paused_until"] is None
