"""Driving route between two points (read-only, internet), from a Valhalla server.

The public server run by FOSSGIS (valhalla1.openstreetmap.de, OpenStreetMap data, free, no key) asks for fair use:
the trips module asks for a route a few times on a travel day and keeps the answer. A self-hosted Valhalla works the same.

With the vehicle's size the route is a truck route: it avoids the low bridges, narrow roads and weight limits that
OpenStreetMap knows about. That data has gaps, so it is never a clearance check.
"""

from dataclasses import dataclass
from typing import Any

import httpx

from rvcc import __version__

from . import AdapterError

VALHALLA_URL = "https://valhalla1.openstreetmap.de"
USER_AGENT = f"RV-Command-Center/{__version__} (self-hosted)"


class NoRoute(AdapterError):
    """The server answered that it can't connect the two points with this vehicle."""


@dataclass(frozen=True)
class Route:
    line: list[tuple[float, float]]  # (latitude, longitude)
    seconds: list[float]  # driving time from the start to each point of the line, without breaks
    distance_km: float

    @property
    def duration(self) -> float:
        return self.seconds[-1]


def decode(shape: str, precision: int = 6) -> list[tuple[float, float]]:
    """Google's polyline encoding, with Valhalla's six digits."""
    out, i, lat, lon, f = [], 0, 0, 0, 10 ** precision
    try:
        while i < len(shape):
            step = []
            for _ in range(2):
                shift = value = 0
                while True:
                    b = ord(shape[i]) - 63
                    i += 1
                    value |= (b & 0x1F) << shift
                    shift += 5
                    if b < 0x20:
                        break
                step.append(~(value >> 1) if value & 1 else value >> 1)
            lat, lon = lat + step[0], lon + step[1]
            out.append((lat / f, lon / f))
    except IndexError as exc:
        raise AdapterError("The route server sent an unreadable route.") from exc
    return out


def from_valhalla(data: Any, length) -> Route:
    """length(a, b): distance between two points. Time within one maneuver is spread over its length."""
    try:
        trip = data["trip"]
        line: list[tuple[float, float]] = []
        seconds: list[float] = []
        for leg in trip["legs"]:
            pts, base = decode(leg["shape"]), seconds[-1] if seconds else 0.0
            at = [0.0] * len(pts)
            t = 0.0
            for m in leg["maneuvers"]:
                a, b = m["begin_shape_index"], m["end_shape_index"]
                parts = [length(pts[k], pts[k + 1]) for k in range(a, b)]
                whole, done = sum(parts), 0.0
                for k, p in enumerate(parts, start=a):
                    done += p
                    at[k + 1] = t + m["time"] * (done / whole if whole else 1.0)
                t += m["time"]
            line += pts
            seconds += [base + x for x in at]
        km = float(trip["summary"]["length"])
    except (KeyError, TypeError, IndexError, ValueError) as exc:
        raise AdapterError("The route server sent an unreadable answer.") from exc
    if len(line) < 2 or seconds[-1] <= 0:
        raise AdapterError("The route server sent an empty route.")
    return Route(line, seconds, km)


async def route(start: tuple[float, float], end: tuple[float, float], length, *, base_url: str = VALHALLA_URL,
                vehicle: dict[str, float] | None = None, top_speed_kph: float | None = None, timeout: float = 30.0,
                transport: httpx.AsyncBaseTransport | None = None) -> Route:
    """vehicle: height, width, length in metres and weight in tonnes, as far as known. None: a route for a car."""
    costing = "truck" if vehicle is not None else "auto"
    options = dict(vehicle or {})
    if top_speed_kph:
        options["top_speed"] = round(top_speed_kph)
    body = {
        "locations": [{"lat": round(lat, 5), "lon": round(lon, 5)} for lat, lon in (start, end)],
        "costing": costing, "costing_options": {costing: options}, "units": "kilometers", "directions_type": "maneuvers",
    }
    try:
        async with httpx.AsyncClient(timeout=timeout, transport=transport, headers={"User-Agent": USER_AGENT}) as http:
            r = await http.post(base_url.rstrip("/") + "/route", json=body)
    except httpx.HTTPError as exc:
        raise AdapterError(f"Route server not reachable ({exc.__class__.__name__}). It needs the internet connection.") from exc
    try:
        data = r.json()
    except ValueError:
        data = None
    if r.status_code == 400:
        raise NoRoute(f"No route found ({(data or {}).get('error', 'HTTP 400') if isinstance(data, dict) or data is None else 'HTTP 400'}).")
    if r.status_code == 429:
        raise AdapterError("The route server asked us to slow down (HTTP 429). Trying again later.")
    if r.status_code >= 400:
        raise AdapterError(f"The route server answered HTTP {r.status_code}.")
    return from_valhalla(data, length)
