"""Weather for a position (read-only, internet).

  forecast()  Open-Meteo (free, no key): current conditions and a daily forecast in the local time zone.
  along()     Open-Meteo hourly forecasts for several places in one request (the weather along a route).
  alerts()    US National Weather Service active alerts for a point (api.weather.gov, free, no key).
              Only covers the US; elsewhere it returns an empty list.

Both raise AdapterError when unreachable; the weather module keeps the last answer and shows its age.
"""

from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import httpx

from rvcc import __version__

from . import AdapterError

OPEN_METEO_URL = "https://api.open-meteo.com"
NWS_URL = "https://api.weather.gov"
HOURS = 36  # of hourly forecast
USER_AGENT = f"RV-Command-Center/{__version__} (self-hosted)"

# WMO weather interpretation codes used by Open-Meteo.
WMO = {
    0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Cloudy", 45: "Fog", 48: "Freezing fog",
    51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle", 56: "Freezing drizzle", 57: "Freezing drizzle",
    61: "Light rain", 63: "Rain", 65: "Heavy rain", 66: "Freezing rain", 67: "Freezing rain",
    71: "Light snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains",
    80: "Rain showers", 81: "Rain showers", 82: "Heavy showers", 85: "Snow showers", 86: "Heavy snow showers",
    95: "Thunderstorm", 96: "Thunderstorm with hail", 99: "Thunderstorm with hail",
}

THUNDER = (95, 96, 99)

NWS_SEVERITY = {"Extreme": "critical", "Severe": "critical", "Moderate": "warning", "Minor": "info"}


def condition(code: Any) -> str | None:
    return WMO.get(int(code), f"Code {code}") if isinstance(code, (int, float)) else None


async def _get(url: str, params: dict, what: str, timeout: float, transport, accept="application/json") -> Any:
    try:
        async with httpx.AsyncClient(timeout=timeout, transport=transport,
                                     headers={"User-Agent": USER_AGENT, "Accept": accept}) as http:
            r = await http.get(url, params=params)
    except httpx.HTTPError as exc:
        raise AdapterError(f"{what} not reachable ({exc.__class__.__name__}). It needs the internet connection.") from exc
    if r.status_code >= 400:
        raise AdapterError(f"{what} answered HTTP {r.status_code}.")
    try:
        return r.json()
    except ValueError as exc:
        raise AdapterError(f"{what} sent an unreadable answer.") from exc


def _r(x: Any, digits: int = 1) -> float | None:
    return round(float(x), digits) if isinstance(x, (int, float)) else None


def _hours(data: dict) -> list[dict]:
    """The hourly forecast with UTC times. at is the start of the hour the values are for."""
    h, offset = data.get("hourly") or {}, data.get("utc_offset_seconds") or 0

    def at(key: str, i: int):
        vals = h.get(key) or []
        return vals[i] if i < len(vals) else None

    out = []
    for i, t in enumerate(h.get("time") or []):
        try:
            end = datetime.fromisoformat(t).replace(tzinfo=timezone(timedelta(seconds=offset))).astimezone(UTC)
        except (TypeError, ValueError):
            continue
        code = at("weather_code", i)
        # Open-Meteo's gusts and precipitation are the maximum and the sum of the hour before the time stamp.
        out.append({"at": (end - timedelta(hours=1)).isoformat(), "until": end.isoformat(), "wind_kph": _r(at("wind_speed_10m", i)),
                    "gust_kph": _r(at("wind_gusts_10m", i)), "rain_mm": _r(at("precipitation", i)),
                    "rain_pct": _r(at("precipitation_probability", i), 0), "condition": condition(code),
                    "thunder": code in THUNDER})
    return out


def from_open_meteo(data: dict) -> dict:
    if not isinstance(data, dict) or data.get("error") or not isinstance(data.get("current"), dict):
        raise AdapterError(f"Open-Meteo gave no current weather ({(data or {}).get('reason', 'empty answer')}).")
    c, d = data["current"], data.get("daily") or {}

    def col(key: str) -> list:
        return d.get(key) or []

    days = col("time")
    forecast = []
    for i, day in enumerate(days):
        def at(key: str):
            vals = col(key)
            return vals[i] if i < len(vals) else None
        forecast.append({
            "date": day, "high_c": _r(at("temperature_2m_max")), "low_c": _r(at("temperature_2m_min")),
            "condition": condition(at("weather_code")), "precip_pct": int(at("precipitation_probability_max") or 0),
            "gust_kph": _r(at("wind_gusts_10m_max")),
        })
    return {
        "observed_at": c.get("time"),  # local time of the model step
        "temperature_c": _r(c.get("temperature_2m")),
        "feels_like_c": _r(c.get("apparent_temperature")),
        "humidity_pct": _r(c.get("relative_humidity_2m"), 0),
        "condition": condition(c.get("weather_code")),
        "is_day": bool(c.get("is_day", 1)),
        "wind_kph": _r(c.get("wind_speed_10m")),
        "gust_kph": _r(c.get("wind_gusts_10m")),
        "wind_direction": _r(c.get("wind_direction_10m"), 0),
        "precipitation_mm": _r(c.get("precipitation")),
        "timezone": data.get("timezone"),
        "elevation_m": _r(data.get("elevation"), 0),
        "sunrise": (col("sunrise") or [None])[0],
        "sunset": (col("sunset") or [None])[0],
        "today": forecast[0] if forecast else None,
        "thunder": c.get("weather_code") in THUNDER,
        "hourly": _hours(data),
        "forecast": forecast[1:],  # the next days; today is shown separately
    }


async def forecast(lat: float, lon: float, *, base_url: str = OPEN_METEO_URL, days: int = 6, timeout: float = 10.0,
                   transport: httpx.AsyncBaseTransport | None = None) -> dict:
    data = await _get(base_url.rstrip("/") + "/v1/forecast", {
        "latitude": f"{lat:.4f}", "longitude": f"{lon:.4f}", "timezone": "auto", "forecast_days": days,
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,is_day,precipitation,"
                   "wind_speed_10m,wind_gusts_10m,wind_direction_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,"
                 "wind_gusts_10m_max,sunrise,sunset",
        "hourly": "wind_speed_10m,wind_gusts_10m,precipitation,precipitation_probability,weather_code",
        "forecast_hours": HOURS,
        "wind_speed_unit": "kmh",
    }, "Weather (Open-Meteo)", timeout, transport)
    return from_open_meteo(data)


ALONG = {  # our name -> Open-Meteo's
    "temperature_c": "temperature_2m", "wind_kph": "wind_speed_10m", "gust_kph": "wind_gusts_10m", "wind_from": "wind_direction_10m",
    "rain_mm": "precipitation", "rain_pct": "precipitation_probability", "snow_cm": "snowfall", "visibility_m": "visibility",
    "code": "weather_code",
}


def from_along(data: Any, count: int) -> list[dict]:
    """One {"timezone", "hours"} for each place. The hours are keyed by the time stamp at their end (seconds, UTC)."""
    places = data if isinstance(data, list) else [data]  # a single place comes without a list
    if len(places) != count:
        raise AdapterError("Open-Meteo sent an incomplete forecast for the route.")
    out = []
    for p in places:
        h = p.get("hourly") if isinstance(p, dict) else None
        if not isinstance(h, dict) or not h.get("time"):
            raise AdapterError("Open-Meteo gave no hourly forecast for the route.")
        hours = {}
        for i, t in enumerate(h["time"]):
            row = {k: (h.get(name) or [])[i] if i < len(h.get(name) or []) else None for k, name in ALONG.items()}
            if row["gust_kph"] is None and row["temperature_c"] is None:
                continue  # beyond the end of the forecast
            hours[int(t)] = row | {"condition": condition(row["code"]), "thunder": row["code"] in THUNDER}
        out.append({"timezone": p.get("timezone"), "hours": hours})
    return out


async def along(places: list[tuple[float, float]], *, base_url: str = OPEN_METEO_URL, days: int = 3, timeout: float = 20.0,
                transport: httpx.AsyncBaseTransport | None = None) -> list[dict]:
    data = await _get(base_url.rstrip("/") + "/v1/forecast", {
        "latitude": ",".join(f"{lat:.4f}" for lat, _ in places), "longitude": ",".join(f"{lon:.4f}" for _, lon in places),
        "timezone": "auto", "timeformat": "unixtime", "forecast_days": max(1, min(16, days)), "hourly": ",".join(ALONG.values()),
        "wind_speed_unit": "kmh",
    }, "Weather (Open-Meteo)", timeout, transport)
    return from_along(data, len(places))


def from_nws(data: dict) -> list[dict]:
    out = []
    for f in (data or {}).get("features") or []:
        p = f.get("properties") or {}
        if p.get("status") not in (None, "Actual") or p.get("messageType") == "Cancel":
            continue
        out.append({
            "id": p.get("id") or f.get("id"), "event": p.get("event") or "Weather alert",
            "severity": NWS_SEVERITY.get(p.get("severity"), "warning"),
            "headline": p.get("headline") or p.get("event") or "",
            "instruction": p.get("instruction"), "expires": p.get("ends") or p.get("expires"),
            "starts": p.get("onset") or p.get("effective"),
        })
    return out


async def alerts(lat: float, lon: float, *, base_url: str = NWS_URL, timeout: float = 10.0,
                 transport: httpx.AsyncBaseTransport | None = None) -> list[dict]:
    try:
        data = await _get(base_url.rstrip("/") + "/alerts/active", {"point": f"{lat:.4f},{lon:.4f}"},
                          "Weather alerts (NWS)", timeout, transport, accept="application/geo+json")
    except AdapterError as exc:
        if "HTTP 400" in str(exc) or "HTTP 404" in str(exc):
            return []  # outside the US
        raise
    return from_nws(data)
