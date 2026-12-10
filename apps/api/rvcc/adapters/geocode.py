"""Place lookup for a GPS position (read-only, internet): place name, local time zone, elevation.

  reverse()   OpenStreetMap Nominatim reverse geocoding: road, town, county, state, country.
              The public server allows at most one request a second and asks callers to cache,
              so the location module only looks up again after the RV has moved.
              A self-hosted Nominatim works the same way.
  search()    Nominatim forward search: an address or place name to coordinates (typed by hand).
  context()   Open-Meteo: IANA time zone, UTC offset, ground elevation, today's sunrise and sunset.

Both are optional extras: without internet the card keeps the last place it knew nearby.
"""

from typing import Any

import httpx

from rvcc import __version__

from . import AdapterError

NOMINATIM_URL = "https://nominatim.openstreetmap.org"
OPEN_METEO_URL = "https://api.open-meteo.com"
USER_AGENT = f"RV-Command-Center/{__version__} (self-hosted)"

# Nominatim names a settlement differently by size; the first one present is the locality.
LOCALITY_KEYS = ("city", "town", "village", "hamlet", "municipality", "suburb", "locality", "isolated_dwelling")
SPOT_KEYS = ("tourism", "leisure", "amenity", "building", "natural")


async def _get(url: str, params: dict, what: str, timeout: float, transport) -> Any:
    try:
        async with httpx.AsyncClient(timeout=timeout, transport=transport,
                                     headers={"User-Agent": USER_AGENT, "Accept": "application/json"}) as http:
            r = await http.get(url, params=params)
    except httpx.HTTPError as exc:
        raise AdapterError(f"{what} not reachable ({exc.__class__.__name__}). It needs the internet connection.") from exc
    if r.status_code == 429:
        raise AdapterError(f"{what} asked us to slow down (HTTP 429). Retrying later.")
    if r.status_code >= 400:
        raise AdapterError(f"{what} answered HTTP {r.status_code}.")
    try:
        return r.json()
    except ValueError as exc:
        raise AdapterError(f"{what} sent an unreadable answer.") from exc


def place_from_nominatim(data: dict) -> dict:
    """A Nominatim jsonv2 reverse answer -> the parts the card shows."""
    if not isinstance(data, dict) or data.get("error"):
        raise AdapterError(f"No place found here ({(data or {}).get('error', 'empty answer')}).")
    a = data.get("address") or {}
    locality = next((a[k] for k in LOCALITY_KEYS if a.get(k)), None)
    iso = a.get("ISO3166-2-lvl4") or a.get("ISO3166-2-lvl6") or ""
    region_code = iso.split("-", 1)[1] if "-" in iso else None
    country_code = (a.get("country_code") or "").upper() or None
    state = a.get("state") or a.get("region") or a.get("province")
    # "Moab, UT" in the US and Canada, "Moab, Utah" elsewhere; the country is added abroad.
    region = region_code if country_code in ("US", "CA") and region_code else state
    label_parts = [p for p in (locality or a.get("county"), region) if p]
    if country_code and country_code not in ("US",) and a.get("country"):
        label_parts.append(a["country"])
    name = data.get("name") or None
    spot = name if name and data.get("category") in SPOT_KEYS + ("place", "boundary") and name != locality else None
    return {
        "label": ", ".join(label_parts) or data.get("display_name") or None,
        "spot": spot,  # e.g. a campground or park at this position
        "road": a.get("road"),
        "locality": locality,
        "county": a.get("county"),
        "state": state,
        "state_code": region_code,
        "postcode": a.get("postcode"),
        "country": a.get("country"),
        "country_code": country_code,
        "display_name": data.get("display_name"),
    }


async def reverse(lat: float, lon: float, *, base_url: str = NOMINATIM_URL, language: str = "en",
                  timeout: float = 10.0, transport: httpx.AsyncBaseTransport | None = None) -> dict:
    data = await _get(base_url.rstrip("/") + "/reverse", {
        "format": "jsonv2", "lat": f"{lat:.6f}", "lon": f"{lon:.6f}", "zoom": 16, "addressdetails": 1,
        "accept-language": language,
    }, "Place lookup (Nominatim)", timeout, transport)
    return place_from_nominatim(data)


def context_from_open_meteo(data: dict) -> dict:
    if not isinstance(data, dict) or data.get("error") or not data.get("timezone"):
        raise AdapterError(f"Time zone lookup failed ({(data or {}).get('reason', 'no time zone in answer')}).")
    daily = data.get("daily") or {}

    def first(key: str) -> str | None:
        vals = daily.get(key) or []
        return vals[0] if vals else None

    return {
        "timezone": data["timezone"],
        "timezone_abbreviation": data.get("timezone_abbreviation"),
        "utc_offset_seconds": data.get("utc_offset_seconds"),
        "elevation_m": data.get("elevation"),
        "sunrise": first("sunrise"),  # local time, e.g. 2026-12-09T07:41
        "sunset": first("sunset"),
    }


async def context(lat: float, lon: float, *, base_url: str = OPEN_METEO_URL, timeout: float = 10.0,
                  transport: httpx.AsyncBaseTransport | None = None) -> dict:
    data = await _get(base_url.rstrip("/") + "/v1/forecast", {
        "latitude": f"{lat:.5f}", "longitude": f"{lon:.5f}", "timezone": "auto", "forecast_days": 1,
        "daily": "sunrise,sunset",
    }, "Time zone lookup (Open-Meteo)", timeout, transport)
    return context_from_open_meteo(data)


def results_from_search(data: Any) -> list[dict]:
    """A Nominatim jsonv2 search answer -> [{name, label, latitude, longitude}]."""
    if not isinstance(data, list):
        raise AdapterError("Address search sent an unreadable answer.")
    out = []
    for item in data:
        try:
            lat, lon = float(item["lat"]), float(item["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        out.append({"name": item.get("name") or None, "label": item.get("display_name") or item.get("name") or "",
                    "latitude": round(lat, 6), "longitude": round(lon, 6)})
    return out


async def search(query: str, *, base_url: str = NOMINATIM_URL, limit: int = 5, language: str = "en",
                 timeout: float = 10.0, transport: httpx.AsyncBaseTransport | None = None) -> list[dict]:
    """Address or place name -> coordinates (OpenStreetMap Nominatim). Used when adding stays and places by hand."""
    data = await _get(base_url.rstrip("/") + "/search", {
        "format": "jsonv2", "q": query, "limit": limit, "accept-language": language,
    }, "Address search (Nominatim)", timeout, transport)
    return results_from_search(data)
