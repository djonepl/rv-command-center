"""Planning a freshwater fill, what is left in the tank, and where every gallon went."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from rvcc.db import db
from rvcc.modules.compass import history as hist
from rvcc.modules.trips.models import TripStop
from rvcc.modules.water import fills, fresh
from rvcc.modules.water.models import WaterFill, WaterSession

from .test_water import consistent, now, rig, rows  # noqa: F401
from .test_water_fills import GPM2, est, fill_rig  # noqa: F401

CHI = ZoneInfo("America/Chicago")
T = datetime(2026, 12, 20, 12, tzinfo=CHI)


# ---- the plan ----
@pytest.mark.parametrize("start, target, gallons", [(0, 100, 83.0), (25, 100, 62.25), (50, 100, 41.5), (25, 75, 41.5), (0, 90, 74.7)])
def test_gallons_needed(start, target, gallons):
    e = fills.estimate(start_pct=start, now_pct=None, step_pct=None, step_gallons=None, gallons=0, capacity=83, target=target, gpm=None, start_from="person")
    assert e["planned_gal"] == e["remaining_gal"] == pytest.approx(gallons) and not e["target_reached"]


def test_a_sensor_that_stays_behind_never_hides_the_target():
    e = est(gallons=88, target=95)  # the sensor still says empty after 88 of 90 gallons
    assert e["target_reached"] and e["mismatch"] == "sensor_behind" and e["may_be_full"] is False and e["high_pct"] == pytest.approx(97.8, abs=0.1)
    e = est(gallons=5, now_pct=66, step_pct=66, step_gallons=5)
    assert e["mismatch"] == "sensor_ahead" and e["confidence"] == "low" and e["est_pct"] == 66  # the fuller reading counts


def test_a_target_in_gallons_needs_no_level():
    e = est(start_pct=None, now_pct=None, capacity=None, gallons=10, target=None, target_gallons=30, gpm=2)
    assert (e["remaining_gal"], e["planned_gal"], e["eta_seconds"], e["confidence"]) == (20, 30, 600, "high")
    assert est(gallons=30, target=None, target_gallons=30)["target_reached"]


async def test_correcting_the_start_and_changing_the_target(admin, fill_rig):  # noqa: F811
    r = fill_rig
    d = (await admin.post("/api/water/fill/start", json={"target_pct": 75, "start_pct": 25})).json()
    f = d["fill"]
    assert (f["phase"], f["start_pct"], f["start_from"], f["planned_gal"], f["counter_start"], f["confidence"]) == ("waiting", 25, "person", 45, 500, "medium")
    await r.read(30, flow=GPM2)
    for _ in range(4):
        await r.read(30)
    f = (await now(admin))["fill"]
    assert (f["phase"], f["gallons"], f["est_pct"], f["remaining_gal"], f["eta_seconds"]) == ("running", 4, pytest.approx(29.4, abs=0.1), 41, 1230)
    assert f["done_at"][:19] == (r.now + timedelta(seconds=1230)).isoformat()[:19] and f["progress_pct"] == pytest.approx(8.9)
    f = (await admin.patch("/api/water/fill", json={"target_gallons": 10})).json()["fill"]
    assert (f["target_pct"], f["target_gallons"], f["remaining_gal"]) == (None, 10, 6)
    f = (await admin.patch("/api/water/fill", json={"start_pct": 25, "target_pct": 90})).json()["fill"]
    assert (f["est_pct"], f["target_gallons"], f["gallons"]) == (pytest.approx(29.4, abs=0.1), None, 4)
    r.tank = 33  # from here the sensor's step is the better reference
    await r.read(30)
    f = (await now(admin))["fill"]
    assert f["precise"] and f["est_pct"] == 33 and f["confidence"] == "high"
    f = (await admin.patch("/api/water/fill", json={"start_pct": 40})).json()["fill"]  # somebody looked: that counts again
    await r.read(30)
    f = (await now(admin))["fill"]
    assert not f["precise"] and f["est_pct"] == pytest.approx(40 + 6 / 90 * 100, abs=0.1)
    f = (await admin.patch("/api/water/fill", json={"start_pct": None})).json()["fill"]
    assert f["start_from"] == "sensor"
    assert (await admin.patch("/api/water/fill", json={"target_pct": 50, "target_gallons": 5})).status_code == 422


async def test_a_pause_loses_no_water_and_does_not_end_the_fill(admin, fill_rig):  # noqa: F811
    r = fill_rig
    await admin.post("/api/water/fill/start", json={"target_gallons": 12})
    await r.run(2, 504)
    assert (await admin.post("/api/water/fill/pause")).json()["fill"]["paused_at"]
    for _ in range(40):
        await r.read(60)
    await r.run(2, 508)  # water in the pause goes into the tank too
    f = (await admin.post("/api/water/fill/resume")).json()["fill"]
    assert (f["gallons"], f["paused_at"], f["phase"], f["sessions"]) == (8, None, "stopped", 2)
    await r.read(30, flow=GPM2)
    for _ in range(5):
        await r.read(30)
    f = (await now(admin))["fill"]
    assert f["phase"] == "over" and f["target_reached"] and f["remaining_gal"] == 0  # still running past the target
    await r.read(30, flow=0)
    await r.read(5, counter=513)
    assert (await now(admin))["fill"]["phase"] == "reached"
    assert len(await rows(WaterFill)) == 1 and await consistent() == 13


async def test_the_time_left_follows_a_smoothed_flow(admin, fill_rig):  # noqa: F811
    r = fill_rig
    await admin.post("/api/water/fill/start", json={"target_gallons": 50})
    await r.read(30, flow=GPM2)
    for _ in range(4):
        await r.read(30)
    await r.read(5, flow=GPM2 / 2)
    f = (await now(admin))["fill"]
    assert f["flow_gpm"] == 1 and 1.8 < f["flow_avg_gpm"] < 2


async def test_without_contact_the_fill_says_so(admin, fill_rig):  # noqa: F811
    r = fill_rig
    await admin.post("/api/water/fill/start", json={"target_gallons": 50})
    await r.read(30, flow=GPM2)
    await r.read(30)
    await r.read(60, down=True)
    f = (await now(admin))["fill"]
    assert (f["phase"], f["eta_seconds"], f["confidence"]) == ("no_contact", None, "low") and f["gallons"] > 0


async def test_a_finished_fill_can_be_taken_back(admin, fill_rig):  # noqa: F811
    r = fill_rig
    await admin.post("/api/water/fill/start", json={"start_pct": 10})
    await r.run(5, 510)
    await admin.post("/api/water/fill/stop")
    [f] = (await admin.get("/api/water/fills")).json()["fills"]
    assert f["est_end_pct"] == pytest.approx(21.1)
    d = (await admin.post(f"/api/water/fills/{f['id']}/release")).json()
    assert (d["totals"]["today"]["fill_gallons"], d["totals"]["today"]["direct_gallons"]) == (0, 10) and await consistent() == 10
    [s] = await rows(WaterSession)
    assert s.fill_id is None and s.category is None
    assert (await admin.post(f"/api/water/fills/{f['id']}/release")).status_code == 404


# ---- where the water went ----
async def test_unclassified_water_is_a_part_of_its_own(admin, fill_rig):  # noqa: F811
    r = fill_rig
    await r.run(2, 504)
    for _ in range(8):
        await r.read(60, down=True)
    await r.read(30, counter=510)  # came in while nobody could look
    await admin.post("/api/water/fill/start")
    await r.run(5, 520)
    d = (await admin.post("/api/water/fill/stop")).json()
    for k in ("today", "month", "year", "lifetime"):
        b = d["breakdown"][k]
        assert (b["gallons"], b["fill_gallons"], b["direct_gallons"], b["unclassified_gallons"]) == (20, 10, 4, 6), k
    a = (await admin.get("/api/water/diagnostics")).json()["accounting"]
    assert (a["confirmed"], a["estimated"], a["counter_rise"], a["difference"], a["breaks"]) == (20, 0, 20, 0, 0) and a["reconciled_at"]


async def test_water_per_place(admin, fill_rig):  # noqa: F811
    r = fill_rig
    begin = r.now
    await r.run(2, 504)
    moved = r.now
    await r.run(1, 506)  # on the way: at no place
    there = r.now
    async with db.session() as s:
        for name, a, b in (("Lake", begin - timedelta(hours=2), moved), ("Desert", there, None)):
            s.add(TripStop(name=name, latitude=30, longitude=-97, arrived_at=a, departed_at=b, source="auto", address={}, notes="", extra={}))
        await s.commit()
    await admin.post("/api/water/fill/start")
    await r.run(3, 512)
    await admin.post("/api/water/fill/stop")
    got = (await admin.get("/api/water/places")).json()["places"]
    assert [(p["name"], p["gallons"], p["fill_gallons"], p["direct_gallons"], p["current"]) for p in got] == [
        ("Desert", 6, 6, 0, True), ("Lake", 4, 0, 4, False)]


# ---- what is left ----
def test_the_level_is_known_when_the_sensor_steps():
    s = [(T, 100.0), (T + timedelta(hours=10), 66.0), (T + timedelta(hours=11), None), (T + timedelta(hours=20), 33.0), (T + timedelta(hours=30), 0.0)]
    assert [(a.at, a.pct) for a in fresh.crossings(s)] == [(T + timedelta(hours=10), 100), (T + timedelta(hours=30), 33)]


def test_usual_use_leaves_out_city_days_fills_and_draining():
    a = [fresh.Anchor(T, 66, "sensor"), fresh.Anchor(T + timedelta(days=3), 33, "sensor")]
    assert fresh.usual(a, [], 100, set(), CHI) == (pytest.approx(11), timedelta(days=3))
    assert fresh.usual(a, [], 100, {date(2026, 12, 21)}, CHI) == (pytest.approx(16.5), timedelta(days=2))
    assert fresh.usual(a, [(T + timedelta(days=1), T + timedelta(days=1, hours=1))], 100, set(), CHI)[0] is None
    assert fresh.usual([a[0], fresh.Anchor(T + timedelta(hours=1), 33, "sensor")], [], 100, set(), CHI)[0] is None


def test_the_estimate_stays_inside_what_the_sensor_says():
    a = fresh.Anchor(T, 66, "sensor")
    j = fresh.judge(a, 33, 10, timedelta(days=2), 100, T + timedelta(days=2))
    assert (j["pct"], j["low_pct"], j["high_pct"], j["confidence"]) == (46, 33, 67, "medium")
    assert fresh.judge(a, 33, 10, timedelta(days=9), 100, T + timedelta(days=9))["confidence"] == "low"  # should have been empty
    assert fresh.judge(a, 33, 10, timedelta(0), 100, T + timedelta(hours=3))["confidence"] == "high"
    assert fresh.judge(None, 33, None, timedelta(0), 100, T) == {"pct": 33, "low_pct": 33, "high_pct": 67, "confidence": "low"}
    assert fresh.judge(None, None, None, timedelta(0), 100, T)["pct"] is None


async def test_inventory_after_a_fill_and_city_water_is_never_subtracted(admin, fill_rig):  # noqa: F811
    r = fill_rig
    w = (await now(admin))["fresh"]
    assert (w["gallons"], w["confidence"], w["last_fill"], w["days_left"], w["per_day"]) == (0, "low", None, None, None)
    await admin.post("/api/water/fill/start", json={"start_pct": 20})
    await r.run(6, 512)
    await admin.post("/api/water/fill/stop")
    w = (await now(admin))["fresh"]
    assert (w["gallons"], w["confidence"], w["since_kind"], w["last_fill"]["gallons"]) == (30, "high", "fill", 12)
    await r.run(5, 522)  # city water
    assert (await now(admin))["fresh"]["gallons"] == 30


async def test_days_left_from_earlier_use(admin, fill_rig):  # noqa: F811
    from rvcc.modules import compass
    from rvcc.modules.compass.models import CompassSample

    r = fill_rig
    reg = r.app.state.registry
    key = next(d for d in hist.tracked(compass.settings_from(reg)) if d.kind == "holding_tank" and d.tank_type == "fresh").key
    async with db.session() as s:
        for hours, v in ((-96, 66.0), (-72, 33.0), (-24, 0.0)):  # 2/3 to 1/3 in two days: 33% of 90 gallons
            s.add(CompassSample(device_key=key, at=r.now + timedelta(hours=hours), value=v, source="live"))
        await s.commit()
    w = (await now(admin))["fresh"]
    assert w["per_day"] == pytest.approx(14.85) and w["per_day_from_days"] == 2
    assert w["gallons"] == pytest.approx(29.7 - 14.85, abs=0.1) and w["days_left"] == 1.0 and w["confidence"] == "medium"
