"""One name for a place in Trips and its reservation in Stays."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from rvcc.core.events import Event
from rvcc.db import db
from rvcc.modules import trips
from rvcc.modules.trips import names, tracker
from rvcc.modules.trips.models import TripStop

HOME = (30.0852, -97.8403)
MILE = 1 / 69.0  # one mile north, in degrees of latitude (roughly)
TODAY = datetime.now(UTC).date()
NOON = datetime.now(UTC).replace(hour=18, minute=0, second=0, microsecond=0)  # midday in Texas
RULES = {"track_min_km": 0.5, "stop_radius_km": 1.0, "stop_after_minutes": 120}


def day(n: int) -> str:
    return (TODAY + timedelta(days=n)).isoformat()


async def stay(c, name, start, end, at=None, **k):
    body = {"name": name, "arrival_date": day(start), "departure_date": day(end), "timezone": "America/Chicago", **k}
    if at:
        body |= {"latitude": at[0], "longitude": at[1]}
    r = await c.post("/api/reservations", json=body)
    assert r.status_code == 201, r.text
    await changed()
    return r.json()


async def changed():
    """What the event dispatcher does after a stay was saved."""
    async with db.session() as s:
        await trips._on_stay_changed(Event(id=uuid.uuid4(), type="reservation.updated", payload={}, created_at=NOON), s)
        await s.commit()


async def place(name, came, left=None, at=HOME, address=None, **k):
    async with db.session() as s:
        p = TripStop(name=name, latitude=at[0], longitude=at[1], arrived_at=NOON + timedelta(days=came),
                     departed_at=None if left is None else NOON + timedelta(days=left), source=k.pop("source", "auto"),
                     address={"label": name} if address is None else address, notes="", extra=k.pop("extra", {}), **k)
        s.add(p)
        await s.commit()
        return str(p.id)


async def named(pid) -> tuple:
    async with db.session() as s:
        p = next(x for x in (await s.execute(select(TripStop))).scalars() if str(x.id) == str(pid))
        return p.name, str(p.stay_id) if p.stay_id else None


def edit(pid_stop: dict, **k) -> dict:
    return {f: pid_stop[f] for f in ("name", "latitude", "longitude", "arrived_at", "departed_at", "notes")} | k


async def shown(c, pid) -> dict:
    return next(s for s in (await c.get("/api/trips/overview")).json()["stops"] if s["id"] == str(pid))


async def test_moving_day_takes_the_new_stay_not_the_one_just_left(admin):
    """What Luke saw: the stay that ended today has no map location, and gave its name to the next place."""
    await stay(admin, "Crestview RV", -5, 0)
    new = await stay(admin, "Lakeside RV Park", 0, 4, at=HOME)
    async with db.session() as s:
        for minutes in (0, 130):
            await tracker.record(s, tracker.Fix(*HOME, at=NOON + timedelta(minutes=minutes), place="Buda, TX"), **RULES)
        await s.commit()
        p = (await s.execute(select(TripStop))).scalar_one()
    assert (p.name, str(p.stay_id)) == ("Lakeside RV Park", new["id"])


async def test_moving_day_without_a_new_stay_keeps_the_gps_name(admin):
    await stay(admin, "Crestview RV", -5, 0)
    async with db.session() as s:
        for minutes in (0, 130):
            await tracker.record(s, tracker.Fix(*HOME, at=NOON + timedelta(minutes=minutes), place="Buda, TX"), **RULES)
        await s.commit()
        assert (await s.execute(select(TripStop))).scalar_one().name == "Buda, TX"


async def test_stay_added_or_renamed_later_names_the_place(admin):
    pid = await place("Buda, TX", -2)
    st = await stay(admin, "Lakeside", -2, 3, at=(HOME[0] + 0.9 * MILE, HOME[1]))
    assert await named(pid) == ("Lakeside", st["id"])
    body = {k: st[k] for k in ("name", "arrival_date", "departure_date", "timezone", "latitude", "longitude")}
    await admin.put(f"/api/reservations/{st['id']}", json=body | {"name": "Lakeside RV Park"})
    await changed()
    assert await named(pid) == ("Lakeside RV Park", st["id"])
    await admin.post(f"/api/reservations/{st['id']}/cancel")
    await changed()
    assert await named(pid) == ("Buda, TX", None)  # its own name comes back


async def test_more_than_a_mile_away_is_another_place(admin):
    pid = await place("Buda, TX", -2)
    await stay(admin, "Lakeside", -2, 3, at=(HOME[0] + 1.1 * MILE, HOME[1]))
    assert await named(pid) == ("Buda, TX", None)
    s = trips.TripSettings(stay_match_miles=2).model_dump()
    assert (await admin.put("/api/modules/trips/settings", json=s)).status_code == 200
    await changed()
    assert (await named(pid))[0] == "Lakeside"


async def test_wrong_name_corrected_by_hand_joins_the_right_stay(admin):
    old = await stay(admin, "Crestview RV", -5, 0)
    pid = await place("Lakeside", 0, stay_id=uuid.UUID(old["id"]))  # linked wrongly before, then retyped
    await changed()
    assert await named(pid) == ("Lakeside", None)
    new = await stay(admin, "Lakeside RV Park", 0, 4, at=HOME)
    assert await named(pid) == ("Lakeside RV Park", new["id"])


async def test_older_links_survive_the_update(admin):
    """before 0.49 a stay within 5 km gave its name. Good names in the log must not turn into town names."""
    st = await stay(admin, "Big Park", -30, -25, at=(HOME[0] + 2 * MILE, HOME[1]))
    pid = await place("Big Park", -30, -25, stay_id=uuid.UUID(st["id"]), address={"label": "Buda, TX"})
    await changed()
    assert await named(pid) == ("Big Park", st["id"])


async def test_stay_without_location_names_one_place_and_no_typed_name(admin):
    lunch = await place("Waco, TX", -3, -2.8, at=(31.5, -97.1))
    camp = await place("Buda, TX", -2.7)
    st = await stay(admin, "Lakeside", -3, 3)
    assert await named(camp) == ("Lakeside", st["id"]) and await named(lunch) == ("Waco, TX", None)
    async with db.session() as s:
        await s.execute(TripStop.__table__.delete())
        await s.commit()
    typed = await place("Grandma's driveway", -2, address={"label": "Buda, TX"})
    await changed()
    assert await named(typed) == ("Grandma's driveway", None)


async def test_renaming_the_place_renames_the_stay(admin):
    st = await stay(admin, "Lakeside", -2, 3, at=HOME)
    pid = await place("Buda, TX", -2)
    await changed()
    p = await shown(admin, pid)
    assert p["name"] == "Lakeside" and p["stay_id"] == st["id"]
    r = await admin.put(f"/api/trips/stops/{pid}", json=edit(p, name="Lakeside Resort"))
    assert r.json()["name"] == "Lakeside Resort" and r.json()["stay_id"] == st["id"]
    assert (await admin.get(f"/api/reservations/{st['id']}")).json()["name"] == "Lakeside Resort"
    # Moving the place far away in the same edit leaves the stay alone.
    r = await admin.put(f"/api/trips/stops/{pid}", json=edit(p, name="Elsewhere", latitude=35.0))
    assert r.json()["name"] == "Elsewhere" and r.json()["stay_id"] is None
    assert (await admin.get(f"/api/reservations/{st['id']}")).json()["name"] == "Lakeside Resort"


async def test_a_place_can_keep_its_own_name(admin):
    st = await stay(admin, "Lakeside", -2, 3, at=HOME)
    pid = await place("Buda, TX", -2)
    await changed()
    p = await shown(admin, pid)
    r = await admin.put(f"/api/trips/stops/{pid}", json=edit(p, name="Our spot", sync_stay=False))
    assert r.json()["separate_name"] and r.json()["name"] == "Our spot"
    await changed()
    assert await named(pid) == ("Our spot", None)
    assert (await admin.get(f"/api/reservations/{st['id']}")).json()["name"] == "Lakeside"
    r = await admin.put(f"/api/trips/stops/{pid}", json=edit(r.json(), sync_stay=True))
    assert r.json()["name"] == "Lakeside" and not r.json()["separate_name"]


async def test_extending_at_the_same_park_keeps_the_first_booking(admin):
    pid = await place("Buda, TX", -4)
    first = await stay(admin, "Lakeside", -4, 0, at=HOME)
    await stay(admin, "Lakeside again", 0, 5, at=HOME)
    assert await named(pid) == ("Lakeside", first["id"])


async def test_by_stay_tells_when_the_rv_really_arrived(admin):
    st = await stay(admin, "Lakeside", -2, 3, at=HOME)
    pid = await place("Buda, TX", -2)
    await changed()
    seen = (await admin.get("/api/trips/by-stay")).json()
    assert seen[st["id"]]["current"] and seen[st["id"]]["place_id"] == pid


async def test_sync_settles(admin):
    await stay(admin, "Lakeside", -2, 3, at=HOME)
    await place("Buda, TX", -2)
    async with db.session() as s:
        assert len(await names.sync(s)) == 1
        assert await names.sync(s) == []
