"""Place names, map links and real weather (Open-Meteo, weather.gov), all with faked internet answers."""

import json

import httpx

from rvcc.adapters import AdapterError, geocode
from rvcc.adapters import weather as wx
from rvcc.adapters.geocode import reverse as real_reverse
from rvcc.adapters.weather import alerts as real_alerts
from rvcc.adapters.weather import forecast as real_forecast
from rvcc.core.contract import JobContext
from rvcc.db import db
from rvcc.modules.control_center import telemetry
from rvcc.modules.control_center.providers import polling_job

NOMINATIM = {
    "place_id": 1, "lat": "30.0852", "lon": "-97.8403", "category": "highway", "type": "residential",
    "name": "Oak Hill Drive", "display_name": "Oak Hill Drive, Buda, Hays County, Texas, 78610, United States",
    "address": {"road": "Oak Hill Drive", "town": "Buda", "county": "Hays County", "state": "Texas",
                "ISO3166-2-lvl4": "US-TX", "postcode": "78610", "country": "United States", "country_code": "us"},
}
CAMPGROUND = {
    "category": "tourism", "type": "camp_site", "name": "Pecan Park RV Resort",
    "display_name": "Pecan Park RV Resort, Moab, Grand County, Utah, United States",
    "address": {"tourism": "Pecan Park RV Resort", "city": "Moab", "county": "Grand County", "state": "Utah",
                "ISO3166-2-lvl4": "US-UT", "country": "United States", "country_code": "us"},
}
CONTEXT = {"timezone": "America/Chicago", "timezone_abbreviation": "CST", "utc_offset_seconds": -21600,
           "elevation_m": 221.0, "sunrise": "2026-12-09T07:16", "sunset": "2026-12-09T17:31"}
OPEN_METEO = {
    "latitude": 30.08, "longitude": -97.84, "utc_offset_seconds": -21600, "timezone": "America/Chicago",
    "timezone_abbreviation": "GMT-6", "elevation": 221.0,
    "current": {"time": "2026-12-09T14:45", "interval": 900, "temperature_2m": 18.4, "apparent_temperature": 17.1,
                "relative_humidity_2m": 52, "weather_code": 2, "is_day": 1, "precipitation": 0.0,
                "wind_speed_10m": 14.2, "wind_gusts_10m": 31.3, "wind_direction_10m": 190},
    "daily": {"time": ["2026-12-09", "2026-12-10", "2026-12-11", "2026-12-12"],
              "weather_code": [2, 61, 3, 0], "temperature_2m_max": [20.1, 15.2, 13.0, 16.4],
              "temperature_2m_min": [8.3, 9.1, 4.2, 3.0], "precipitation_probability_max": [5, 70, 20, 0],
              "wind_gusts_10m_max": [40.0, 55.1, 30.0, 20.0],
              "sunrise": ["2026-12-09T07:16", "2026-12-10T07:17", "2026-12-11T07:18", "2026-12-12T07:18"],
              "sunset": ["2026-12-09T17:31", "2026-12-10T17:31", "2026-12-11T17:31", "2026-12-12T17:32"]},
}
NWS = {"type": "FeatureCollection", "features": [
    {"id": "https://api.weather.gov/alerts/urn:oid:1", "properties": {
        "id": "urn:oid:1", "event": "Wind Advisory", "severity": "Moderate", "status": "Actual", "messageType": "Alert",
        "headline": "Wind Advisory issued December 9 until 6 PM CST", "instruction": "Secure awnings.",
        "ends": "2026-12-10T00:00:00-06:00"}},
    {"id": "x2", "properties": {"id": "x2", "event": "Test Message", "severity": "Minor", "status": "Test"}},
]}


# ---- adapters -------------------------------------------------------------------------
def test_place_from_nominatim():
    p = geocode.place_from_nominatim(NOMINATIM)
    assert (p["label"], p["spot"], p["road"], p["county"], p["state_code"]) == (
        "Buda, TX", None, "Oak Hill Drive", "Hays County", "TX")
    camp = geocode.place_from_nominatim(CAMPGROUND)
    assert (camp["label"], camp["spot"]) == ("Moab, UT", "Pecan Park RV Resort")
    abroad = geocode.place_from_nominatim({"address": {"city": "Banff", "state": "Alberta", "ISO3166-2-lvl4": "CA-AB",
                                                       "country": "Canada", "country_code": "ca"}})
    assert abroad["label"] == "Banff, AB, Canada"


async def test_reverse_sends_generic_user_agent():
    seen = {}

    def handler(req: httpx.Request):
        seen["ua"], seen["params"] = req.headers["user-agent"], dict(req.url.params)
        return httpx.Response(200, json={"error": "Unable to geocode"})

    try:
        await real_reverse(1.0, 2.0, transport=httpx.MockTransport(handler))
        raise AssertionError("expected AdapterError")
    except AdapterError as exc:
        assert "No place found" in str(exc)
    assert seen["ua"].startswith("RV-Command-Center/") and "@" not in seen["ua"]
    assert seen["params"]["lat"] == "1.000000" and seen["params"]["format"] == "jsonv2"


def test_open_meteo_and_nws_parsing():
    v = wx.from_open_meteo(OPEN_METEO)
    assert (v["temperature_c"], v["condition"], v["gust_kph"], v["timezone"]) == (18.4, "Partly cloudy", 31.3, "America/Chicago")
    assert v["today"]["high_c"] == 20.1 and len(v["forecast"]) == 3
    assert v["forecast"][0] == {"date": "2026-12-10", "high_c": 15.2, "low_c": 9.1, "condition": "Light rain",
                                "precip_pct": 70, "gust_kph": 55.1}
    [a] = wx.from_nws(NWS)  # the test message is dropped
    assert (a["event"], a["severity"], a["instruction"]) == ("Wind Advisory", "warning", "Secure awnings.")


async def test_forecast_and_alerts_over_http():
    def handler(req: httpx.Request):
        if req.url.host == "api.open-meteo.com":
            assert req.url.params["timezone"] == "auto"
            return httpx.Response(200, json=OPEN_METEO)
        assert req.url.params["point"] == "30.0852,-97.8403"
        assert req.headers["accept"] == "application/geo+json"
        return httpx.Response(200, json=NWS)

    t = httpx.MockTransport(handler)
    assert (await real_forecast(30.0852, -97.8403, transport=t))["condition"] == "Partly cloudy"
    assert len(await real_alerts(30.0852, -97.8403, transport=t)) == 1
    outside = httpx.MockTransport(lambda req: httpx.Response(400, json={"title": "Bad Request"}))
    assert await real_alerts(51.2, -115.6, transport=outside) == []  # outside the US: no alerts, no error


# ---- location: place names and map link -------------------------------------------------
async def _run(app, module_id: str):
    from importlib import import_module

    mod = import_module(f"rvcc.modules.{module_id}")
    reg = app.state.registry
    await polling_job(module_id, mod.poll).run(JobContext(module_id, reg.settings_for(module_id), registry=reg))


def _fake_lookups(monkeypatch, calls: list, place=NOMINATIM):
    async def reverse(lat, lon, **k):
        calls.append(("reverse", lat, lon))
        return geocode.place_from_nominatim(place)

    async def context(lat, lon, **k):
        calls.append(("context", lat, lon))
        return dict(CONTEXT)

    monkeypatch.setattr(geocode, "reverse", reverse)
    monkeypatch.setattr(geocode, "context", context)


async def test_place_lookup_is_cached_until_the_rv_moves(admin, app, monkeypatch):
    from rvcc.adapters import gpsd
    from rvcc.modules import location

    pos = {"latitude": 30.0852, "longitude": -97.8403, "altitude": 230.4, "speed_kph": 0.0, "mode": 3}

    async def fake_read(target, timeout=10):
        return dict(pos)

    monkeypatch.setattr(gpsd, "read_fix", fake_read)
    calls: list = []
    _fake_lookups(monkeypatch, calls)
    await admin.put("/api/modules/location/settings", json={"provider": "gpsd", "gpsd_address": "10.100.0.254"})
    await _run(app, "location")
    loc = (await admin.get("/api/location/current")).json()
    assert loc["place"] == "Buda, TX" and loc["place_near"] is False
    assert loc["address"]["road"] == "Oak Hill Drive" and loc["address"]["county"] == "Hays County"
    assert (loc["timezone"], loc["timezone_abbreviation"]) == ("America/Chicago", "CST")
    assert (loc["elevation_m"], loc["elevation_source"]) == (230, "gps")  # the receiver's altitude beats terrain data
    assert loc["sunset"] == "2026-12-09T17:31"
    assert loc["maps_url"] == "https://www.google.com/maps/search/?api=1&query=30.085200,-97.840300"
    assert len(calls) == 2

    monkeypatch.setattr(location, "_lookup", {"at": -1e9, "failed": False})
    pos["latitude"] += 0.001  # ~110 m: same place, no new lookup
    await _run(app, "location")
    assert len(calls) == 2 and (await admin.get("/api/location/current")).json()["place"] == "Buda, TX"

    pos["latitude"] += 0.05  # ~5.5 km, offline: the old place is shown as "near"
    _fail = AdapterError("offline")

    async def offline(*a, **k):
        raise _fail

    monkeypatch.setattr(geocode, "reverse", offline)
    monkeypatch.setattr(geocode, "context", offline)
    await _run(app, "location")
    loc = (await admin.get("/api/location/current")).json()
    assert loc["place"] == "Buda, TX" and loc["place_near"] is True and loc["status"] == "live"

    pos["latitude"] += 1.0  # >100 km away and still offline: coordinates only, no wrong town
    monkeypatch.setattr(location, "_lookup", {"at": -1e9, "failed": False})
    await _run(app, "location")
    loc = (await admin.get("/api/location/current")).json()
    assert loc["place"] is None and loc["timezone"] == "America/Chicago" and loc["maps_url"]


async def test_campground_name_manual_override_and_map_choice(admin, app, monkeypatch):
    calls: list = []
    _fake_lookups(monkeypatch, calls, place=CAMPGROUND)
    await admin.put("/api/modules/location/settings", json={"provider": "phone", "map_link": "openstreetmap"})
    await admin.post("/api/location/phone", json={"latitude": 38.57, "longitude": -109.55})
    loc = (await admin.get("/api/location/current")).json()
    assert loc["place"] == "Pecan Park RV Resort" and loc["address"]["label"] == "Moab, UT"
    assert loc["maps_url"].startswith("https://www.openstreetmap.org/?mlat=38.570000")

    await admin.put("/api/modules/location/settings", json={"provider": "phone", "manual_place": "Grandma's driveway",
                                                             "place_lookup": False})
    await admin.post("/api/location/phone", json={"latitude": 38.57, "longitude": -109.55})
    loc = (await admin.get("/api/location/current")).json()
    assert loc["place"] == "Grandma's driveway" and "address" not in loc


async def test_simulated_location_never_looks_up(admin, app, monkeypatch):
    calls: list = []
    _fake_lookups(monkeypatch, calls)
    await _run(app, "location")
    loc = (await admin.get("/api/location/current")).json()
    assert loc["status"] == "demo" and loc["maps_url"] and calls == []


# ---- weather --------------------------------------------------------------------------
async def test_open_meteo_weather_at_rv_position_with_nws_alerts(admin, app, monkeypatch):
    seen = []

    async def forecast(lat, lon, **k):
        seen.append((lat, lon))
        return wx.from_open_meteo(OPEN_METEO)

    async def alerts(lat, lon, **k):
        return wx.from_nws(NWS)

    monkeypatch.setattr(wx, "forecast", forecast)
    monkeypatch.setattr(wx, "alerts", alerts)
    await admin.put("/api/modules/weather/settings", json={"provider": "open_meteo"})
    await _run(app, "weather")  # no position yet
    w = next(m for m in (await admin.get("/api/modules")).json() if m["id"] == "weather")
    assert w["health"] == "unknown" and "position" in w["health_detail"]

    async with db.session() as session:
        await telemetry.write(session, "location", [telemetry.Reading(
            "location.fix", {"latitude": 30.0852, "longitude": -97.8403, "place": "Buda, TX"}, source="gpsd")],
            broadcast=False)
    await _run(app, "weather")
    wxnow = (await admin.get("/api/weather/current")).json()
    assert seen == [(30.0852, -97.8403)]
    assert (wxnow["status"], wxnow["place"], wxnow["temperature_c"], wxnow["source"]) == ("live", "Buda, TX", 18.4, "open_meteo")
    assert len(wxnow["forecast"]) == 3 and wxnow["alerts"][0]["event"] == "Wind Advisory"
    assert (await admin.post("/api/modules/weather/test")).json()["ok"] is True

    await admin.post("/api/alerts/evaluate")  # the NWS warning becomes a Control Center alert
    assert [a["title"] for a in (await admin.get("/api/alerts")).json()] == ["Wind Advisory"]

    async def nws_down(*a, **k):
        raise AdapterError("offline")

    monkeypatch.setattr(wx, "alerts", nws_down)  # weather.gov down: keep the last alerts rather than clear them
    await _run(app, "weather")
    wxnow = (await admin.get("/api/weather/current")).json()
    assert wxnow["alerts_ok"] is False and wxnow["alerts"][0]["event"] == "Wind Advisory"

    monkeypatch.setattr(wx, "forecast", nws_down)  # fully offline: the last forecast stays, health shows why
    await _run(app, "weather")
    assert (await admin.get("/api/weather/current")).json()["temperature_c"] == 18.4
    w = next(m for m in (await admin.get("/api/modules")).json() if m["id"] == "weather")
    assert w["health"] == "error"


async def test_weather_fallback_coordinates(admin, app, monkeypatch):
    async def forecast(lat, lon, **k):
        assert (lat, lon) == (38.57, -109.55)
        return wx.from_open_meteo(OPEN_METEO)

    monkeypatch.setattr(wx, "forecast", forecast)
    await admin.put("/api/modules/weather/settings", json={
        "provider": "open_meteo", "us_alerts": False, "fallback_latitude": 38.57, "fallback_longitude": -109.55})
    await _run(app, "weather")
    wxnow = (await admin.get("/api/weather/current")).json()
    assert wxnow["status"] == "live" and wxnow["alerts"] == [] and json.dumps(wxnow)
