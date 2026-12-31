"""Trips: a log of places stayed and the routes between them, drawn on a map.

Places are found automatically from the GPS position (see tracker.py), linked to reservations
and share their name when both are within a mile (see names.py), and can be added or corrected by hand. Routes are rough on purpose:
the thinned GPS track when there is one, otherwise a straight line between stops. Upcoming
reservations with coordinates are drawn as a dashed planned route.

The map tiles come from a configurable tile server (OpenStreetMap by default, no API key).
Without internet the map keeps the tiles the browser already cached; stops and routes are
always drawn because they come from this server.

On the day of a drive the weather along the road to the next stay is worked out as well (see route_weather.py).
"""

import logging
import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters import AdapterError, routing
from rvcc.core import audit
from rvcc.core.contract import CardSpec, JobContext, JobSpec, ModuleManifest, NavEntry
from rvcc.core.deps import current_user, require_demo_mode, require_role
from rvcc.core.events import emit
from rvcc.core.models import ModuleState, Role, User
from rvcc.db import db as database
from rvcc.db import get_db
from rvcc.modules.control_center import telemetry
from rvcc.modules.reservations import out as stay_out
from rvcc.modules.reservations.models import Stay

from . import names, route_weather, tracker
from .models import TrackPoint, TripStop

log = logging.getLogger("rvcc.trips")

LOCATION = "location.fix"
MAX_POINTS_PER_LEG = 400  # enough for a rough line; keeps the wall tablet fast


class TripSettings(BaseModel):
    auto_log: bool = Field(True, title="Log places and routes from the GPS automatically")
    stop_after_minutes: int = Field(120, ge=10, le=24 * 60, title="Count as a stop after parked for (minutes)")
    stop_radius_km: float = Field(1.0, ge=0.1, le=20, title="Stop ends after moving away (km)")
    track_min_km: float = Field(0.5, ge=0.05, le=20, title="Route: save a point every (km)")
    stay_match_miles: float = Field(names.MATCH_MILES, ge=0.1, le=10, title="Use a stay's name within (miles)")
    route_lines: str = Field("track", pattern="^(track|straight)$", title="Draw routes as (track or straight)")
    show_planned: bool = Field(True, title="Show upcoming reservations as a planned route")
    map_days: int = Field(0, ge=0, le=3650, title="Map shows the last (days, 0 = everything)")
    tile_url: str = Field("https://tile.openstreetmap.org/{z}/{x}/{y}.png", title="Map tiles URL")
    tile_attribution: str = Field("© OpenStreetMap contributors", title="Map tiles attribution")
    tile_max_zoom: int = Field(19, ge=1, le=22, title="Map tiles maximum zoom")
    dark_tiles: bool = Field(True, title="Darken the map in dark mode and on the wall display")
    check_seconds: int = Field(60, ge=10, le=3600, title="Check the GPS every (seconds)")
    route_weather: bool = Field(True, title="Travel day: weather along the route to the next stay")
    route_notify: bool = Field(True, title="Travel day: send the route weather in the morning, and again if it gets worse")
    route_notify_time: str = Field("07:00", title="Travel day: earliest time for that message (HH:MM)")
    route_leave_time: str = Field("10:00", title="Travel day: leaving time when no check-out time is known (HH:MM)")
    route_top_speed_mph: int = Field(65, ge=30, le=85, title="Travel day: top speed when towing (mph)")
    route_break_minutes: int = Field(15, ge=0, le=120, title="Travel day: break after every 2 hours of driving (minutes)")
    route_gust_mph: int = Field(30, ge=10, le=100, title="Travel day: point out gusts from (mph)")
    route_high_gust_mph: int = Field(40, ge=10, le=120, title="Travel day: serious gusts from (mph)")
    route_refresh_minutes: int = Field(30, ge=10, le=240, title="Travel day: update the report every (minutes)")
    route_server: str = Field(routing.VALHALLA_URL, pattern=r"^https?://", title="Route server (Valhalla)")

    @field_validator("route_notify_time", "route_leave_time")
    @classmethod
    def _clock(cls, v: str) -> str:
        try:
            return time.fromisoformat(v.strip()).strftime("%H:%M")
        except ValueError:
            raise ValueError("Enter a time such as 07:00.") from None

    @model_validator(mode="after")
    def _distances(self):
        if self.track_min_km > self.stop_radius_km:
            raise ValueError("The route point distance must not be larger than the stop distance.")
        if not all(k in self.tile_url for k in ("{z}", "{x}", "{y}")):
            raise ValueError("The tiles URL needs {z}, {x} and {y}.")
        if self.route_high_gust_mph < self.route_gust_mph:
            raise ValueError("Serious gusts can't start below the gusts that are pointed out.")
        return self


def settings_of(request: Request) -> TripSettings:
    return TripSettings.model_validate(request.app.state.registry.settings_for("trips"))


# ---- background job ------------------------------------------------------------------------
async def check(db: AsyncSession, s: TripSettings) -> list[str]:
    """Feed the latest live GPS fix to the tracker. Demo, stale and missing fixes are ignored."""
    row = (await telemetry.latest(db, [LOCATION])).get(LOCATION)
    if row is None or telemetry.status_of(row) != "live" or not isinstance(row.value, dict):
        return []
    v = row.value
    if v.get("latitude") is None or v.get("longitude") is None:
        return []
    fix = tracker.Fix(latitude=v["latitude"], longitude=v["longitude"], at=row.observed_at,
                      moving=bool(v.get("moving")), speed_kph=v.get("speed_kph"),
                      place=None if v.get("place_near") else v.get("place"), address=v.get("address"),
                      timezone=v.get("timezone"))
    changes = await tracker.record(db, fix, track_min_km=s.track_min_km, stop_radius_km=s.stop_radius_km,
                                   stop_after_minutes=s.stop_after_minutes, match_miles=s.stay_match_miles)
    if set(changes) - {"track"}:
        emit(db, "trips.updated", {"changes": changes})
    elif changes:
        emit(db, "trips.track", {})
    await db.commit()
    return changes


async def sync_names(db: AsyncSession, miles: float) -> None:
    changed = await names.sync(db, miles)
    if changed:
        emit(db, "trips.updated", {"changes": ["renamed"]})


async def run_job(ctx: JobContext) -> None:
    s = TripSettings.model_validate(ctx.settings)
    async with database.session() as session:
        try:
            if s.auto_log:
                await check(session, s)
            await sync_names(session, s.stay_match_miles)
            await session.commit()
        except Exception:  # noqa: BLE001 - logged; the next run tries again
            await session.rollback()
            log.exception("trip log update failed")


async def run_route_weather(ctx: JobContext) -> None:
    s = TripSettings.model_validate(ctx.settings)
    if not s.route_weather or ctx.registry is None:
        return
    async with database.session() as session:
        try:
            await route_weather.step(session, ctx.registry, s)
            await session.commit()
        except Exception:  # noqa: BLE001 - logged; the next run tries again
            await session.rollback()
            log.exception("route weather failed")


async def _on_stay_changed(event: Any, db: AsyncSession) -> None:
    """A stay was added, edited or cancelled: its place in the trip log follows at once. The dispatcher commits."""
    row = await db.get(ModuleState, "trips")  # event handlers are not given the registry
    await sync_names(db, TripSettings.model_validate((row.settings if row else None) or {}).stay_match_miles)


# ---- API models ----------------------------------------------------------------------------
class StopIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    arrived_at: datetime
    departed_at: datetime | None = None
    notes: str = Field("", max_length=4000)
    # Share the name with the stay at this spot. False keeps a separate name; None leaves the choice as it was.
    sync_stay: bool | None = None

    @model_validator(mode="after")
    def _times(self):
        if self.arrived_at.tzinfo is None or (self.departed_at and self.departed_at.tzinfo is None):
            raise ValueError("Times need a time zone.")
        if self.departed_at is not None and self.departed_at <= self.arrived_at:
            raise ValueError("Departure must be after arrival.")
        return self


class StopOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    latitude: float
    longitude: float
    arrived_at: datetime
    departed_at: datetime | None
    current: bool
    hours: float
    nights: int
    source: str
    stay_id: uuid.UUID | None
    separate_name: bool
    address: dict[str, Any]
    notes: str


def stop_out(s: TripStop, now: datetime) -> StopOut:
    end = s.departed_at or now
    nights = max(0, (end.date() - s.arrived_at.astimezone(end.tzinfo).date()).days)
    return StopOut(id=s.id, name=s.name, latitude=s.latitude, longitude=s.longitude, arrived_at=s.arrived_at,
                   departed_at=s.departed_at, current=s.departed_at is None,
                   hours=round((end - s.arrived_at).total_seconds() / 3600, 1), nights=nights, source=s.source,
                   stay_id=s.stay_id, separate_name=bool((s.extra or {}).get("separate")), address=s.address or {}, notes=s.notes)


def _thin(points: list[list[float]]) -> list[list[float]]:
    if len(points) <= MAX_POINTS_PER_LEG:
        return points
    step = len(points) / MAX_POINTS_PER_LEG
    return [points[int(i * step)] for i in range(MAX_POINTS_PER_LEG)] + [points[-1]]


def _length(line: list[list[float]]) -> float:
    return sum(tracker.km(a[0], a[1], b[0], b[1]) for a, b in zip(line, line[1:]))


def _p(lat: float, lon: float) -> list[float]:
    return [round(lat, 5), round(lon, 5)]


def build_legs(stops: list[TripStop], points: list[TrackPoint], use_track: bool,
               current: dict | None) -> list[dict]:
    """Legs between consecutive stops (oldest first), plus the drive in progress, if any."""
    legs = []
    for a, b in zip(stops, stops[1:]):
        start = a.departed_at or a.arrived_at
        mid = [_p(p.latitude, p.longitude) for p in points if start <= p.observed_at <= b.arrived_at] if use_track else []
        line = [_p(a.latitude, a.longitude), *mid, _p(b.latitude, b.longitude)]
        legs.append({
            "from_id": str(a.id), "to_id": str(b.id), "departed_at": a.departed_at, "arrived_at": b.arrived_at,
            "kind": "track" if mid else "straight", "distance_km": round(_length(line), 1),
            "hours": round((b.arrived_at - start).total_seconds() / 3600, 1) if a.departed_at else None,
            "points": _thin(line),
        })
    last = stops[-1] if stops else None
    if current and last is not None and last.departed_at is not None:
        mid = [_p(p.latitude, p.longitude) for p in points if p.observed_at >= last.departed_at] if use_track else []
        line = [_p(last.latitude, last.longitude), *mid, _p(current["latitude"], current["longitude"])]
        legs.append({
            "from_id": str(last.id), "to_id": None, "departed_at": last.departed_at, "arrived_at": None,
            "kind": "track" if mid else "straight", "distance_km": round(_length(line), 1), "hours": None,
            "points": _thin(line), "in_progress": True,
        })
    return legs


def _rest_of(road: list[list[float]], here: list[float]) -> list[list[float]]:
    """The road from here on: what was driven since the route was looked up is left out."""
    near = min(range(len(road)), key=lambda i: tracker.km(road[i][0], road[i][1], here[0], here[1]))
    return [here, *road[near + 1:]] if near < len(road) - 1 else [here, road[-1]]


router = APIRouter(prefix="/api/trips", tags=["trips"])
Adult = Depends(require_role(Role.adult))


@router.get("/overview")
async def overview(request: Request, days: int | None = Query(None, ge=0, le=3650),
                   _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Everything the map and the trip log need in one call."""
    s = settings_of(request)
    now = datetime.now(UTC)
    days = s.map_days if days is None else days
    since = now - timedelta(days=days) if days else None

    q = select(TripStop).order_by(TripStop.arrived_at)
    if since is not None:
        q = q.where((TripStop.departed_at.is_(None)) | (TripStop.departed_at >= since) | (TripStop.arrived_at >= since))
    stops = list((await db.execute(q)).scalars().all())
    pq = select(TrackPoint).order_by(TrackPoint.observed_at)
    if stops:
        pq = pq.where(TrackPoint.observed_at >= (stops[0].departed_at or stops[0].arrived_at))
    elif since is not None:
        pq = pq.where(TrackPoint.observed_at >= since)
    points = list((await db.execute(pq)).scalars().all()) if s.route_lines == "track" else []

    row = (await telemetry.latest(db, [LOCATION])).get(LOCATION)
    loc = telemetry.view(LOCATION, row)
    current = None
    if loc.status in ("live", "stale") and isinstance(loc.value, dict) and loc.value.get("latitude") is not None:
        current = {"latitude": loc.value["latitude"], "longitude": loc.value["longitude"], "status": loc.status,
                   "moving": bool(loc.value.get("moving")), "place": loc.value.get("place"), "observed_at": loc.observed_at}

    legs = build_legs(stops, points, s.route_lines == "track", current)

    planned: list[dict] = []
    if s.show_planned and request.app.state.registry.is_enabled("reservations"):
        rows = (await db.execute(select(Stay).where(
            Stay.cancelled_at.is_(None), Stay.latitude.is_not(None), Stay.departure_date >= date.today() - timedelta(days=1))
            .order_by(Stay.arrival_date))).scalars().all()
        linked = {st.stay_id for st in stops if st.stay_id}
        for st in rows:
            o = stay_out(st, now)
            if o.phase == "past" or st.id in linked:
                continue
            planned.append({"id": str(st.id), "name": st.name, "latitude": st.latitude, "longitude": st.longitude,
                            "arrival_date": st.arrival_date, "departure_date": st.departure_date, "nights": o.nights,
                            "phase": o.phase})
        origin = current or (
            {"latitude": stops[-1].latitude, "longitude": stops[-1].longitude} if stops else None)
        chain = ([origin] if origin else []) + planned
        road = await route_weather.stored(db) if s.route_weather and current else None
        for a, b in zip(chain, chain[1:]):
            line = [_p(a["latitude"], a["longitude"]), _p(b["latitude"], b["longitude"])]
            if (road and road["stay_id"] == b["id"] and road["end"] == [b["latitude"], b["longitude"]]
                    and (a is current or tracker.km(*road["start"], *line[0]) <= route_weather.AT_STAY_KM)):
                line = _rest_of(road["line"], line[0])  # the road, when it was looked up for the route weather
            legs.append({"from_id": a.get("id"), "to_id": b["id"], "departed_at": None, "arrived_at": None,
                         "kind": "planned", "distance_km": round(_length(line), 1), "hours": None, "points": line})

    out = [stop_out(st, now) for st in stops]
    driven = [leg for leg in legs if leg["kind"] != "planned"]
    return {
        "map": {"tile_url": s.tile_url, "attribution": s.tile_attribution, "max_zoom": s.tile_max_zoom,
                "dark_tiles": s.dark_tiles},
        "days": days,
        "stops": out,
        "legs": legs,
        "planned": planned,
        "current": current,
        "totals": {"places": len({(round(st.latitude, 2), round(st.longitude, 2)) for st in stops}),
                   "stops": len(stops), "nights": sum(o.nights for o in out),
                   "distance_km": round(sum(leg["distance_km"] for leg in driven), 1)},
    }


async def _get(db: AsyncSession, stop_id: uuid.UUID) -> TripStop:
    s = await db.get(TripStop, stop_id)
    if s is None:
        raise HTTPException(404, "Place not found")
    return s


@router.get("/by-stay")
async def by_stay(_: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict[str, dict]:
    """For each stay the RV has been at: when it really arrived and left, as the GPS saw it."""
    out: dict[str, dict] = {}
    for p in (await db.execute(select(TripStop).where(TripStop.stay_id.is_not(None)).order_by(TripStop.arrived_at))).scalars():
        seen = out.setdefault(str(p.stay_id), {"arrived_at": p.arrived_at})
        seen.update(place_id=str(p.id), departed_at=p.departed_at, current=p.departed_at is None)
    return out


async def _save(db: AsyncSession, request: Request, s: TripStop, sync_stay: bool | None) -> None:
    extra = {**(s.extra or {}), "unnamed": False}
    if sync_stay is not None:
        extra["separate"] = not sync_stay
    if extra.get("separate"):
        s.stay_id = None
        extra.pop("stay_name", None)
        extra.pop("own_name", None)
    s.extra = extra
    await db.flush()
    await names.sync(db, settings_of(request).stay_match_miles)


@router.post("/stops", response_model=StopOut, status_code=201)
async def add_stop(body: StopIn, request: Request, user: User = Adult, db: AsyncSession = Depends(get_db)):
    s = TripStop(id=uuid.uuid4(), **body.model_dump(exclude={"sync_stay"}), source="manual", address={}, extra={})
    db.add(s)
    await _save(db, request, s, body.sync_stay)
    audit.record(db, "trips.stop_add", actor_id=user.id, target=str(s.id))
    emit(db, "trips.updated", {"id": str(s.id)})
    await db.commit()
    return stop_out(s, datetime.now(UTC))


@router.put("/stops/{stop_id}", response_model=StopOut)
async def update_stop(stop_id: uuid.UUID, body: StopIn, request: Request, user: User = Adult, db: AsyncSession = Depends(get_db)):
    s = await _get(db, stop_id)
    linked = await db.get(Stay, s.stay_id) if s.stay_id else None
    for k, v in body.model_dump(exclude={"sync_stay", "name"}).items():
        setattr(s, k, v)
    if body.name != s.name:
        extra = {**(s.extra or {}), "typed": True}
        # One name for both: the stay follows, unless this edit also moved the place away from it.
        if (linked is not None and body.sync_stay is not False
                and names.match([s], [linked], datetime.now(UTC), settings_of(request).stay_match_miles)):
            linked.name = extra["stay_name"] = body.name
            audit.record(db, "reservation.update", actor_id=user.id, target=str(linked.id), detail={"renamed_from": "trips"})
            emit(db, "reservation.updated", {"id": str(linked.id)})
        s.name, s.extra = body.name, extra
    await _save(db, request, s, body.sync_stay)
    audit.record(db, "trips.stop_update", actor_id=user.id, target=str(s.id))
    emit(db, "trips.updated", {"id": str(s.id)})
    await db.commit()
    await db.refresh(s)
    return stop_out(s, datetime.now(UTC))


@router.delete("/stops/{stop_id}", status_code=204)
async def delete_stop(stop_id: uuid.UUID, user: User = Adult, db: AsyncSession = Depends(get_db)) -> None:
    s = await _get(db, stop_id)
    await db.delete(s)
    audit.record(db, "trips.stop_delete", actor_id=user.id, target=str(stop_id))
    emit(db, "trips.updated", {"id": str(stop_id)})
    await db.commit()


# ---- weather along the route -----------------------------------------------------------------
class RouteCheckIn(BaseModel):
    """leave_at: a new leaving time. reset: back to the time RVCC works out by itself. Neither: just look again."""

    leave_at: datetime | None = None
    reset: bool = False

    @field_validator("leave_at")
    @classmethod
    def _zone(cls, v: datetime | None) -> datetime | None:
        if v is not None and v.tzinfo is None:
            raise ValueError("The time needs a time zone.")
        return v


@router.get("/route-weather")
async def get_route_weather(request: Request, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    return await route_weather.view(db, request.app.state.registry, settings_of(request))


@router.post("/route-weather/check")
async def check_route_weather(body: RouteCheckIn, request: Request, _: User = Adult, db: AsyncSession = Depends(get_db)) -> dict:
    """Look again now, for example with another leaving time. Also for a trip in the coming days."""
    s, reg = settings_of(request), request.app.state.registry
    if not s.route_weather:
        raise HTTPException(409, "Route weather is turned off in the settings of the Trips module.")
    try:
        await route_weather.refresh(db, reg, s, telemetry.now(), leave=body.leave_at, reset=body.reset)
    except AdapterError as exc:
        raise HTTPException(502, str(exc)) from None
    return await route_weather.view(db, reg, s)


DEMO_STOPS = [  # fictional names along a real-looking route; clearly marked as demos
    ("Demo: Hill Country RV Resort", 30.0852, -97.8403, 40, 33),
    ("Demo: Big Bend overlook", 29.2498, -103.2502, 32, 27),
    ("Demo: White Sands camp", 32.7797, -106.1717, 26, 22),
    ("Demo: Red Rock RV Park", 35.0844, -106.6504, 21, 14),
]


@router.post("/demo", response_model=list[StopOut], status_code=201)
async def add_demo(user: User = Depends(require_role(Role.admin)), db: AsyncSession = Depends(get_db),
                   _demo: None = Depends(require_demo_mode)):
    """A few sample places in the past, to see the map before real trips are logged."""
    now = datetime.now(UTC)
    made = []
    for name, lat, lon, arrived_days, left_days in DEMO_STOPS:
        s = TripStop(id=uuid.uuid4(), name=name, latitude=lat, longitude=lon, arrived_at=now - timedelta(days=arrived_days),
                     departed_at=now - timedelta(days=left_days), source="demo", address={}, notes="", extra={})
        db.add(s)
        made.append(s)
    emit(db, "trips.updated", {"demo": True})
    await db.commit()
    return [stop_out(s, now) for s in made]


@router.delete("/demo", status_code=204)
async def remove_demo(user: User = Depends(require_role(Role.admin)), db: AsyncSession = Depends(get_db)) -> None:
    await db.execute(delete(TripStop).where(TripStop.source == "demo"))
    emit(db, "trips.updated", {"demo": False})
    await db.commit()


manifest = ModuleManifest(
    id="trips", name="Trips", version="0.8.0",
    description="Places stayed and the routes between them on a map, logged from the GPS automatically.",
    depends_on=("location",), settings_model=TripSettings,
    nav=[NavEntry(id="trips.map", label="Trips", path="/trips", icon="map")],
    cards=[CardSpec(id="trips.map", title="Trip map", default_order=45)],
    router=router, jobs=[JobSpec(name="track", interval_seconds=60, run=run_job, interval_setting="check_seconds"),
                         JobSpec(name="route_weather", interval_seconds=60, run=run_route_weather)],
    event_handlers={"reservation.updated": _on_stay_changed},
)
