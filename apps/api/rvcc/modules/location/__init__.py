"""Location: GPS position, place name, moving/stationary, time zone and last fix.

Providers:
  simulated  a fictional spot (demo)
  manual     coordinates typed in settings
  gpsd       a gpsd server, e.g. the GL-X3000 router's built-in GNSS; falls back to the last phone fix
  starlink   the Starlink dish's GPS (needs the starlink module and "Allow access on local
             network" in the Starlink app); falls back to the last phone fix
  phone      the last position sent from a phone with "Use this phone's location"

With internet, each new position is looked up once (adapters/geocode.py): place name, road,
county and state, local time zone, elevation, sunrise and sunset. The answer is cached in the
telemetry store and reused until the RV has moved, so the card keeps a nearby place name offline.
"""

import logging
import math
import random
import time
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters import AdapterError
from rvcc.adapters import geocode, gpsd
from rvcc.core import audit
from rvcc.core.contract import CardSpec, JobContext, ModuleManifest, TestResult
from rvcc.core.deps import current_user, require_role
from rvcc.core.models import Role, User
from rvcc.db import get_db
from rvcc.modules.control_center import telemetry
from rvcc.modules.control_center.providers import polling_job

from . import motion

log = logging.getLogger("rvcc.location")

ENTITY = "location.fix"
PLACE = "location.place"  # cache of the last online place lookup
PHONE = "location.phone"
STARLINK = "starlink.location"  # written by the starlink module
PHONE_FRESH_S = 30 * 86400  # a phone fix stays valid while parked; the card shows its age
MOVING_KPH = 5
PLACE_MAX_AGE = timedelta(days=30)  # look up again after this, even when parked
NEAR_FACTOR = 10  # a cached place within lookup_after_km x this is still shown, as "near"
LOOKUP_MIN_S = 60  # at most one lookup a minute (the public Nominatim allows one a second)
RETRY_AFTER_FAIL_S = 300

MAP_LINKS = {
    "google": "https://www.google.com/maps/search/?api=1&query={lat},{lon}",
    "apple": "https://maps.apple.com/?ll={lat},{lon}&q={lat},{lon}",
    "openstreetmap": "https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=14/{lat}/{lon}",
}


class LocationSettings(BaseModel):
    provider: Literal["simulated", "manual", "gpsd", "starlink", "phone"] = Field("simulated", title="Provider")
    gpsd_address: str = Field("192.168.8.1:2947", title="gpsd: address (router IP:port)")
    manual_place: str = Field("", title="Place name shown on the card (leave empty to look it up)")
    manual_latitude: float | None = Field(None, ge=-90, le=90, title="Manual: latitude")
    manual_longitude: float | None = Field(None, ge=-180, le=180, title="Manual: longitude")
    place_lookup: bool = Field(True, title="Look up place name, time zone and elevation online")
    lookup_after_km: float = Field(1.0, ge=0.1, le=50, title="Look up again after moving (km)")
    nominatim_url: str = Field(geocode.NOMINATIM_URL, title="Place lookup server (Nominatim)")
    timezone_from_location: bool = Field(True, title="Set the time zone from the position")
    timezone: str = Field("America/Chicago", title="Time zone when it can't be looked up (IANA name)")
    map_link: Literal["google", "apple", "openstreetmap"] = Field("google", title="Map link opens")
    poll_seconds: int = Field(30, ge=5, le=3600, title="Update every (seconds)")
    pause_while_moving: bool = Field(True, title="Pause automations while the RV is moving",
                                     description="Needs the position from the router's GPS or Starlink. Also holds outlet schedules and "
                                                 "the switching done by alert rules below critical. Alerts themselves keep working.")
    moving_resume_minutes: int = Field(5, ge=1, le=120, title="Automations start again after standing still for (minutes)")


def haversine_km(a: dict, b: dict) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (a["latitude"], a["longitude"], b["latitude"], b["longitude"]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def _motion(prev, lat: float, lon: float, at) -> tuple[bool, float | None]:
    if prev is None or not isinstance(prev.value, dict) or prev.value.get("latitude") is None:
        return False, None
    hours = (at - prev.observed_at).total_seconds() / 3600
    if hours <= 0 or hours > 1:
        return False, None
    kph = haversine_km(prev.value, {"latitude": lat, "longitude": lon}) / hours
    return kph >= MOVING_KPH, round(kph, 1)


def _fix(s: LocationSettings, lat: float, lon: float, *, source: str, fresh: int, accuracy=None, prev=None,
         observed_at=None, place=None) -> telemetry.Reading:
    at = observed_at or telemetry.now()
    moving, kph = _motion(prev, lat, lon, at) if source in ("starlink", "gpsd") else (False, None)
    return telemetry.Reading(ENTITY, {
        "latitude": round(lat, 6), "longitude": round(lon, 6), "place": place or s.manual_place or None,
        "moving": moving, "speed_kph": kph if moving else 0, "heading": None, "timezone": s.timezone,
        "accuracy_m": accuracy,
    }, source=source, freshness_seconds=fresh, observed_at=at)


async def compute(s: LocationSettings, db: AsyncSession, gps_fix: dict | None = None) -> list[telemetry.Reading]:
    rows = await telemetry.latest(db, [ENTITY, PHONE, STARLINK])
    if s.provider == "gpsd" and gps_fix:
        r = _fix(s, gps_fix["latitude"], gps_fix["longitude"], source="gpsd", fresh=max(120, s.poll_seconds * 4),
                 accuracy=gps_fix.get("accuracy_m"), prev=rows.get(ENTITY))
        if isinstance(gps_fix.get("altitude"), (int, float)):
            r.value.update(elevation_m=round(gps_fix["altitude"]), elevation_source="gps")
        if gps_fix.get("speed_kph") is not None:  # the receiver's own speed beats our estimate
            r.value.update(moving=gps_fix["speed_kph"] >= MOVING_KPH, speed_kph=gps_fix["speed_kph"],
                           heading=gps_fix.get("heading"))
        return [r]
    if s.provider == "manual":
        if s.manual_latitude is None or s.manual_longitude is None:
            return []  # unconfigured until coordinates are entered
        return [_fix(s, s.manual_latitude, s.manual_longitude, source="manual", fresh=10 * 365 * 86400)]
    if s.provider in ("starlink", "phone", "gpsd"):
        dish = rows.get(STARLINK)
        if s.provider == "starlink" and dish and telemetry.status_of(dish) == "live":
            v = dish.value
            return [_fix(s, v["latitude"], v["longitude"], source="starlink", fresh=max(120, s.poll_seconds * 4),
                         prev=rows.get(ENTITY), observed_at=dish.observed_at)]
        phone = rows.get(PHONE)
        if phone and isinstance(phone.value, dict):
            v = phone.value
            return [_fix(s, v["latitude"], v["longitude"], source="phone", fresh=PHONE_FRESH_S,
                         accuracy=v.get("accuracy_m"), observed_at=phone.observed_at)]
        return []  # nothing yet: the card says "not set up" (or stale, once there was a fix)
    # Simulated: a fictional spot with small GPS jitter.
    return [telemetry.Reading(ENTITY, {
        "latitude": round(39.5 + random.uniform(-0.00005, 0.00005), 6),
        "longitude": round(-98.35 + random.uniform(-0.00005, 0.00005), 6),
        "place": "Demo location", "moving": False, "speed_kph": 0,
        "heading": None, "timezone": s.timezone, "accuracy_m": round(3 + 2 * abs(math.sin(random.random())), 1),
    }, freshness_seconds=max(120, s.poll_seconds * 4))]


def map_url(kind: str, lat: float, lon: float) -> str:
    return MAP_LINKS.get(kind, MAP_LINKS["google"]).format(lat=f"{lat:.6f}", lon=f"{lon:.6f}")


_lookup = {"at": 0.0, "failed": False}  # throttle for online lookups (per process)


async def _look_up(s: LocationSettings, lat: float, lon: float, previous: dict | None) -> dict | None:
    """Ask the internet services about a position. None when neither answered."""
    _lookup["at"] = time.monotonic()
    place = ctx = None
    try:
        place = await geocode.reverse(lat, lon, base_url=s.nominatim_url)
    except Exception as exc:  # noqa: BLE001 - a place name is an extra; never fail the GPS reading for it
        log.info("place lookup failed: %s", exc)
    try:
        ctx = await geocode.context(lat, lon)
    except Exception as exc:  # noqa: BLE001
        log.info("time zone lookup failed: %s", exc)
    _lookup["failed"] = place is None or ctx is None
    if place is None and ctx is None:
        return None
    previous = previous or {}
    return {"latitude": lat, "longitude": lon,
            # Keep the other half of an older answer only when that answer was for this same spot.
            "place": place if place is not None else (previous.get("place") if previous.get("_same") else None),
            "context": ctx if ctx is not None else (previous.get("context") if previous.get("_same") else None)}


async def enrich(s: LocationSettings, db: AsyncSession, readings: list[telemetry.Reading]) -> list[telemetry.Reading]:
    """Add the map link, and the cached (or freshly looked up) place name, time zone and elevation."""
    fix = next((r for r in readings if r.entity_id == ENTITY and isinstance(r.value, dict)), None)
    if fix is None:
        return readings
    v = fix.value
    lat, lon = v["latitude"], v["longitude"]
    v["maps_url"] = map_url(s.map_link, lat, lon)
    if fix.source == telemetry.SIMULATED or not s.place_lookup:
        return readings

    row = (await telemetry.latest(db, [PLACE])).get(PLACE)
    cached = row.value if row is not None and isinstance(row.value, dict) else None
    dist = haversine_km(cached, v) if cached else None
    expired = row is None or telemetry.now() - row.observed_at > PLACE_MAX_AGE
    wait = RETRY_AFTER_FAIL_S if _lookup["failed"] else LOOKUP_MIN_S
    if (dist is None or dist >= s.lookup_after_km or expired) and time.monotonic() - _lookup["at"] >= wait:
        fresh = await _look_up(s, lat, lon, {**(cached or {}), "_same": dist is not None and dist < s.lookup_after_km})
        if fresh is not None:
            await telemetry.write(db, "location", [telemetry.Reading(
                PLACE, fresh, source="geocode", freshness_seconds=int(PLACE_MAX_AGE.total_seconds()))], broadcast=False)
            cached, dist = fresh, 0.0

    if not cached or dist is None or dist > s.lookup_after_km * NEAR_FACTOR:
        return readings  # nothing known about this area (yet): coordinates only
    place, ctx = cached.get("place") or {}, cached.get("context") or {}
    if place and not s.manual_place:
        v["place"] = place.get("spot") or place.get("label")
        v["address"] = {k: place.get(k) for k in (
            "label", "spot", "road", "locality", "county", "state", "state_code", "postcode", "country", "country_code")}
        v["place_near"] = dist >= s.lookup_after_km  # an older answer from a short distance away
    if ctx:
        if s.timezone_from_location and ctx.get("timezone"):
            v["timezone"] = ctx["timezone"]
            v["timezone_abbreviation"] = ctx.get("timezone_abbreviation")
        if v.get("elevation_m") is None and isinstance(ctx.get("elevation_m"), (int, float)):
            v.update(elevation_m=round(ctx["elevation_m"]), elevation_source="terrain")
        v["sunrise"], v["sunset"] = ctx.get("sunrise"), ctx.get("sunset")
    return readings


async def poll(ctx: JobContext, db: AsyncSession) -> list[telemetry.Reading]:
    s = LocationSettings.model_validate(ctx.settings)
    fix = None
    if s.provider == "gpsd":
        try:
            fix = await gpsd.read_fix(s.gpsd_address)
        except AdapterError:
            # No fix now. A recent GPS fix is left to go stale on its own (the card shows its age);
            # with no GPS fix yet, use the last phone position. The problem shows as module health.
            current = (await telemetry.latest(db, [ENTITY])).get(ENTITY)
            if current is None or current.source != "gpsd":
                await telemetry.write(db, "location", await enrich(s, db, await compute(s, db)))
            raise
    readings = await compute(s, db, fix)
    for r in readings:
        await motion.record(db, r)  # before the place lookup, which can take a while on the road
    return await enrich(s, db, readings)


async def test_connection(settings: dict) -> TestResult:
    s = LocationSettings.model_validate(settings)
    if s.provider != "gpsd":
        return TestResult(True, f"Provider {s.provider}: nothing to connect to. Choose gpsd to test a GPS receiver.")
    try:
        fix = await gpsd.read_fix(s.gpsd_address, timeout=15)
    except AdapterError as exc:
        return TestResult(False, str(exc))
    acc = f", ±{fix['accuracy_m']} m" if fix.get("accuracy_m") else ""
    msg = f"{'3D' if fix['mode'] == 3 else '2D'} fix at {fix['latitude']:.5f}, {fix['longitude']:.5f}{acc}."
    if s.place_lookup:
        try:
            place = await geocode.reverse(fix["latitude"], fix["longitude"], base_url=s.nominatim_url)
            msg += f" Place: {place.get('spot') or place.get('label')}."
        except Exception as exc:  # noqa: BLE001
            msg += f" Place lookup failed: {exc}"
    return TestResult(True, msg)


router = APIRouter(prefix="/api/location", tags=["location"])


@router.get("/current")
async def current(_=Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    row = (await telemetry.latest(db, [ENTITY])).get(ENTITY)
    v = telemetry.view(ENTITY, row)
    return {"status": v.status, "observed_at": v.observed_at, "source": v.source, **(v.value or {})}


class PhoneFix(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    accuracy_m: float | None = Field(None, ge=0)


@router.post("/phone", status_code=204)
async def set_from_phone(body: PhoneFix, request: Request, user: User = Depends(require_role(Role.adult)),
                         db: AsyncSession = Depends(get_db)) -> None:
    """Store a position sent by a phone's browser. Used when the provider is phone, or starlink without GPS."""
    await telemetry.write(db, "location", [telemetry.Reading(
        PHONE, body.model_dump(), source="phone", freshness_seconds=PHONE_FRESH_S)], broadcast=False)
    audit.record(db, "location.phone_fix", actor_id=user.id, target="location")
    await db.commit()
    s = LocationSettings.model_validate(request.app.state.registry.settings_for("location"))
    if s.provider in ("phone", "starlink", "gpsd"):
        current = (await telemetry.latest(db, [ENTITY])).get(ENTITY)
        if s.provider == "phone" or current is None or telemetry.status_of(current) != "live" or current.source == "phone":
            await telemetry.write(db, "location", await enrich(s, db, await compute(s, db)))


@router.get("/search")
async def search(request: Request, q: str = Query(min_length=3, max_length=200),
                 _: User = Depends(require_role(Role.adult))) -> list[dict]:
    """Find coordinates for an address or place name (for stays and places added by hand). Needs internet."""
    s = LocationSettings.model_validate(request.app.state.registry.settings_for("location"))
    try:
        return await geocode.search(q, base_url=s.nominatim_url)
    except AdapterError as exc:
        raise HTTPException(502, {"code": "lookup_failed", "message": str(exc)}) from exc


manifest = ModuleManifest(
    id="location", name="Location", version="0.5.0",
    description="Position from the router's GPS (gpsd), Starlink, a phone or typed coordinates; place name, time zone, map link.",
    depends_on=("control_center",), settings_model=LocationSettings,
    cards=[CardSpec(id="location.card", title="Location", default_order=10)],
    router=router, jobs=[polling_job("location", poll, 30)], test_connection=test_connection,
)
