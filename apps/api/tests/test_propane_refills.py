"""Spare propane tanks without a sensor, and the refill log with prices."""

import uuid
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from rvcc.db import db
from rvcc.modules import propane
from rvcc.modules.email_reports import data
from rvcc.modules.propane import calc
from rvcc.modules.propane.models import PropaneRefill, PropaneSample

from .test_homeassistant import argus, connect, poll  # noqa: F401 - argus is a fixture

SPARE = "spare-20lb"
TODAY = datetime.now(UTC).date()


@pytest.fixture
async def on(admin):
    propane._estimate_cache.clear()
    for m in ("homeassistant", "propane"):
        assert (await admin.post(f"/api/modules/{m}/enable")).status_code == 200
    return admin


async def log(c, **body):
    return await c.post("/api/propane/refills", json={"tank_key": SPARE, "filled_on": TODAY.isoformat(), **body})


async def spare(c):
    return (await c.get("/api/propane/current")).json()["spares"][0]


async def test_spare_never_counts_as_a_measured_tank(on, app, argus):  # noqa: F811
    await connect(on)
    await poll(app)
    cur = (await on.get("/api/propane/current")).json()
    assert [t["key"] for t in cur["tanks"]] == ["drv", "psg"]
    assert cur["combined"]["capacity_lb"] == 60 and cur["combined"]["complete"]
    assert cur["spares"] == [{"key": SPARE, "location": "Spare", "name": "Spare 20 lb Tank", "capacity_lb": 20,
                              "state": None, "since": None, "last_refill": None}]
    assert (await on.put(f"/api/propane/spares/{SPARE}", json={"state": "empty"})).status_code == 204
    async with db.session() as s:
        assert await propane.alert_conditions(s, app.state.registry) == []


async def test_refill_fills_the_spare_unless_it_changed_later(on):
    assert (await log(on, gallons=4.6, cost="18.40", place="Tractor Supply")).status_code == 201
    s = await spare(on)
    assert (s["state"], s["since"], s["last_refill"]) == ("full", TODAY.isoformat(), TODAY.isoformat())
    await on.put(f"/api/propane/spares/{SPARE}", json={"state": "partial", "on": TODAY.isoformat()})
    # An older refill entered afterwards does not say anything about the tank now.
    assert (await log(on, filled_on=(TODAY - timedelta(days=40)).isoformat())).status_code == 201
    assert (await spare(on))["state"] == "partial"
    assert (await on.put("/api/propane/spares/nope", json={"state": "full"})).status_code == 404
    assert (await on.put(f"/api/propane/spares/{SPARE}", json={"state": "half"})).status_code == 422


async def test_refill_log_edit_and_delete(on):
    rid = (await log(on, tank_key="drv", gallons=7, cost="26.25", notes="Cash")).json()["id"]
    out = (await on.get("/api/propane/refills")).json()
    r = out["refills"][0]
    assert (r["tank"], r["location"], r["cost"], r["per_gallon"]) == ("DRV Side Tank", "DRV", 26.25, 3.75)
    assert out["year"] == {"year": TODAY.year, "count": 1, "cost": 26.25, "gallons": 7.0, "per_gallon": 3.75}
    body = {"tank_key": "drv", "filled_on": TODAY.isoformat(), "cost": "20"}
    assert (await on.put(f"/api/propane/refills/{rid}", json=body)).status_code == 204
    r = (await on.get("/api/propane/refills")).json()["refills"][0]
    assert (r["gallons"], r["cost"], r["per_gallon"]) == (None, 20.0, None)
    assert (await on.delete(f"/api/propane/refills/{rid}")).status_code == 204
    out = (await on.get("/api/propane/refills")).json()
    assert out["refills"] == [] and out["year"]["cost"] is None  # nothing logged is not $0
    assert (await on.delete(f"/api/propane/refills/{rid}")).status_code == 404


async def test_refill_validation(on):
    assert (await log(on, tank_key="nope")).status_code == 404
    for bad in ({"cost": "-1"}, {"cost": "1.234"}, {"gallons": 0}, {"filled_on": (TODAY + timedelta(days=3)).isoformat()}):
        assert (await log(on, **bad)).status_code == 422, bad


async def test_entry_outlives_its_tank(on):
    rid = (await log(on, cost="10")).json()["id"]
    assert (await on.put("/api/modules/propane/settings", json={"spares": []})).status_code == 200
    r = (await on.get("/api/propane/refills")).json()["refills"][0]
    assert r["tank"] == "Spare 20 lb Tank"
    body = {"tank_key": SPARE, "filled_on": TODAY.isoformat(), "cost": "12"}
    assert (await on.put(f"/api/propane/refills/{rid}", json=body)).status_code == 204
    assert (await log(on)).status_code == 404


async def test_spare_and_tank_cannot_share_an_id(on):
    r = await on.put("/api/modules/propane/settings", json={"spares": [{"key": "drv", "location": "S", "name": "S"}]})
    assert r.status_code == 422


async def test_sensor_refill_is_offered_until_logged(on):
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    async with db.session() as s:
        for h in range(96):
            s.add(PropaneSample(tank_key="drv", at=now - timedelta(hours=96 - h), percent=10 if h < 48 else 95, lb=0))
        await s.commit()
    propane._estimate_cache.clear()
    seen = (await on.get("/api/propane/refills")).json()["unlogged"]
    assert [(u["tank_key"], u["from_pct"], u["to_pct"], u["gallons"]) for u in seen] == [("drv", 10, 95, 6.0)]
    await log(on, tank_key="drv", filled_on=seen[0]["on"], cost="22")
    assert (await on.get("/api/propane/refills")).json()["unlogged"] == []


def test_unlogged_ignores_an_empty_tanks_jumps_and_repeats():
    def rise(day, to, tank="drv"):
        return {"tank_key": tank, "on": date(2026, 12, day), "from_pct": 0, "to_pct": to}

    seen = [rise(1, 20), rise(10, 90), rise(11, 95), rise(20, 90), rise(20, 90, "psg")]
    out = calc.unlogged(seen, [("drv", date(2026, 12, 21))])
    assert [(o["tank_key"], o["on"].day) for o in out] == [("psg", 20), ("drv", 11)]


def test_price_per_gallon_only_uses_refills_with_both():
    assert calc.cost_summary([(20, 5), (15, None), (None, 5)]) == {"cost": 35.0, "gallons": 10.0, "per_gallon": 4.0}


async def test_weekly_email_lists_what_refills_cost(on, app):
    tz = ZoneInfo("America/New_York")
    start = datetime(2026, 12, 14, tzinfo=tz)
    async with db.session() as s:
        s.add(PropaneRefill(id=uuid.uuid4(), tank_key=SPARE, tank_name="Spare 20 lb Tank", filled_on=date(2026, 12, 16),
                            gallons=4.6, cost=18.4, place="Tractor Supply"))
        s.add(PropaneRefill(id=uuid.uuid4(), tank_key=SPARE, tank_name="Spare 20 lb Tank", filled_on=date(2026, 12, 21), cost=99))
        await s.commit()
    r = await data.weekly(app.state.registry, start, start + timedelta(days=7), tz, start + timedelta(days=7))
    p = next(s for s in r.sections if s.title == "Propane")
    assert p.rows == [("Spent on refills", "$18.40")] and p.highlight is None
    assert p.items == ["Spare 20 lb Tank refilled Wed, Dec 16, 4.6 gal, $18.40, Tractor Supply"]
