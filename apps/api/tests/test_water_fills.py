"""Filling the freshwater tank, and water per campground stay."""

from datetime import UTC, date, datetime, time, timedelta

import pytest

from rvcc.db import db
from rvcc.modules.compass import history as hist
from rvcc.modules.reservations.models import Stay
from rvcc.modules.trips.models import TripStop
from rvcc.modules.water import fills
from rvcc.modules.water.models import WaterFill, WaterSession, WaterState

from .test_water import START, consistent, now, rig, rows  # noqa: F401  (rig is a fixture)

GPM2 = 7.570823568


@pytest.fixture
async def fill_rig(admin, rig):  # noqa: F811
    hist._last.clear()
    hist._loaded.clear()
    r = await admin.put("/api/modules/water/settings", json={"fresh_capacity_gal": 90})
    assert r.status_code == 200, r.text
    rig.tank = 0
    await rig.read(30)
    return rig


# ---- how full, and how sure ----
def est(**k):
    base = dict(start_pct=0, now_pct=0, step_pct=None, step_gallons=None, gallons=0.0, capacity=90, target=100, gpm=2.0)
    return fills.estimate(**{**base, **k})


def test_before_the_sensor_steps_only_a_range_is_known():
    e = est(gallons=9)
    assert (e["low_pct"], e["high_pct"]) == (10, 34) and not e["precise"]
    assert (e["est_pct"], e["confidence"], e["eta_seconds"]) == (10, "low", 2430)  # 81 gallons at 2 gal/min, but nobody should rely on it
    assert (e["remaining_low_gal"], e["remaining_high_gal"]) == (pytest.approx(59.4), 81)


def test_after_a_step_the_meter_takes_over():
    e = est(now_pct=33, step_pct=33, step_gallons=20, gallons=38)
    assert e["low_pct"] == e["high_pct"] == 53 and e["precise"]
    assert e["remaining_high_gal"] == pytest.approx(42.3) and e["eta_seconds"] == round(42.3 / 2 * 60)
    assert est(now_pct=33, step_pct=33, step_gallons=20, gallons=38, gpm=None)["eta_seconds"] is None


def test_overfull_is_warned_about_early():
    assert est(start_pct=66, now_pct=66)["may_be_full"]  # 2/3 can mean almost full
    assert not est(start_pct=33, now_pct=33)["may_be_full"]
    e = est(start_pct=66, now_pct=100, step_pct=100, step_gallons=20, gallons=20)
    assert e["target_reached"] and e["may_be_full"] and e["eta_seconds"] is None


def test_unknown_level_or_capacity_is_never_guessed():
    e = est(start_pct=None, now_pct=None)
    assert e["low_pct"] is None and e["remaining_high_gal"] is None and not e["target_reached"] and not e["may_be_full"]
    e = est(capacity=None, now_pct=33, start_pct=33, gallons=50)
    assert e["remaining_high_gal"] is None and not e["precise"]


# ---- a fill from start to stop ----
async def test_manual_fill(admin, fill_rig):
    r = fill_rig
    await r.run(1, 502)  # someone washes hands first
    d = (await admin.post("/api/water/fill/start", json={"target_pct": 100})).json()
    assert (d["fill"]["start_pct"], d["fill"]["gallons"], d["fill"]["target_pct"], d["tank"]["capacity_from"]) == (0, 0, 100, "water")
    assert (await admin.post("/api/water/fill/start")).status_code == 409
    await r.read(30, flow=GPM2)
    for _ in range(20):
        await r.read(30)
    r.tank = 33
    await r.read(30)
    for _ in range(4):
        await r.read(30)
    f = (await now(admin))["fill"]
    assert (f["tank_pct"], f["gallons"], f["avg_gpm"], f["flow_gpm"]) == (33, 25.0, 2.0, 2.0)
    assert f["precise"] and f["low_pct"] == pytest.approx(33 + 4 / 90 * 100, abs=0.1) and f["eta_seconds"] > 0
    await r.read(30, flow=0)
    await r.read(5, counter=528.2)
    d = (await admin.post("/api/water/fill/stop")).json()
    assert d["fill"] is None and d["totals"]["today"]["gallons"] == 28.2
    assert (d["totals"]["today"]["fill_gallons"], d["totals"]["today"]["direct_gallons"]) == (26.2, 2.0)
    [f] = (await admin.get("/api/water/fills")).json()["fills"]
    assert (f["gallons"], f["start_pct"], f["end_pct"], f["ended_by"], f["estimated"]) == (26.2, 0, 33, "person", False)
    await r.run(1, 530.2)  # afterwards water is ordinary use again
    d = await now(admin)
    assert d["totals"]["today"]["direct_gallons"] == 4 and await consistent() == 30.2


async def test_the_last_gallons_arrive_after_stop(admin, fill_rig):
    r = fill_rig
    await admin.post("/api/water/fill/start")
    await r.read(30, flow=GPM2)
    for _ in range(4):
        await r.read(30)
    await admin.post("/api/water/fill/stop")  # pressed before the tap is closed
    await r.read(10, flow=0)
    await r.read(5, counter=505)
    [f] = (await admin.get("/api/water/fills")).json()["fills"]
    assert f["gallons"] == 5 and not f["estimated"]


async def test_only_water_after_the_button_counts(admin, fill_rig):
    r = fill_rig
    await r.read(30, flow=GPM2)
    for _ in range(4):
        await r.read(30)
    d = (await admin.post("/api/water/fill/start")).json()  # the tap is already open
    assert d["current"]["gallons"] == 4 and (d["fill"]["gallons"], d["fill"]["low_pct"]) == (0, 0)
    for _ in range(4):
        await r.read(30)
    f = (await now(admin))["fill"]
    assert (f["gallons"], f["avg_gpm"]) == (4, 2)
    await r.read(30, flow=0)
    await r.read(5, counter=509)
    t = (await admin.post("/api/water/fill/stop")).json()["totals"]["today"]
    assert (t["gallons"], t["fill_gallons"], t["direct_gallons"]) == (9, 5, 4)


async def test_cancel_gives_the_water_back(admin, fill_rig):
    r = fill_rig
    await admin.post("/api/water/fill/start")
    await r.run(2, 504)
    d = (await admin.post("/api/water/fill/cancel")).json()
    assert d["totals"]["today"]["fill_gallons"] == 0 and d["totals"]["today"]["gallons"] == 4
    assert (await admin.get("/api/water/fills")).json()["fills"] == []
    [s] = await rows(WaterSession)
    assert s.category is None and s.fill_id is None
    assert (await admin.post("/api/water/fill/stop")).status_code == 409


async def test_a_forgotten_fill_ends_by_itself(admin, fill_rig):
    r = fill_rig
    await admin.post("/api/water/fill/start")
    await r.run(2, 504)
    for _ in range(31):
        await r.read(60)
    assert (await now(admin))["fill"] is None
    [f] = await rows(WaterFill)
    [s] = await rows(WaterSession)
    assert (f.status, f.ended_by, f.ended_at) == ("done", "idle", s.ended_at)
    await admin.post("/api/water/fill/start")
    for _ in range(31):
        await r.read(60)
    assert [x.status for x in await rows(WaterFill)] == ["done", "cancelled"]


async def test_water_recovered_during_a_fill_belongs_to_it(admin, fill_rig):
    r = fill_rig
    await admin.post("/api/water/fill/start")
    await r.read(30)
    for _ in range(8):
        await r.read(60, down=True)
    await r.read(30, counter=512)
    d = await now(admin)
    assert (d["fill"]["gallons"], d["fill"]["recovered_gallons"], d["totals"]["today"]["fill_gallons"]) == (12, 12, 12)


async def test_bluetooth_outage_and_restart_do_not_end_a_fill(admin, fill_rig):
    r = fill_rig
    await admin.post("/api/water/fill/start")
    await r.read(30, flow=GPM2)
    await r.read(30)
    await r.read(60, down=True)
    r.app.state.registry  # noqa: B018  (nothing is kept in memory: the row in the database is the fill)
    await r.read(30)
    await r.read(30, flow=0)
    await r.read(5, counter=505)
    f = (await now(admin))["fill"]
    assert f["gallons"] == 5 and f["sessions"] == 1


# ---- found or chosen afterwards ----
async def test_a_rising_tank_suggests_a_fill_and_a_person_decides(admin, fill_rig):
    r = fill_rig
    await r.run(5, 510)
    assert (await now(admin))["suggested_fill"] is None  # the level did not move
    await r.read(30, flow=GPM2)
    for _ in range(10):
        await r.read(30)
    r.tank = 33
    await r.read(30)
    await r.read(30, flow=0)
    await r.read(5, counter=522)
    for _ in range(3):
        await r.read(30)
    d = await now(admin)
    f = d["suggested_fill"]
    assert (f["gallons"], f["start_pct"], f["end_pct"]) == (12, 0, 33)
    assert d["totals"]["today"]["fill_gallons"] == 0  # not before someone confirms it
    d = (await admin.post(f"/api/water/fills/{f['id']}/confirm")).json()
    assert d["suggested_fill"] is None and d["totals"]["today"]["fill_gallons"] == 12
    assert (await admin.post(f"/api/water/fills/{f['id']}/dismiss")).status_code == 404


async def test_a_dismissed_suggestion_does_not_come_back(admin, fill_rig):
    r = fill_rig
    await r.read(30, flow=GPM2)
    for _ in range(5):
        await r.read(30)
    r.tank = 33
    await r.read(30)
    await r.read(30, flow=0)
    await r.read(5, counter=507)
    await r.read(30)
    f = (await now(admin))["suggested_fill"]
    await admin.post(f"/api/water/fills/{f['id']}/dismiss")
    for _ in range(4):
        await r.read(30)
    d = await now(admin)
    assert d["suggested_fill"] is None and d["totals"]["today"]["fill_gallons"] == 0 and len(await rows(WaterFill)) == 1
    [s] = await rows(WaterSession)  # and it can still be made a fill by hand
    await admin.patch(f"/api/water/sessions/{s.id}", json={"category": "fresh_fill"})
    assert (await now(admin))["totals"]["today"]["fill_gallons"] == 7


async def test_a_session_can_become_a_fill_later_and_back(admin, fill_rig):
    r = fill_rig
    await r.run(5, 510)
    [s] = await rows(WaterSession)
    await admin.patch(f"/api/water/sessions/{s.id}", json={"category": "fresh_fill"})
    [f] = (await admin.get("/api/water/fills")).json()["fills"]
    assert (f["source"], f["gallons"], f["start_pct"]) == ("classified", 10, 0)
    await admin.patch(f"/api/water/sessions/{s.id}", json={"category": "shower"})
    assert (await admin.get("/api/water/fills")).json()["fills"] == []
    assert (await now(admin))["totals"]["today"]["fill_gallons"] == 0


async def test_capacity_comes_from_the_settings_that_exist(admin, fill_rig):
    await admin.put("/api/modules/water/settings", json={"fresh_capacity_gal": None})
    t = (await now(admin))["tank"]
    assert (t["capacity_gal"], t["capacity_from"], t["pct"]) == (83, "rv_info", 0)


# ---- stays ----
async def test_water_per_stay(admin, fill_rig):
    r = fill_rig
    async with db.session() as session:
        (await session.get(WaterState, 1)).tracking_since = START - timedelta(days=3)
        old = Stay(name="Old", arrival_date=date(2026, 12, 20), departure_date=date(2026, 12, 29), timezone="America/Chicago",
                   check_out_time=time(11), hookups=[], notes="", extra={})
        cur = Stay(name="New", arrival_date=date(2026, 12, 29), departure_date=date(2027, 1, 3), timezone="America/Chicago",
                   check_in_time=time(13), hookups=[], notes="", extra={})
        gone = Stay(name="Before the meter", arrival_date=date(2026, 11, 1), departure_date=date(2026, 11, 5), timezone="America/Chicago",
                    hookups=[], notes="", extra={})
        session.add_all([old, cur, gone])
        session.add(WaterSession(started_at=START - timedelta(days=1), ended_at=START - timedelta(days=1) + timedelta(minutes=9), gallons=18,
                                 basis="counter", peak_gpm=2.4, flow_seconds=540))
        from rvcc.modules.water.models import WaterIntake
        session.add(WaterIntake(start_at=START - timedelta(days=1), end_at=START - timedelta(days=1) + timedelta(minutes=9), gallons=18,
                                kind="session", precision="hour", counter_from=0, counter_to=18))
        await session.commit()
        ids = [str(old.id), str(cur.id)]
    await r.run(2, 504)
    await admin.post("/api/water/fill/start")
    await r.run(5, 514)
    await admin.post("/api/water/fill/stop")
    got = (await admin.get("/api/water/stays")).json()["stays"]
    assert set(got) == set(ids)
    a, b = got[ids[0]], got[ids[1]]
    assert (a["gallons"], a["partial"], a["sessions"], a["longest_seconds"], a["peak_gpm"]) == (18, True, 1, 540, 2.4)
    assert a["highest_day"] == {"day": "2026-12-28", "gallons": 18} and not a["current"]
    assert a["days"] == pytest.approx(2.875, abs=0.01) and a["per_day"] == pytest.approx(18 / 2.875, abs=0.01)
    assert (b["gallons"], b["fill_gallons"], b["direct_gallons"], b["fills"], b["per_day"]) == (14, 10, 4, 1, None)
    assert b["current"] and not b["partial"]


async def test_a_stay_ends_when_the_rv_leaves(admin, fill_rig):
    r = fill_rig
    await r.run(1, 502)
    left = r.now
    async with db.session() as session:
        s = Stay(name="Short", arrival_date=date(2026, 12, 28), departure_date=date(2026, 12, 30), timezone="America/Chicago",
                 hookups=[], notes="", extra={})
        session.add_all([s, TripStop(name="Short", latitude=30, longitude=-97, arrived_at=datetime(2026, 12, 28, 22, tzinfo=UTC), departed_at=left,
                                     source="auto", address={}, notes="", extra={})])
        await session.commit()
        sid = str(s.id)
    await r.run(1, 505)
    got = (await admin.get("/api/water/stays")).json()["stays"][sid]
    assert got["gallons"] == 2 and got["to"][:19] == left.isoformat()[:19] and got["partial"]
