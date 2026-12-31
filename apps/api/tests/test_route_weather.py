"""The weather along the drive on a travel day, with faked route, forecast and alert services."""

import math
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from rvcc.adapters import AdapterError, geocode, routing
from rvcc.adapters import weather as wx
from rvcc.adapters.routing import route as real_route
from rvcc.adapters.weather import along as real_along
from rvcc.db import db
from rvcc.modules import notifications as nt
from rvcc.modules.control_center import telemetry
from rvcc.modules.notifications.models import Item
from rvcc.modules.trips import TripSettings, route_weather
from rvcc.modules.trips.models import TripStop

DAY = date(2027, 3, 10)
NOW = datetime(2027, 3, 10, 14, 0, tzinfo=UTC)  # 8 AM in Texas
A, B = (30.0, -98.0), (30.0, -102.0)  # due west, about 385 km
S = TripSettings()
CALM = {"temperature_c": 15.0, "wind_kph": 10.0, "gust_kph": 15.0, "wind_from": 270, "rain_mm": 0.0, "rain_pct": 0, "snow_cm": 0.0,
        "visibility_m": 20000.0, "code": 1, "condition": "Mostly clear", "thunder": False}


def encode(points):
    out, last = "", [0, 0]
    for p in points:
        for k in (0, 1):
            v = round(p[k] * 1e6)
            d, last[k] = v - last[k], v
            d = ~(d << 1) if d < 0 else d << 1
            while d >= 0x20:
                out += chr((0x20 | (d & 0x1F)) + 63)
                d >>= 5
            out += chr(d + 63)
    return out


class World:
    """What the internet answers, and what it was asked."""

    def __init__(self):
        self.routes, self.names, self.weather, self.alerts, self.truck_ok, self.down = [], [], lambda lat, lon, end: {}, lambda lat, lon: [], True, False

    async def route(self, start, end, length, *, base_url, vehicle=None, top_speed_kph=None, **k):
        self.routes.append((start, vehicle))
        if self.down:
            raise AdapterError("Route server not reachable")
        if vehicle is not None and not self.truck_ok:
            raise routing.NoRoute("No route found")
        line = [(start[0] + (end[0] - start[0]) * i / 100, start[1] + (end[1] - start[1]) * i / 100) for i in range(101)]
        km = length(start, end)
        return routing.Route(line, [km / 90 * 3600 * i / 100 for i in range(101)], km)

    async def along(self, places, *, base_url, days, **k):
        first = int(NOW.timestamp()) // 86400 * 86400
        return [{"timezone": "America/Denver" if lon < -101.5 else "America/Chicago",
                 "hours": {t: CALM | self.weather(lat, lon, datetime.fromtimestamp(t, UTC)) for t in range(first, first + days * 86400, 3600)}}
                for lat, lon in places]

    async def nws(self, lat, lon, **k):
        return self.alerts(lat, lon)

    async def reverse(self, lat, lon, **k):
        self.names.append((lat, lon))
        return {"label": f"Town {round(-lon, 1)}"}


@pytest.fixture
def world(monkeypatch):
    w = World()
    monkeypatch.setattr(routing, "route", w.route)
    monkeypatch.setattr(wx, "along", w.along)
    monkeypatch.setattr(wx, "alerts", w.nws)
    monkeypatch.setattr(geocode, "reverse", w.reverse)
    return w


async def at(pos, now=NOW, moving=False):
    async with db.session() as session:
        await telemetry.write(session, "location", [telemetry.Reading("location.fix", {
            "latitude": pos[0], "longitude": pos[1], "moving": moving, "timezone": "America/Chicago"}, source="gpsd", observed_at=now, freshness_seconds=10**9)])


async def stay(admin, name, pos, arrive, leave, **k):
    r = await admin.post("/api/reservations", json={"name": name, "latitude": pos and pos[0], "longitude": pos and pos[1], "arrival_date": arrive.isoformat(),
                                                    "departure_date": leave.isoformat(), "timezone": "America/Chicago", **k})
    assert r.status_code == 201, r.text
    return r.json()["id"]


@pytest.fixture
async def trip(admin):
    await admin.put("/api/modules/weather/settings", json={"provider": "open_meteo"})
    await at(A)
    await stay(admin, "Old Camp", A, DAY - timedelta(days=5), DAY, check_out_time="11:00")
    return await stay(admin, "West Camp", B, DAY, DAY + timedelta(days=3))


async def run(app, now=NOW, s=S):
    async with db.session() as session:
        await route_weather.step(session, app.state.registry, s, now)
        await session.commit()
        return await route_weather.view(session, app.state.registry, s, now)


async def items():
    async with db.session() as session:
        return list((await session.execute(select(Item).where(Item.module == "trips").order_by(Item.created_at))).scalars())


# ---- adapters ---------------------------------------------------------------------------------------------------------
def flat(a, b):
    return math.dist(a, b)


async def test_route_request_and_answer():
    line = [(30.0, -98.0), (30.0, -98.1), (30.0, -98.4), (30.5, -98.4)]
    asked = {}

    def handler(req: httpx.Request):
        import json

        asked.update(json.loads(req.content), ua=req.headers["user-agent"], path=req.url.path)
        return httpx.Response(200, json={"trip": {"status": 0, "summary": {"length": 95.5, "time": 500}, "legs": [{"shape": encode(line), "maneuvers": [
            {"begin_shape_index": 0, "end_shape_index": 2, "time": 400}, {"begin_shape_index": 2, "end_shape_index": 3, "time": 100},
            {"begin_shape_index": 3, "end_shape_index": 3, "time": 0}]}]}})

    r = await real_route(line[0], line[-1], flat, vehicle={"height": 4.09}, top_speed_kph=104.6, transport=httpx.MockTransport(handler))
    assert [tuple(round(x, 6) for x in p) for p in r.line] == line
    assert [round(x) for x in r.seconds] == [0, 100, 400, 500] and r.distance_km == 95.5
    assert asked["costing"] == "truck" and asked["costing_options"] == {"truck": {"height": 4.09, "top_speed": 105}} and asked["path"] == "/route"
    assert "@" not in asked["ua"]
    no = httpx.MockTransport(lambda req: httpx.Response(400, json={"error": "No path could be found for input"}))
    with pytest.raises(routing.NoRoute, match="No path"):
        await real_route(line[0], line[-1], flat, transport=no)
    for bad in (httpx.Response(200, json={"trip": {}}), httpx.Response(200, text="<html>"), httpx.Response(503)):
        with pytest.raises(AdapterError):
            await real_route(line[0], line[-1], flat, transport=httpx.MockTransport(lambda req, bad=bad: bad))


async def test_forecast_for_several_places():
    hour = {"time": [3600, 7200], "temperature_2m": [1, None], "wind_gusts_10m": [50, None], "weather_code": [95, None]}

    def handler(req):
        assert req.url.params["latitude"] == "30.0000,31.0000" and req.url.params["timeformat"] == "unixtime"
        return httpx.Response(200, json=[{"timezone": "America/Chicago", "hourly": hour}] * 2)

    out = await real_along([(30, -98), (31, -98)], transport=httpx.MockTransport(handler))
    assert out[0]["hours"][3600]["gust_kph"] == 50 and out[0]["hours"][3600]["thunder"] and 7200 not in out[1]["hours"]
    with pytest.raises(AdapterError):
        wx.from_along([{"hourly": hour}], 2)


# ---- the report ---------------------------------------------------------------------------------------------------------
async def test_travel_day_report(app, admin, world, trip):
    # Strong wind from the south in the middle, only while the RV passes there.
    world.weather = lambda lat, lon, end: {"gust_kph": 70.0, "wind_from": 180} if -100.6 < lon < -99.6 and 18 <= end.hour <= 20 else {}
    world.alerts = lambda lat, lon: [
        {"id": "w", "event": "Wind Advisory", "severity": "warning", "headline": "Windy", "instruction": None, "starts": None, "expires": "2027-03-11T00:00:00+00:00"},
        {"id": "o", "event": "Flood Watch", "severity": "warning", "headline": "", "instruction": None, "starts": "2027-03-12T00:00:00+00:00", "expires": None},
    ] if lon < -101 else []
    v = await run(app)
    r = v["report"]
    assert v["state"] == "ready" and v["trip"]["travel_day"] and r["name"] == "West Camp" and r["basis"] == "check_out" and r["for_rv"]
    assert datetime.fromisoformat(r["leave"]) == datetime(2027, 3, 10, 17, 0, tzinfo=UTC)  # 11 AM in Texas
    # 385 km at 90 km/h is 4 h 17, plus two breaks.
    assert abs((datetime.fromisoformat(r["arrive"]) - datetime.fromisoformat(r["leave"])).total_seconds() - (r["drive_seconds"] + 1800)) < 2
    assert "Leaving at 11:00 AM, arriving around" in r["summary"] and "239 miles" in r["summary"]
    assert r["points"][0]["km"] == 0 and r["points"][-1]["name"] == "West Camp" and len(r["points"]) == 11
    wind = next(h for h in r["hazards"] if h["kind"] == "wind")
    assert wind["level"] == 2 and wind["text"].startswith("Gusts up to 43 mph, from the side between Town 99.")
    alert = [h for h in r["hazards"] if h["kind"] == "alert"]
    assert len(alert) == 1 and alert[0]["text"].startswith("Wind Advisory between Town 101") and r["level"] == 2  # the later one doesn't apply
    assert all(p["wind_side"] in ("side", "front") for p in r["points"])
    [(start, size)] = world.routes
    assert start == A and size["height"] == 4.09 and "length" not in size and "weight" not in size  # nothing is made up about the truck
    # The map draws the road instead of a straight line.
    legs = (await admin.get("/api/trips/overview")).json()["legs"]
    assert len(legs[-1]["points"]) > 50


async def test_the_day_before_only_on_request(app, admin, world, trip):
    before = NOW - timedelta(days=1)
    v = await run(app, before)
    assert v["state"] == "ask" and not v["trip"]["travel_day"] and v["trip"]["on"] == "2027-03-10" and world.routes == []
    async with db.session() as session:
        assert await route_weather.refresh(session, app.state.registry, S, before) is None
    v = await run(app, before)
    assert v["state"] == "ready" and v["report"]["basis"] == "check_out" and await items() == []
    assert (await run(app, NOW - timedelta(days=5)))["state"] == "ready"  # still there
    v = await run(app)  # the day itself: everything new
    assert v["report"]["travel_day"] and len(world.routes) == 2


async def test_on_the_road_from_where_the_rv_is(app, admin, world, trip):
    await run(app)
    async with db.session() as session:
        session.add(TripStop(name="Old Camp", latitude=A[0], longitude=A[1], arrived_at=NOW - timedelta(days=5), departed_at=NOW + timedelta(hours=1), source="auto",
                             address={}, notes="", extra={}))
        await session.commit()
    later, names = NOW + timedelta(hours=3), len(world.names)
    await at((30.0, -100.0), later, moving=True)
    v = await run(app, later)
    r = v["report"]
    assert r["on_road"] and r["basis"] == "on_road" and datetime.fromisoformat(r["leave"]) == later and r["summary"].count("Arriving around") == 1
    assert world.routes[-1][0] == (30.0, -100.0) and len(world.names) - names <= 1  # the places ahead keep their names
    # Arrived: no more route.
    await at(B, later + timedelta(hours=3))
    v = await run(app, later + timedelta(hours=3))
    assert v["state"] == "none" and v["report"] is None


async def test_new_leaving_time(app, admin, world, trip, monkeypatch):
    monkeypatch.setattr(telemetry, "now", lambda: NOW)
    assert (await admin.post("/api/trips/route-weather/check", json={"leave_at": "2027-03-10T13:00"})).status_code == 422
    v = (await admin.post("/api/trips/route-weather/check", json={"leave_at": "2027-03-10T20:00:00Z"})).json()
    assert v["report"]["basis"] == "chosen" and "Leaving at 2:00 PM" in v["report"]["summary"]
    assert (await run(app, NOW + timedelta(minutes=40)))["report"]["basis"] == "chosen"  # it stays
    v = (await admin.post("/api/trips/route-weather/check", json={"reset": True})).json()
    assert v["report"]["basis"] == "check_out" and len(world.routes) == 1
    # Later than planned: from now on.
    assert (await run(app, NOW + timedelta(hours=5)))["report"]["basis"] == "now"


async def test_no_truck_route_and_failures_are_said(app, admin, world, trip):
    world.truck_ok = False
    assert (await run(app))["report"]["for_rv"] is False
    world.down = True
    await at((30.0, -98.5))
    v = await run(app, NOW + timedelta(hours=1))
    assert "not reachable" in v["error"] and v["report"] and not v["report"]["old"]  # the last report stays, with its age
    tries = len(world.routes)
    await run(app, NOW + timedelta(hours=1, minutes=2))
    assert len(world.routes) == tries  # not every minute
    assert (await run(app, NOW + timedelta(hours=3)))["report"]["old"]


async def test_missing_pieces(app, admin, world):
    assert (await run(app))["state"] == "none"
    sid = await stay(admin, "Nowhere", None, DAY, DAY + timedelta(days=1))
    assert (await run(app))["state"] == "no_coordinates"
    await admin.put(f"/api/reservations/{sid}", json={"name": "Somewhere", "latitude": B[0], "longitude": B[1], "arrival_date": "2027-03-10",
                                                     "departure_date": "2027-03-11", "timezone": "America/Chicago"})
    assert (await run(app))["state"] == "no_position"
    await at(A)
    assert (await run(app))["state"] == "no_weather"
    await admin.put("/api/modules/weather/settings", json={"provider": "open_meteo"})
    v = await run(app)
    assert v["report"]["basis"] == "assumed" and "Leaving at 10:00 AM" in v["report"]["summary"]
    assert (await run(app, s=TripSettings(route_weather=False)))["state"] == "off"


async def test_unknown_is_never_good_news(app, admin, world, trip):
    world.weather = lambda lat, lon, end: {}

    async def short(places, **k):
        return [{"timezone": "America/Chicago", "hours": {}} for _ in places]

    async def broken(lat, lon, **k):
        raise AdapterError("no")

    wx.along, wx.alerts = short, broken  # the fixture's monkeypatch puts the real ones back
    r = (await run(app))["report"]
    assert r["level"] == 0 and len(r["gaps"]) == 2
    said = route_weather.telling(r)
    assert "in the part of the forecast I have" in said and "safe" not in said.lower()


def test_what_stands_out():
    def kinds(**k):
        return {x: v[0] for x, v in route_weather._hazards_at({"weather": CALM | k}, S).items()}

    assert kinds() == {}
    assert kinds(gust_kph=50.0) == {"wind": 1} and kinds(gust_kph=48.0) == {} and kinds(gust_kph=65.0) == {"wind": 2}
    assert kinds(code=95, thunder=True) == {"storm": 2}
    assert kinds(temperature_c=0.0, rain_mm=0.5, code=61) == {"ice": 2} and kinds(temperature_c=-5.0) == {}
    assert kinds(temperature_c=-2.0, rain_mm=0.7, snow_cm=0.5, code=71) == {"snow": 1} and kinds(snow_cm=2.0, code=75) == {"snow": 2}
    assert kinds(rain_mm=9.0, code=65) == {"rain": 1} and kinds(visibility_m=300.0) == {"fog": 1}
    assert kinds(gust_kph=None, wind_kph=None, visibility_m=None, temperature_c=None, rain_mm=None, snow_cm=None, code=None) == {}
    assert [route_weather.wind_side({"heading": 270, "weather": {"wind_from": d}}) for d in (270, 90, 180, 0)] == ["front", "behind", "side", "side"]


# ---- the message ----------------------------------------------------------------------------------------------------------
async def test_one_message_in_the_morning_and_again_when_it_gets_worse(app, admin, world, trip):
    r = await admin.put(f"/api/modules/{nt.MODULE}/settings", json={"active": True})
    assert r.status_code == 200, r.text
    await run(app, NOW - timedelta(hours=3))  # 5 AM
    assert await items() == []
    await run(app)
    await run(app, NOW + timedelta(minutes=35))
    [first] = await items()
    assert first.severity == "info" and "Nothing stands out in the forecast along the way." in first.text and first.category == "weather"
    world.weather = lambda lat, lon, end: {"gust_kph": 70.0} if lon < -100 else {}
    await run(app, NOW + timedelta(minutes=70))
    await run(app, NOW + timedelta(minutes=105))
    both = await items()
    assert [i.severity for i in both] == ["info", "warning"] and "Gusts up to 43 mph" in both[1].text and "changed" in both[1].title


async def test_atlas_knows_the_route(app, admin, world, trip, monkeypatch):
    from rvcc.modules.atlas import answers, intents

    for q in ("What's the weather on the route?", "How is the weather for the drive today", "any wind along the way", "weather for our trip"):
        assert [(i.kind, i.detail) for i in intents.understand(q)] == [("weather", "route")], q
    assert intents.understand("what is the weather")[0].detail is None
    assert [i.kind for i in intents.understand("how long is the drive to the next stop")] == ["trips"]
    from zoneinfo import ZoneInfo

    async with db.session() as session:
        a = answers.Ask(session, app.state.registry, None, NOW, ZoneInfo("America/Chicago"))
        assert not (await answers.weather(a, intents.Intent("weather", detail="route"))).known
    await run(app)
    async with db.session() as session:
        a = answers.Ask(session, app.state.registry, None, NOW, ZoneInfo("America/Chicago"))
        p = await answers.weather(a, intents.Intent("weather", detail="route"))
    assert p.known and "Nothing stands out" in p.text and p.facts[0]["label"] == "To West Camp"


def test_long_routes_stay_within_the_limit():
    line = [(30.0, -80.0 - i / 10) for i in range(400)]
    r = routing.Route(line, [i * 400.0 for i in range(400)], 3900.0)
    pts = route_weather.sample(r)
    assert len(pts) <= route_weather.MOST_POINTS and pts[0]["seconds"] == 0 and pts[-1]["km"] == 3900.0
    assert all(a["seconds"] < b["seconds"] for a, b in zip(pts, pts[1:])) and pts[3]["heading"] in range(265, 276)
    assert len(route_weather._thin(line * 5)) <= route_weather.MOST_LINE + 1
    short = route_weather.sample(routing.Route([(30.0, -98.0), (30.0, -98.02)], [0.0, 120.0], 2.0))
    assert len(short) == 2
