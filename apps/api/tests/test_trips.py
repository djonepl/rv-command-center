"""Trips: places stayed are found from GPS fixes, linked to reservations, and drawn with routes."""

from datetime import UTC, datetime, timedelta

from rvcc.db import db
from rvcc.modules.control_center import telemetry
from rvcc.modules.trips import TripSettings, check, tracker

T0 = datetime(2027, 3, 10, 12, 0, tzinfo=UTC)
RULES = {"track_min_km": 0.5, "stop_radius_km": 1.0, "stop_after_minutes": 120}
HOME = (30.0852, -97.8403)


def fix(lat, lon, minutes, **k):
    return tracker.Fix(latitude=lat, longitude=lon, at=T0 + timedelta(minutes=minutes), **k)


async def feed(fixes):
    out = []
    async with db.session() as session:
        for f in fixes:
            out.append(await tracker.record(session, f, **RULES))
            await session.commit()
    return out


def drive(start, end, minutes0, steps=10, every=6):
    """Fixes along a straight drive, one every `every` minutes."""
    return [fix(start[0] + (end[0] - start[0]) * i / steps, start[1] + (end[1] - start[1]) * i / steps,
                minutes0 + i * every, moving=True, speed_kph=90) for i in range(1, steps + 1)]


async def test_parking_long_enough_makes_a_stop_from_when_the_rv_stopped():
    changes = await feed([fix(*HOME, 0, place="Buda, TX"), fix(*HOME, 60, place="Buda, TX")])
    assert changes == [["track"], []]  # parked an hour: not a stop yet
    changes = await feed([fix(HOME[0] + 0.0001, HOME[1], 121, place="Buda, TX")])  # GPS jitter
    assert changes == [["arrived"]]
    async with db.session() as session:
        stops = (await session.execute(tracker.select(tracker.TripStop))).scalars().all()
    assert len(stops) == 1 and stops[0].name == "Buda, TX" and stops[0].arrived_at == T0 and stops[0].departed_at is None


async def test_driving_away_ends_the_stop_and_a_new_place_starts_after_parking():
    await feed([fix(*HOME, 0), fix(*HOME, 130)])
    away = (30.5, -98.2)
    legs = drive(HOME, away, 200)
    changes = await feed(legs)
    assert "departed" in changes[0] and all("arrived" not in c for c in changes)
    await feed([fix(*away, 300, place="Marble Falls, TX"), fix(*away, 500, place="Marble Falls, TX")])
    async with db.session() as session:
        stops = (await session.execute(tracker.select(tracker.TripStop).order_by(tracker.TripStop.arrived_at))).scalars().all()
        points = (await session.execute(tracker.select(tracker.TrackPoint))).scalars().all()
    assert [s.name for s in stops] == ["30.0852, -97.8403", "Marble Falls, TX"]
    assert stops[0].departed_at == T0 + timedelta(minutes=206)
    assert stops[1].arrived_at == T0 + timedelta(minutes=260)  # the last moving fix, not when the rule fired
    assert len(points) == 11  # home + one per drive step; none while parked


async def test_unnamed_stop_takes_the_place_name_once_it_is_known():
    await feed([fix(*HOME, 0), fix(*HOME, 130)])
    assert await feed([fix(*HOME, 140, place="Buda, TX", address={"label": "Buda, TX"})]) == [["renamed"]]


async def test_coming_back_soon_reopens_the_same_stop():
    await feed([fix(*HOME, 0), fix(*HOME, 130), fix(HOME[0] + 0.03, HOME[1], 140, moving=True)])  # ~3 km away
    changes = await feed([fix(*HOME, 160), fix(*HOME, 300)])
    assert changes[-1] == ["returned"]
    async with db.session() as session:
        stops = (await session.execute(tracker.select(tracker.TripStop))).scalars().all()
    assert len(stops) == 1 and stops[0].departed_at is None


async def test_late_old_fix_is_ignored():
    await feed([fix(*HOME, 100)])
    assert await feed([fix(30.6, -98.0, 50)]) == [[]]


async def test_stop_takes_the_reservation_name(admin):
    stay = {"name": "Lakeside RV Park", "arrival_date": "2027-03-10", "departure_date": "2027-03-13",
            "timezone": "America/Chicago", "latitude": HOME[0] + 0.01, "longitude": HOME[1]}
    r = await admin.post("/api/reservations", json=stay)
    assert r.status_code == 201, r.text
    await feed([fix(*HOME, 0, place="Buda, TX"), fix(*HOME, 130, place="Buda, TX")])
    ov = (await admin.get("/api/trips/overview")).json()
    assert ov["stops"][0]["name"] == "Lakeside RV Park" and ov["stops"][0]["stay_id"] == r.json()["id"]
    assert ov["planned"] == []  # it is the current stop, not a planned one


async def test_stay_coordinates_must_come_in_pairs(admin):
    stay = {"name": "X", "arrival_date": "2027-03-10", "departure_date": "2027-03-13", "timezone": "America/Chicago",
            "latitude": 30.0}
    assert (await admin.post("/api/reservations", json=stay)).status_code == 422


async def test_job_uses_only_live_gps(admin):
    s = TripSettings()
    async with db.session() as session:
        await telemetry.write(session, "location", [telemetry.Reading(
            "location.fix", {"latitude": 39.5, "longitude": -98.35}, source="simulated")], broadcast=False)
        assert await check(session, s) == []  # demo data never becomes trip history
        await telemetry.write(session, "location", [telemetry.Reading(
            "location.fix", {"latitude": 30.0852, "longitude": -97.8403, "place": "Buda, TX"}, source="gpsd")],
            broadcast=False)
        assert await check(session, s) == ["track"]


async def test_overview_routes_planned_stays_and_manual_places(admin):
    r = await admin.post("/api/trips/stops", json={"name": "Old trip", "latitude": 35.0, "longitude": -106.0,
                                                    "arrived_at": "2026-06-01T18:00:00Z", "departed_at": "2026-06-04T16:00:00Z"})
    assert r.status_code == 201, r.text
    assert r.json()["nights"] == 3 and r.json()["source"] == "manual"
    bad = await admin.post("/api/trips/stops", json={"name": "x", "latitude": 1, "longitude": 1,
                                                      "arrived_at": "2026-06-04T18:00:00Z", "departed_at": "2026-06-01T16:00:00Z"})
    assert bad.status_code == 422
    await admin.post("/api/trips/demo")
    await admin.post("/api/reservations/demo")  # demo stays have coordinates; the upcoming one is planned
    ov = (await admin.get("/api/trips/overview")).json()
    assert ov["map"]["tile_url"].startswith("https://tile.openstreetmap.org/")
    assert len(ov["stops"]) == 5 and ov["totals"]["stops"] == 5
    driven = [leg for leg in ov["legs"] if leg["kind"] != "planned"]
    assert len(driven) == 4 and all(leg["kind"] == "straight" for leg in driven)
    assert ov["totals"]["distance_km"] > 1000
    assert {p["name"] for p in ov["planned"]} == {"Demo: Lakeside RV Park", "Demo: Mountain View Campground"}
    assert [leg["kind"] for leg in ov["legs"]].count("planned") == 2  # last place -> current stay -> next stay

    assert len((await admin.get("/api/trips/overview?days=30")).json()["stops"]) == 3
    assert (await admin.delete("/api/trips/demo")).status_code == 204
    assert len((await admin.get("/api/trips/overview")).json()["stops"]) == 1
    sid = r.json()["id"]
    body = {"name": "Renamed", "latitude": 35.0, "longitude": -106.0, "arrived_at": "2026-06-01T18:00:00Z",
            "departed_at": "2026-06-04T16:00:00Z", "notes": "great views"}
    assert (await admin.put(f"/api/trips/stops/{sid}", json=body)).json()["name"] == "Renamed"
    assert (await admin.delete(f"/api/trips/stops/{sid}")).status_code == 204


async def test_track_points_draw_the_route(admin):
    await feed([fix(*HOME, 0), fix(*HOME, 130)])
    away = (30.5, -98.2)
    await feed(drive(HOME, away, 200) + [fix(*away, 300), fix(*away, 500)])
    ov = (await admin.get("/api/trips/overview")).json()
    leg = next(leg for leg in ov["legs"] if leg["kind"] != "planned")
    assert leg["kind"] == "track" and len(leg["points"]) > 5 and leg["hours"] is not None
    await admin.put("/api/modules/trips/settings", json={**TripSettings().model_dump(), "route_lines": "straight"})
    leg = (await admin.get("/api/trips/overview")).json()["legs"][0]
    assert leg["kind"] == "straight" and len(leg["points"]) == 2


async def test_settings_are_checked(admin):
    r = await admin.put("/api/modules/trips/settings", json={**TripSettings().model_dump(), "track_min_km": 5, "stop_radius_km": 1})
    assert r.status_code == 422
    r = await admin.put("/api/modules/trips/settings", json={**TripSettings().model_dump(), "tile_url": "https://x/tiles.png"})
    assert r.status_code == 422


async def test_members_can_view_but_not_edit(admin, make_client):
    await admin.post("/api/users", json={"username": "kid", "display_name": "Kid", "password": "kid-pass-12", "role": "member"})
    kid = await make_client("kid", "kid-pass-12")
    assert (await kid.get("/api/trips/overview")).status_code == 200
    assert (await kid.post("/api/trips/stops", json={"name": "x", "latitude": 1, "longitude": 1,
                                                     "arrived_at": "2026-06-01T18:00:00Z"})).status_code == 403


async def test_address_search(admin, monkeypatch):
    from rvcc.adapters import AdapterError, geocode

    answer = [{"lat": "30.39", "lon": "-97.90", "name": "Lakeside", "display_name": "Lakeside, Austin, TX"}, {"bad": 1}]
    assert geocode.results_from_search(answer) == [
        {"name": "Lakeside", "label": "Lakeside, Austin, TX", "latitude": 30.39, "longitude": -97.9, "approximate": None}]

    async def fake(q, **k):
        return geocode.results_from_search(answer)

    monkeypatch.setattr(geocode, "search", fake)
    r = await admin.get("/api/location/search", params={"q": "Lakeside Austin"})
    assert r.status_code == 200 and r.json()[0]["latitude"] == 30.39

    async def down(q, **k):
        raise AdapterError("Address search (Nominatim) not reachable.")

    monkeypatch.setattr(geocode, "search", down)
    r = await admin.get("/api/location/search", params={"q": "Lakeside Austin"})
    assert r.status_code == 502 and r.json()["detail"]["code"] == "lookup_failed"


async def test_address_search_falls_back_to_simpler_forms():
    """An exact address that OpenStreetMap lacks the house number for still lands on the street."""
    import httpx

    from rvcc.adapters import geocode

    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        seen.append(params)
        if params.get("street") == "Holmes Rd" and params.get("state") == "Texas":
            return httpx.Response(200, json=[{"lat": "29.68", "lon": "-95.43", "display_name": "Holmes Road, Houston, Texas"}])
        return httpx.Response(200, json=[])

    r = await geocode.search("815 Holmes Rd Site 12, Houston, TX 77045", transport=httpx.MockTransport(handler), pause=0)
    assert r[0]["latitude"] == 29.68 and r[0]["approximate"] == "street"
    assert seen[0]["q"] == "815 Holmes Rd Site 12, Houston, TX 77045"  # as typed first
    assert seen[1]["q"] == "815 Holmes Rd, Houston, TX 77045"  # then without the site number
    assert seen[2]["street"] == "815 Holmes Rd" and seen[2]["postalcode"] == "77045" and seen[2]["countrycodes"] == "us"

    # A place name that is found right away makes one request only.
    seen.clear()
    hit = lambda req: (seen.append(dict(req.url.params)), httpx.Response(200, json=[{"lat": "30.26", "lon": "-87.64", "display_name": "Gulf State Park"}]))[1]
    r = await geocode.search("Gulf State Park Campground", transport=httpx.MockTransport(hit), pause=0)
    assert len(seen) == 1 and r[0]["approximate"] is None


def test_address_parts():
    from rvcc.adapters.geocode import address_parts

    a = address_parts("4510, Peacock Pass, Bay Lake, Orange County, Florida, 32836")
    assert (a["number"], a["street"], a["city"], a["state"], a["postalcode"]) == ("4510", "Peacock Pass", "Bay Lake", "Florida", "32836")
    a = address_parts("Medical Center RV Park, 815 Holmes Rd, Houston TX")
    assert (a["name"], a["street"], a["city"], a["state"]) == ("Medical Center RV Park", "Holmes Rd", "Houston", "Texas")
