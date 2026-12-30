"""Turns the stream of GPS fixes into a route (thinned track points) and a list of places stayed.

Rules, all distances and times from the module settings:
  - A track point is saved each time the RV is track_min_km from the last one. While parked,
    no points are added, so the last point's time is "parked since".
  - Parked within stop_radius_km of that point for stop_after_minutes makes a stop. Its arrival
    time is when the RV stopped moving, not when the rule fired.
  - Moving further than stop_radius_km from an open stop closes it (departed).
  - Coming back to the stop just left within REOPEN_HOURS reopens it instead of adding a twin
    (a GPS glitch, or a quick trip to the dump station).
  - A stop near a reservation during its dates takes the reservation's name (see names.py).
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import names
from .models import TrackPoint, TripStop
from .names import coords_name, km

REOPEN_HOURS = 6


@dataclass
class Fix:
    latitude: float
    longitude: float
    at: datetime
    moving: bool = False
    speed_kph: float | None = None
    place: str | None = None
    address: dict | None = None
    timezone: str | None = None


async def record(db: AsyncSession, f: Fix, *, track_min_km: float, stop_radius_km: float,
                 stop_after_minutes: int, match_miles: float = names.MATCH_MILES) -> list[str]:
    """Apply one GPS fix. Returns what changed ("track", "arrived", "departed", "returned", "renamed").

    The caller commits. Safe to call repeatedly with the same fix.
    """
    changes: list[str] = []
    last = (await db.execute(select(TrackPoint).order_by(TrackPoint.observed_at.desc()).limit(1))).scalar_one_or_none()
    if last is not None and f.at < last.observed_at:
        return changes  # an older fix arriving late (e.g. from a phone): the route has moved on
    if last is None or km(last.latitude, last.longitude, f.latitude, f.longitude) >= track_min_km:
        db.add(TrackPoint(observed_at=f.at, latitude=f.latitude, longitude=f.longitude, speed_kph=f.speed_kph))
        parked_since = f.at
        changes.append("track")
    else:
        parked_since = last.observed_at

    open_stop = (await db.execute(select(TripStop).where(TripStop.departed_at.is_(None))
                                  .order_by(TripStop.arrived_at.desc()).limit(1))).scalar_one_or_none()
    if open_stop is not None:
        if km(open_stop.latitude, open_stop.longitude, f.latitude, f.longitude) > stop_radius_km:
            open_stop.departed_at = f.at
            changes.append("departed")
        else:
            if open_stop.source == "auto" and open_stop.extra.get("unnamed") and f.place:
                open_stop.address = f.address or {}
                own = {}
                if open_stop.stay_id is None:
                    open_stop.name = f.place[:160]
                else:  # named after its stay: only remember what the place itself is called
                    own = {"own_name": f.place[:160]}
                open_stop.extra = {**open_stop.extra, **own, "unnamed": False}
                changes.append("renamed")
            return changes  # still here

    if f.moving or f.at - parked_since < timedelta(minutes=stop_after_minutes):
        return changes

    recent = (await db.execute(select(TripStop).order_by(TripStop.arrived_at.desc()).limit(1))).scalar_one_or_none()
    if (recent is not None and recent.departed_at is not None and recent.source != "demo"
            and km(recent.latitude, recent.longitude, f.latitude, f.longitude) <= stop_radius_km
            and f.at - recent.departed_at <= timedelta(hours=REOPEN_HOURS)):
        recent.departed_at = None
        changes.append("returned")
        return changes

    db.add(TripStop(
        name=(f.place or coords_name(f.latitude, f.longitude))[:160], latitude=f.latitude, longitude=f.longitude, arrived_at=parked_since, source="auto",
        address=f.address or {}, notes="", extra={"unnamed": not f.place, "timezone": f.timezone},
    ))
    await db.flush()
    await names.sync(db, match_miles, now=f.at)
    changes.append("arrived")
    return changes
