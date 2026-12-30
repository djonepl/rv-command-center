"""Water analytics and export, from a history written to the database."""

import csv
import io
import uuid
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from rvcc.db import db
from rvcc.modules.atlas.models import FamilyMember
from rvcc.modules.water import analytics, report
from rvcc.modules.water.models import WaterDay, WaterFill, WaterHour, WaterIntake, WaterSession, WaterState

from .test_water import START, rig  # noqa: F401  (rig is a fixture)

CHI = ZoneInfo("America/Chicago")
TODAY = date(2026, 12, 29)  # a Tuesday, 14:00


def run(at, gallons, minutes=5, category=None, note="", **kw):
    """A session, its ledger entry, its hour and its day's gallons."""
    end = at + timedelta(minutes=minutes)
    x = WaterSession(id=uuid.uuid4(), started_at=at, ended_at=end, start_known=True, end_known=True, gallons=gallons, basis="counter",
                     peak_gpm=2.5, flow_seconds=minutes * 60, category=category, note=note, before_fill_gallons=0, before_fill_seconds=0, **kw)
    return x, WaterIntake(start_at=at, end_at=end, gallons=gallons, kind="session", precision="hour", session_id=x.id, counter_from=0, counter_to=1)


@pytest.fixture
async def history(admin, rig):  # noqa: F811
    """40 days: a 10 gallon shower every day at 8, 30 gallons into the tank every Sunday at 10. Two days with gaps."""
    async with db.session() as s:
        (await s.get(WaterState, 1)).tracking_since = datetime(2026, 11, 19, 18, 0, tzinfo=UTC)
        for i in range(1, 40):
            d = TODAY - timedelta(days=i)
            runs = [run(datetime(d.year, d.month, d.day, 8, 0, tzinfo=CHI), 10.0, category="shower" if i % 2 else None)]
            if d.weekday() == 6:
                f = WaterFill(id=uuid.uuid4(), status="done", source="manual", started_at=runs[0][0].started_at + timedelta(hours=2),
                              ended_at=runs[0][0].started_at + timedelta(hours=3), notices=[])
                s.add(f)
                await s.flush()
                runs.append(run(f.started_at, 30.0, 30, "fresh_fill", fill_id=f.id))
            gap = i in (3, 4)
            for x, entry in runs:
                s.add(x)
                await s.flush()
                s.add(entry)
                s.add(WaterHour(hour=x.started_at.astimezone(UTC), gallons=x.gallons, covered_seconds=3600))
            s.add(WaterHour(hour=datetime(d.year, d.month, d.day, 3, 0, tzinfo=CHI).astimezone(UTC), gallons=0, covered_seconds=0 if gap else 3600))
            s.add(WaterDay(day=d, timezone=CHI.key, gallons=sum(x.gallons for x, _ in runs), covered_seconds=40000 if gap else 86400))
        await s.commit()
    return rig


async def get(admin, **q):
    r = await admin.get("/api/water/analytics", params=q)
    assert r.status_code == 200, r.text
    return r.json()


async def test_heatmap_counts_only_hours_that_were_read(admin, history):
    h = {(c["weekday"], c["hour"]): c for c in (await get(admin, days=30))["heatmap"]}
    assert h[(0, 8)]["gallons"] == 10 and h[(0, 10)]["gallons"] == 0  # the fill is left out
    assert h[(1, 3)]["gallons"] == 0 and (1, 4) not in h  # read and nothing used; never read
    assert h[(6, 3)]["samples"] == 3 and h[(0, 3)]["samples"] == 4  # the gaps were a Saturday and a Friday
    h = {(c["weekday"], c["hour"]): c for c in (await get(admin, days=30, with_fills=True))["heatmap"]}
    assert h[(0, 10)]["gallons"] == 30


async def test_averages_leave_incomplete_days_out(admin, history):
    d = await get(admin, days=30)
    assert (d["avg_7d"], d["avg_30d"]) == ({"gallons": 10, "days": 5}, {"gallons": 10, "days": 28})
    assert d["per_day"]["left_out"] == 2 and d["highest_day"]["gallons"] == 10
    gap = next(p for p in d["daily"] if p["day"] == "2026-12-26")
    assert not gap["full"] and gap["gallons"] == 10 and gap["avg_7d"] == 10
    d = await get(admin, days=30, with_fills=True)
    assert d["highest_day"] == {"day": "2026-12-27", "gallons": 40}
    assert (await admin.get("/api/water/current")).json()["totals"]["avg_7d"] == {"gallons": 16, "days": 5}


def test_the_latest_of_equal_days_is_the_highest():
    """Whatever order the database returns the days in."""
    days = [(date(2026, 12, d), 40.0 + (1e-9 if d == 6 else 0)) for d in (6, 13, 20, 27)] + [(date(2026, 12, 28), 10.0)]
    for order in (days, days[::-1], days[2:] + days[:2]):
        assert report.highest(dict(order)) == (date(2026, 12, 27), 40.0)
    assert report.highest({}) is None


async def test_categories_sessions_and_per_person(admin, history):
    d = await get(admin, days=30)
    assert {c["category"]: c["gallons"] for c in d["categories"]} == {"shower": 150, "general": 140}
    assert d["sessions"] == {"count": 29, "avg_gallons": 10, "avg_seconds": 300} and d["per_person"] is None
    assert {c["category"] for c in (await get(admin, with_fills=True))["categories"]} == {"shower", "general", "fresh_fill"}
    async with db.session() as s:
        for n, role in enumerate(("adult", "adult", "child", "child", "pet")):
            s.add(FamilyMember(id=uuid.uuid4(), name=f"P{n}", spoken_name="", pronunciation="", role=role, relationship="", language="en",
                               preferences={}, position=n))
        await s.commit()
    d = await get(admin)
    assert (d["people"], d["people_from"], d["per_person"]) == (4, "family", 2.5)
    await admin.put("/api/modules/water/settings", json={"occupants": 5})
    assert (await get(admin))["per_person"] == 2


async def test_comparisons_stop_at_the_same_moment(admin, history):
    await history.run(5, 511)  # 11 gallons today, after 14:00
    c = {x["unit"]: x for x in (await get(admin))["compare"]}
    assert (c["day"]["current"], c["day"]["before_same"], c["day"]["before"]) == (11, 10, 10)
    assert (c["week"]["current"], c["week"]["before_same"], c["week"]["before"]) == (31, 30, 70)  # Sunday to Tuesday
    assert c["month"]["before"] is None and c["month"]["current"] == 291  # tracking began in the middle of November


def test_same_moment_in_a_shorter_month():
    now = datetime(2026, 3, 31, 12, 0, tzinfo=CHI)
    daily = {date(2026, 2, 1) + timedelta(days=i): 1.0 for i in range(59)}
    c = {x["unit"]: x for x in analytics._compare([], daily, now, CHI, date(2025, 1, 1), True)}
    assert (c["month"]["before_same"], c["month"]["before"], c["month"]["current"]) == (28, 28, 31)


async def test_export(admin, history):
    async with db.session() as s:
        x, entry = run(START - timedelta(hours=3), 0.8 / 3.785411784, 1, note="=HYPERLINK(1)")
        s.add(x)
        await s.flush()
        s.add(entry)
        await s.commit()
    r = await admin.get("/api/water/export/sessions.csv")
    assert r.headers["content-type"].startswith("text/csv") and "water-sessions-2026-11-19-to-2026-12-29.csv" in r.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert len(rows) == 46 and rows[-1]["liters"] == "0.8" and round(float(rows[-1]["gallons"]), 2) == 0.21
    assert rows[-1]["note"] == "'=HYPERLINK(1)" and rows[-1]["started"] == "2026-12-29T11:00:00-06:00"
    days = list(csv.DictReader(io.StringIO((await admin.get("/api/water/export/days.csv?start=2026-12-26&end=2026-12-27")).text)))
    assert [(d["day"], d["gallons"], d["direct_gallons"], d["tank_fill_gallons"], d["monitored_percent"]) for d in days] == [
        ("2026-12-26", "10.0", "10.0", "0.0", "46"), ("2026-12-27", "40.0", "10.0", "30.0", "100")]
    assert (await admin.get("/api/water/export/other.csv")).status_code == 422


async def test_nothing_recorded_yet(admin):
    assert (await admin.get("/api/water/analytics")).json() == {"tracking_since": None}
    assert len((await admin.get("/api/water/export/days.csv")).text.splitlines()) == 1
