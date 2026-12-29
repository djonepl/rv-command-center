"""The water meter module against a mocked Home Assistant and a real database."""

from datetime import UTC, date, datetime, time, timedelta
from functools import partial

import httpx
import pytest
from sqlalchemy import func, select

from rvcc.adapters.homeassistant import HAClient
from rvcc.db import db
from rvcc.modules import homeassistant as ha
from rvcc.modules import water
from rvcc.modules.homeassistant import cache as ha_cache
from rvcc.modules.reservations.models import Stay
from rvcc.modules.trips.models import TripStop
from rvcc.modules.water.models import WaterDay, WaterEvent, WaterHour, WaterIntake, WaterSession, WaterState

from .test_homeassistant import FakeArgus, connect, st

P = water.PREFIX
# 14:00 in Chicago
START = datetime(2026, 12, 29, 20, 0, tzinfo=UTC)


class Rig:
    """The meter in Home Assistant, on a clock the test moves."""

    def __init__(self, app, fake, clock):
        self.app, self.fake, self.clock = app, fake, clock
        self.down_since = None
        self.tank = None  # the freshwater level, once a test sets one
        self.v = {"flow_velocity": (0, "L/min"), "water_once": (3.2, "gal"), "total_usage_after_reset": (500, "gal"),
                  "day_usage_after_reset": (12, "gal"), "battery": (88, "%"), "water_use_data": ("unknown", "gal"),
                  "day_water_usage": ("unknown", "gal")}

    @property
    def now(self):
        return self.clock["now"]

    async def read(self, seconds=30, *, down=False, reported=None, **values):
        """Move the clock, change readings (counter=, flow= in L/min, once=), let Home Assistant report them."""
        self.clock["now"] += timedelta(seconds=seconds)
        names = {"counter": "total_usage_after_reset", "flow": "flow_velocity", "once": "water_once", "battery": "battery"}
        for k, x in values.items():
            self.v[names[k]] = (x, self.v[names[k]][1])
        self.fake.states = [st(f"{P}_{k}", "unavailable" if down else x, u, reported=reported or self.now) for k, (x, u) in self.v.items()]
        self.down_since = (self.down_since or self.now) if down else None
        if down:
            for x in self.fake.states:
                x["last_changed"] = x["last_updated"] = self.down_since.isoformat()
        if self.tank is not None:
            self.fake.states.append(st("sensor.gd_compass_fresh_tank_level", self.tank, "%", reported=self.now))
        async with db.session() as session:
            await ha.refresh(session, {**self.app.state.registry.settings_for("homeassistant"),
                                       **await self.app.state.registry.full_settings(session, "homeassistant")},
                             self.app.state.registry)

    async def run(self, minutes, counter, lpm=7.570823568):
        """Water at 2 gal/min; the counter moves when it stops."""
        await self.read(30, flow=lpm)
        for _ in range(minutes * 2 - 1):
            await self.read(30)
        await self.read(30, flow=0)
        await self.read(3, counter=counter)
        for _ in range(5):
            await self.read(30)


@pytest.fixture
async def rig(app, admin, monkeypatch):
    fake, clock = FakeArgus([]), {"now": START}
    monkeypatch.setattr(ha, "HAClient", partial(HAClient, transport=httpx.MockTransport(fake.handler)))
    monkeypatch.setattr(ha_cache, "now", lambda: clock["now"])
    ha._backoff["until"] = 0.0
    await connect(admin)
    r = Rig(app, fake, clock)
    await r.read(0)
    await r.read(30)
    return r


async def now(admin):
    r = await admin.get("/api/water/current")
    assert r.status_code == 200, r.text
    return r.json()


async def rows(model):
    async with db.session() as session:
        return list((await session.execute(select(model))).scalars())


async def consistent():
    """Every gallon in the ledger is in the daily totals exactly once."""
    async with db.session() as session:
        ledger = await session.scalar(select(func.coalesce(func.sum(WaterIntake.gallons), 0)))
        days = await session.scalar(select(func.coalesce(func.sum(WaterDay.gallons + WaterDay.late_gallons), 0)))
        hours = await session.scalar(select(func.coalesce(func.sum(WaterHour.gallons), 0)))
        by_hour = await session.scalar(select(func.coalesce(func.sum(WaterIntake.gallons), 0)).where(WaterIntake.precision == "hour"))
    assert ledger == pytest.approx(days) and hours == pytest.approx(by_hour)
    return round(ledger, 3)


async def test_live_readings_are_converted_once(admin, rig):
    d = await now(admin)
    assert (d["status"], d["flow_gpm"], d["running"], d["battery_pct"]) == ("online", 0, False, 88)
    assert d["totals"]["lifetime"] == 0 and d["totals"]["today"]["gallons"] == 0  # 500 on the counter is not use
    assert d["totals"]["yesterday"]["gallons"] is None and d["totals"]["avg_7d"]["gallons"] is None
    await rig.read(30, flow=7.570823568)
    await rig.read(30, once=0.9)
    d = await now(admin)
    assert d["running"] and d["flow_gpm"] == 2.0
    assert (d["current"]["gallons"], d["current"]["basis"], d["estimated_gallons"]) == (0.9, "meter", 0.9)
    rig.v["flow_velocity"] = (2.5, "gal/min")  # Home Assistant set to show gallons
    await rig.read(5)
    assert (await now(admin))["flow_gpm"] == 2.5


async def test_session_totals_and_history(admin, rig):
    await rig.run(5, 510.2)
    d = await now(admin)
    assert d["current"] is None and d["estimated_gallons"] == 0
    s = d["last_session"]
    assert (s["gallons"], s["basis"], s["duration_seconds"], s["peak_gpm"]) == (10.2, "counter", 300, 2.0)
    t = d["totals"]
    assert t["today"]["gallons"] == t["month"] == t["year"] == t["lifetime"] == 10.2
    assert await consistent() == 10.2
    h = (await admin.get("/api/water/history?unit=hour&count=3")).json()
    assert [p["gallons"] for p in h["points"]] == [None, None, 10.2] and h["points"][0]["before_tracking"]
    assert h["records"]["longest"]["duration_seconds"] == 300 and h["records"]["sessions"] == 1
    for unit in ("day", "week", "month"):
        p = (await admin.get(f"/api/water/history?unit={unit}")).json()["points"]
        assert p[-1]["gallons"] == 10.2 and p[0]["gallons"] is None
    assert (await admin.get("/api/water/sessions?limit=5")).json()["sessions"][0]["id"] == s["id"]


async def test_unavailable_is_shown_and_never_zero(admin, rig):
    await rig.read(30, flow=7.57)
    for _ in range(3):
        await rig.read(30, down=True)
    d = await now(admin)
    assert (d["status"], d["flow_gpm"], d["running"], d["battery_pct"]) == ("unavailable", None, False, None)
    diag = (await admin.get("/api/water/diagnostics")).json()
    assert {e["problem"] for e in diag["entities"]} == {"unavailable"} and diag["counter"] == 500
    rig.v["total_usage_after_reset"] = ("unknown", "gal")
    await rig.read(30)
    assert await rows(WaterIntake) == [] and [x.kind for x in await rows(WaterEvent)] == ["started"]


async def test_outage_over_midnight_is_kept_apart(admin, rig):
    await rig.read(30)
    await rig.read(3600 * 9, down=True)
    await rig.read(3600 * 9, flow=0, counter=540)
    [i] = await rows(WaterIntake)
    assert (i.kind, i.precision, i.session_id) == ("recovered", "late", None)
    d = (await now(admin))["totals"]
    assert (d["today"]["gallons"], d["today"]["late_gallons"], d["lifetime"]) == (40, 40, 40)
    assert await rows(WaterSession) == [] and await consistent() == 40


async def test_restart_continues_and_replays_home_assistants_history(admin, rig):
    await rig.read(30)
    begin = rig.now

    def point(e, s, minutes):
        return {"entity_id": f"{P}_{e}", "state": str(s), "last_changed": (begin + timedelta(minutes=minutes)).isoformat()}

    rig.fake.history = [
        [point("flow_velocity", 0, 0), point("flow_velocity", 7.570823568, 10), point("flow_velocity", 0, 14)],
        [point("total_usage_after_reset", 500, 0), point("total_usage_after_reset", 508.1, 14.1)],
    ]
    await rig.read(1800, counter=508.1)  # RVCC was being redeployed for half an hour
    [s] = await rows(WaterSession)
    assert s.start_known and (s.started_at, s.ended_at) == (begin + timedelta(minutes=10), begin + timedelta(minutes=14))
    assert (round(s.gallons, 2), s.basis) == (8.1, "counter")
    [i] = await rows(WaterIntake)
    assert i.kind == "session" and i.precision == "hour"
    await rig.read(30)
    assert await consistent() == 8.1  # and not again
    [h] = await rows(WaterHour)
    assert h.covered_seconds == pytest.approx(1890)


async def test_home_assistant_out_of_reach_is_not_the_meter(admin, rig):
    rig.fake.status = 500
    with pytest.raises(Exception):  # noqa: B017  (the poll fails)
        await rig.read(30)
    d = await now(admin)
    assert d["status"] == "disconnected" and d["flow_gpm"] is None and d["totals"]["lifetime"] == 0


async def test_stuck_flow_is_not_shown_as_running(admin, rig):
    await rig.read(30, flow=7.57)
    said = rig.now
    await rig.read(150, reported=said)  # Home Assistant still holds the last value
    d = await now(admin)
    assert d["flow_stale"] and d["flow_gpm"] is None and not d["running"]
    assert d["current"]["in_contact"] is False


async def test_another_meter_starts_from_its_own_count(admin, rig):
    await rig.run(1, 502)
    rig.fake.states.append(st("sensor.new_meter_total", 90000, "L", reported=rig.now))
    r = await admin.put("/api/modules/water/settings", json={"total_entity": "sensor.new_meter_total"})
    assert r.status_code == 200, r.text
    base = rig.read

    async def read_new(value):
        rig.v = dict(rig.v)
        await base(30)
        async with db.session() as session:
            await ha_cache.apply_states(session, [st("sensor.new_meter_total", value, "L", reported=rig.now)], full=False)
            await session.commit()
            await water.process(session, rig.app.state.registry, rig.now + timedelta(seconds=1))

    await read_new(90000)
    await read_new(90037.85411784)
    assert await consistent() == 12.0  # 2 before, 10 gallons (in liters) after
    assert "meter_changed" in [x.kind for x in await rows(WaterEvent)]


@pytest.mark.parametrize("body", [{"battery_entity": f"{P}_water_once"}, {"timezone": "Mars/Olympus"}, {"settle_seconds": 10}])
async def test_settings_are_checked(admin, rig, body):
    assert (await admin.put("/api/modules/water/settings", json=body)).status_code == 422


async def test_days_follow_the_rvs_time_zone_and_averages_use_complete_days(admin, rig):
    await rig.run(1, 502)
    async with db.session() as session:
        for n, gal in ((1, 60.0), (2, 40.0), (3, 20.0)):
            session.add(WaterDay(day=date(2026, 12, 29) - timedelta(days=n), timezone="America/Chicago", gallons=gal,
                                 late_gallons=0, peak_gpm=1, covered_seconds=86400))
        (await session.get(WaterState, 1)).tracking_since = START - timedelta(days=4)
        await session.commit()
    t = (await now(admin))["totals"]
    assert t["yesterday"]["gallons"] == 60 and t["avg_7d"] == {"gallons": 40.0, "days": 3}
    assert t["month"] == 122
    # 05:50 UTC is still yesterday in Chicago
    rig.clock["now"] = datetime(2026, 12, 30, 5, 50, tzinfo=UTC)
    assert (await now(admin))["totals"]["today"]["day"] == "2026-12-29"
    rig.clock["now"] = datetime(2026, 12, 30, 6, 10, tzinfo=UTC)
    t = (await now(admin))["totals"]
    assert (t["today"]["day"], t["today"]["gallons"], t["yesterday"]["gallons"]) == ("2026-12-30", None, 2)


async def test_stay_counts_from_the_arrival(admin, rig):
    await rig.run(1, 502)
    arrived = rig.now
    async with db.session() as session:
        session.add(Stay(name="Lakeside", arrival_date=date(2026, 12, 29), departure_date=date(2027, 1, 2), timezone="America/Chicago",
                         check_in_time=time(13), hookups=["Water"], notes="", extra={}))
        await session.commit()
    s = (await now(admin))["stay"]
    assert (s["name"], s["basis"], s["gallons"], s["from_tracking"]) == ("Lakeside", "check_in", 2, True)
    async with db.session() as session:
        session.add(TripStop(name="Somewhere", latitude=30, longitude=-97, arrived_at=arrived, source="auto", address={}, notes="", extra={}))
        await session.commit()
    await rig.run(1, 505)
    s = (await now(admin))["stay"]
    assert (s["name"], s["basis"], s["gallons"], s["from_tracking"]) == ("Lakeside", "arrival", 3, False)


async def test_running_water_is_in_every_total_until_the_counter_has_it(admin, rig):
    await rig.run(5, 510)
    await rig.read(30, flow=7.570823568)
    for once in (1.0, 2.0):
        await rig.read(30, once=once)
    d = await now(admin)
    t = d["totals"]
    assert d["current"]["gallons"] == d["estimated_gallons"] == 2.0
    assert t["today"]["gallons"] == t["month"] == t["year"] == t["lifetime"] == 12.0
    assert t["today"]["estimated"] == t["estimated"]["month"] == t["estimated"]["lifetime"] == 2.0
    for unit in ("hour", "day", "month"):
        p = (await admin.get(f"/api/water/history?unit={unit}")).json()["points"][-1]
        assert (p["gallons"], p["estimated_gallons"]) == (10, 2.0)
    await rig.read(5, flow=0, once=2.1)
    assert (await now(admin))["totals"]["today"]["gallons"] == 12.1
    await rig.read(5, counter=512.1)
    d = await now(admin)
    assert (d["estimated_gallons"], d["totals"]["today"]["gallons"], d["totals"]["lifetime"]) == (0, 12.1, 12.1)
    s = d["last_session"]
    assert (s["gallons"], s["basis"], s["meter_gallons"], s["check"]) == (2.1, "counter", 2.1, "agrees")
    assert await consistent() == 12.1


async def test_800_ml_is_021_gallons(admin, rig):
    """The measured test: 800 mL through the meter, reported in liters."""
    rig.v["total_usage_after_reset"], rig.v["water_once"] = (1000.0, "L"), (0, "L")
    for _ in range(4):  # the lower number is accepted as the new count after a minute
        await rig.read(30)
    base = (await now(admin))["totals"]["lifetime"]
    await rig.read(30, flow=6.0)
    await rig.read(5, once=0.4)
    await rig.read(3, flow=0, once=0.8, counter=1000.8)
    d = await now(admin)
    s = d["last_session"]
    assert round(s["gallons"], 2) == 0.21 and s["gallons"] == 0.2113 and s["basis"] == "counter"
    assert round(d["totals"]["lifetime"] - base, 2) == 0.21
    assert (s["duration_seconds"], s["avg_gpm"], s["avg_note"]) == (8, 1.585, "approximate")
    [row] = await rows(WaterSession)
    assert row.gallons == pytest.approx(0.8 / 3.785411784)  # stored unrounded


async def test_sessions_can_be_given_a_category_and_a_note(admin, rig):
    await rig.run(1, 502)
    [s] = (await admin.get("/api/water/sessions")).json()["sessions"]
    assert (s["category"], s["classified"], s["note"]) == ("general", False, "")
    url = f"/api/water/sessions/{s['id']}"
    r = (await admin.patch(url, json={"category": "shower", "note": " Long one "})).json()
    assert (r["category"], r["classified"], r["note"], r["gallons"]) == ("shower", True, "Long one", 2)
    await rig.run(1, 504)  # counting goes on without touching it
    old = (await admin.get("/api/water/sessions")).json()["sessions"][1]
    assert (old["category"], old["note"]) == ("shower", "Long one")
    r = (await admin.patch(url, json={"category": None})).json()
    assert (r["category"], r["classified"], r["note"]) == ("general", False, "Long one")
    assert (await admin.patch(url, json={"category": "swimming"})).status_code == 422
    assert (await admin.patch("/api/water/sessions/00000000-0000-0000-0000-000000000000", json={"note": "x"})).status_code == 404


async def test_refresh_reads_home_assistant_now(admin, rig):
    rig.clock["now"] += timedelta(seconds=4)
    rig.fake.states = [st(f"{P}_{k}", 503 if k == "total_usage_after_reset" else x, u, reported=rig.now) for k, (x, u) in rig.v.items()]
    d = (await admin.post("/api/water/refresh")).json()
    assert d["totals"]["lifetime"] == 3 and {r.method for r in rig.fake.requests} == {"GET"}
    rig.fake.status = 500
    assert (await admin.post("/api/water/refresh")).status_code == 502


@pytest.mark.parametrize("gallons,seconds,peak,expected", [
    (2, 60, 2.2, (2.0, None)), (0.21, 8, 1.6, (1.575, "approximate")), (0.21, 0, 1.6, (None, "too_short")),
    (0.5, 5, 2.0, (None, "time_unsure")), (0, 60, 1, (None, "no_gallons"))])
def test_average_flow_or_the_reason_there_is_none(gallons, seconds, peak, expected):
    s = WaterSession(started_at=START, ended_at=START, gallons=gallons, flow_seconds=seconds, peak_gpm=peak)
    avg, why = water.report.average_flow(s)
    assert (avg and round(avg, 3), why) == expected


async def test_nothing_is_ever_sent_to_home_assistant(admin, rig):
    await rig.run(1, 502)
    assert {r.method for r in rig.fake.requests} == {"GET"}


async def test_needs_a_login(client):
    for path in ("current", "history", "sessions", "diagnostics"):
        assert (await client.get(f"/api/water/{path}")).status_code == 401
