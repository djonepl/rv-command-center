"""Place lookup for a GPS position (read-only, internet): place name, local time zone, elevation.

  reverse()   OpenStreetMap Nominatim reverse geocoding: road, town, county, state, country.
              The public server allows at most one request a second and asks callers to cache,
              so the location module only looks up again after the RV has moved.
              A self-hosted Nominatim works the same way.
  search()    Nominatim forward search: an address or place name to coordinates (typed by hand).
  context()   Open-Meteo: IANA time zone, UTC offset, ground elevation, today's sunrise and sunset.

Both are optional extras: without internet the card keeps the last place it knew nearby.
"""

import asyncio
import re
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
                    "latitude": round(lat, 6), "longitude": round(lon, 6), "approximate": None})
    return out


US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
    "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia",
    "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
    "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan",
    "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York", "NC": "North Carolina",
    "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island",
    "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont",
    "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
}
# "Site 12", "Lot B4", "#7", "Space 3", "Apt 2": the campground's own numbering, unknown to the map.
UNIT_RE = re.compile(r"\b(?:site|lot|space|spot|unit|apt|apartment|suite|ste|pad|bldg|building)\.?\s*#?\s*[\w-]+|#\s*[\w-]+", re.I)
ZIP_RE = re.compile(r"\b(\d{5})(?:-\d{4})?\b")
STREET_RE = re.compile(r"^\s*(\d+[A-Za-z]?)[\s,]+(.+)$")  # "815 Holmes Rd" / "4510, Peacock Pass"


def address_parts(query: str) -> dict:
    """Best-effort split of a typed address: {name, number, street, city, state, postalcode, country}.

    Handles "815 Holmes Rd, Houston, TX 77045", "8500 Welcome Church Rd, Milton, FL 32583",
    "Medical Center RV Park, 815 Holmes Rd, Houston TX" and "4510, Peacock Pass, Bay Lake, Florida, 32836".
    Missing parts are None. Not a full address parser: only used to build fallback searches.
    """
    q = UNIT_RE.sub("", query)
    out: dict = {k: None for k in ("name", "number", "street", "city", "state", "postalcode", "country")}
    zm = ZIP_RE.search(q)
    if zm:
        out["postalcode"] = zm.group(1)
        q = q[:zm.start()] + q[zm.end():]
    parts = [p.strip(" .") for p in q.split(",")]
    parts = [p for p in parts if p]
    if parts and parts[-1].lower() in ("usa", "us", "united states", "united states of america"):
        out["country"] = "us"
        parts.pop()
    # A bare house number on its own ("4510, Peacock Pass") joins the next part.
    for i, p in enumerate(parts[:-1]):
        if p.isdigit():
            parts[i:i + 2] = [f"{p} {parts[i + 1]}"]
            break
    # State: a part that is (or ends with) a state code or name.
    for i in range(len(parts) - 1, -1, -1):
        words = parts[i].split()
        last = words[-1].upper() if words else ""
        full = {v.lower(): v for v in US_STATES.values()}
        if last in US_STATES and len(last) == 2 and (len(words) == 1 or i > 0 or len(parts) == 1):
            out["state"] = US_STATES[last]
            rest = " ".join(words[:-1])
            parts[i:i + 1] = [rest] if rest else []
            out["country"] = "us"
            break
        if parts[i].lower() in full:
            out["state"] = full[parts[i].lower()]
            parts.pop(i)
            out["country"] = "us"
            break
    street_at = next((i for i, p in enumerate(parts) if STREET_RE.match(p)), None)
    if street_at is not None:
        m = STREET_RE.match(parts[street_at])
        out["number"], out["street"] = m.group(1), m.group(2).strip()
        if street_at > 0:
            out["name"] = ", ".join(parts[:street_at])
        after = parts[street_at + 1:]
    else:
        after = parts
    # The town is the part just before the state (or the last one left), never a county.
    towns = [p for p in after if not p.lower().endswith(" county")]
    if towns:
        out["city"] = towns[-1] if out["street"] or len(towns) > 1 else (towns[0] if out["state"] else None)
        if not out["street"] and len(towns) > 1 and out["name"] is None:
            out["name"] = ", ".join(towns[:-1])
    if out["state"] is None and out["postalcode"] and not out["country"]:
        out["country"] = "us"  # a 5-digit ZIP alone is a good hint
    return out


def search_plan(query: str) -> list[tuple[dict, str | None]]:
    """The searches to try in order: (Nominatim params, how approximate a hit is).

    1. the text as typed, 2. without site/lot numbers, 3. as a structured address (street, city, state, ZIP),
    4. the same without the ZIP, 5. the street without the house number ("street"), 6. the town ("town").
    Exact addresses often fail only because the house number or ZIP is missing from OpenStreetMap.
    """
    plan: list[tuple[dict, str | None]] = []
    seen: set[str] = set()

    def add(params: dict, approx: str | None) -> None:
        params = {k: v for k, v in params.items() if v}
        key = repr(sorted(params.items()))
        if params and key not in seen:
            seen.add(key)
            plan.append((params, approx))

    add({"q": query.strip()}, None)
    cleaned = re.sub(r"\s+,", ",", re.sub(r"\s{2,}", " ", UNIT_RE.sub("", query))).strip(" ,")
    add({"q": cleaned}, None)
    a = address_parts(query)
    cc = a["country"]
    if a["street"] and (a["city"] or a["postalcode"] or a["state"]):
        street = f"{a['number']} {a['street']}"
        add({"street": street, "city": a["city"], "state": a["state"], "postalcode": a["postalcode"], "countrycodes": cc}, None)
        if a["postalcode"] and (a["city"] or a["state"]):
            add({"street": street, "city": a["city"], "state": a["state"], "countrycodes": cc}, None)
        add({"street": a["street"], "city": a["city"], "state": a["state"], "countrycodes": cc}, "street")
    if a["name"] and (a["city"] or a["state"]):
        add({"q": ", ".join(p for p in (a["name"], a["city"], a["state"]) if p), "countrycodes": cc}, None)
    if a["city"] or a["postalcode"]:
        add({"city": a["city"], "state": a["state"], "postalcode": None if a["city"] else a["postalcode"], "countrycodes": cc}, "town")
    return plan


async def search(query: str, *, base_url: str = NOMINATIM_URL, limit: int = 5, language: str = "en",
                 timeout: float = 10.0, transport: httpx.AsyncBaseTransport | None = None,
                 pause: float = 1.1) -> list[dict]:
    """Address or place name -> coordinates (OpenStreetMap Nominatim). Used when adding stays and places by hand.

    Tries the text as typed first, then simpler forms of an address (see search_plan) until one finds
    something; a result from a simpler form says so in "approximate" ("street" or "town"). The public
    server allows one request a second, so tries are spaced by `pause` seconds (at most seven tries).
    """
    url = base_url.rstrip("/") + "/search"
    last_error: AdapterError | None = None
    for i, (params, approx) in enumerate(search_plan(query)):
        if i:
            await asyncio.sleep(pause)
        try:
            data = await _get(url, {"format": "jsonv2", "limit": limit, "accept-language": language, **params},
                              "Address search (Nominatim)", timeout, transport)
        except AdapterError as exc:
            if "429" in str(exc) or "not reachable" in str(exc):
                raise
            last_error = exc
            continue
        results = results_from_search(data)
        if results:
            for r in results:
                r["approximate"] = approx
            return results
    if last_error:
        raise last_error
    return []
