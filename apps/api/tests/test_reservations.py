"""Reservations: nights and countdowns are computed in the campground's own time zone."""

from datetime import date, datetime, time, timedelta

from rvcc.modules.reservations.timing import timing

DEN = "America/Denver"
D = date(2027, 3, 10)


def at(s: str) -> datetime:
    return datetime.fromisoformat(s)


def test_phases_and_nights():
    dep = D + timedelta(days=3)
    t = timing(D, dep, DEN, time(14), time(11), at("2027-03-09T12:00:00-07:00"))
    assert (t.phase, t.nights, t.nights_remaining) == ("upcoming", 3, None)
    assert t.seconds_to_check_in == 26 * 3600

    t = timing(D, dep, DEN, time(14), time(11), at("2027-03-11T09:00:00-07:00"))
    assert (t.phase, t.nights_remaining, t.seconds_to_check_in) == ("current", 2, None)
    assert t.seconds_to_check_out == 2 * 24 * 3600 + 2 * 3600

    t = timing(D, dep, DEN, time(14), time(11), at("2027-03-13T10:59:00-07:00"))
    assert (t.phase, t.nights_remaining, t.seconds_to_check_out) == ("current", 0, 60)
    assert timing(D, dep, DEN, time(14), time(11), at("2027-03-13T11:00:00-07:00")).phase == "past"


def test_arrival_day_before_check_in_counts_down_to_check_in():
    t = timing(D, D + timedelta(days=1), DEN, time(14), time(11), at("2027-03-10T13:00:00-07:00"))
    assert t.phase == "current" and t.seconds_to_check_in == 3600


def test_countdown_uses_campground_time_zone_not_the_viewer():
    # Checkout 11:00 in Denver (18:00 UTC). The server or tablet may be on UTC or Chicago time.
    t = timing(D, D + timedelta(days=1), DEN, time(14), time(11), at("2027-03-11T16:30:00+00:00"))
    assert t.phase == "current" and t.seconds_to_check_out == 90 * 60
    same = timing(D, D + timedelta(days=1), DEN, time(14), time(11), at("2027-03-11T11:30:00-05:00"))
    assert same.seconds_to_check_out == t.seconds_to_check_out


def test_daylight_saving_change_during_stay():
    # Clocks go forward in Denver on 2027-03-14: 11:00 MST on the 13th to 11:00 MDT on the 15th is 47 hours.
    t = timing(date(2027, 3, 13), date(2027, 3, 15), DEN, time(14), time(11), at("2027-03-13T11:00:00-07:00"))
    assert t.nights == 2 and t.seconds_to_check_out == 47 * 3600


def test_default_times():
    t = timing(D, D + timedelta(days=1), DEN, None, None, at("2027-03-01T00:00:00+00:00"))
    assert (t.check_in_at.hour, t.check_out_at.hour) == (14, 11)


STAY = {"name": "Lakeside", "site": "A12", "arrival_date": "2027-03-10", "departure_date": "2027-03-13",
        "check_in_time": "14:00", "check_out_time": "11:00", "timezone": DEN, "hookups": ["50A", "water"]}


async def test_stay_crud(admin):
    r = await admin.post("/api/reservations", json=STAY)
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["nights"] == 3 and s["check_in_at"].startswith("2027-03-10T14:00:00-07:00")
    r = await admin.put(f"/api/reservations/{s['id']}", json={**STAY, "site": "B3"})
    assert r.json()["site"] == "B3"
    assert len((await admin.get("/api/reservations")).json()) == 1
    r = await admin.post(f"/api/reservations/{s['id']}/cancel")
    assert r.json()["cancelled_at"] is not None
    assert (await admin.get("/api/reservations")).json() == []
    assert (await admin.delete(f"/api/reservations/{s['id']}")).status_code == 204


async def test_stay_validation(admin):
    r = await admin.post("/api/reservations", json={**STAY, "timezone": "Mars/Olympus"})
    assert r.status_code == 422
    r = await admin.post("/api/reservations", json={**STAY, "departure_date": "2027-03-10"})
    assert r.status_code == 422


async def test_members_can_view_but_not_edit(admin, make_client):
    await admin.post("/api/users", json={"username": "kid", "display_name": "Kid", "password": "kid-pass-12", "role": "member"})
    kid = await make_client("kid", "kid-pass-12")
    assert (await kid.post("/api/reservations", json=STAY)).status_code == 403
    assert (await kid.get("/api/reservations/status")).status_code == 200


async def test_status_shows_current_and_next(admin):
    r = await admin.post("/api/reservations/demo")
    assert r.status_code == 201
    st = (await admin.get("/api/reservations/status")).json()
    assert st["current"]["name"].startswith("Demo") and st["current"]["phase"] == "current"
    assert st["next"]["phase"] == "upcoming"


async def test_status_estimates_distance_to_next_stay(admin):
    from rvcc.db import db
    from rvcc.modules.control_center import telemetry

    today = date.today()
    nxt = {"name": "Mountain View", "latitude": 39.634, "longitude": -105.317, "timezone": DEN,
           "arrival_date": (today + timedelta(days=5)).isoformat(), "departure_date": (today + timedelta(days=7)).isoformat()}
    assert (await admin.post("/api/reservations", json=nxt)).status_code == 201
    r = await admin.get("/api/reservations/status")
    assert r.json()["next"]["name"] == "Mountain View" and r.json()["next_distance"] is None  # no GPS position yet

    async with db.session() as session:  # the RV parked near Austin, TX
        await telemetry.write(session, "location", [telemetry.Reading(
            "location.fix", {"latitude": 30.392, "longitude": -97.907}, source="gpsd")], broadcast=False)
    d = (await admin.get("/api/reservations/status")).json()["next_distance"]
    assert d["basis"] == "straight_line" and 1220 < d["km"] < 1235 and d["position_status"] == "live"

    # A stay without coordinates gets no distance.
    nocoord = {**nxt, "name": "Sooner", "latitude": None, "longitude": None,
               "arrival_date": (today + timedelta(days=2)).isoformat(), "departure_date": (today + timedelta(days=3)).isoformat()}
    assert (await admin.post("/api/reservations", json=nocoord)).status_code == 201
    r = (await admin.get("/api/reservations/status")).json()
    assert r["next"]["name"] == "Sooner" and r["next_distance"] is None


def test_hookups_become_switches():
    from rvcc.modules.reservations.models import normalize_hookups

    assert normalize_hookups(["50A", "water", "sewer"]) == ["Power", "Water", "Sewer"]
    assert normalize_hookups(["Sewer", "30 amp"]) == ["Power", "Sewer"]
    assert normalize_hookups(["Full hookup"]) == ["Power", "Water", "Sewer"]
    assert normalize_hookups(["electric", "cable", ""]) == ["Power"]
    assert normalize_hookups([]) == []
