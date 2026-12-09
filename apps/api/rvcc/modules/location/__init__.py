"""Location: GPS position, place name, moving/stationary, time zone and last fix.

Providers:
  simulated  a fictional spot (demo)
  manual     coordinates typed in settings
  starlink   the Starlink dish's GPS (needs the starlink module and "Allow access on local
             network" in the Starlink app); falls back to the last phone fix
  phone      the last position sent from a phone with "Use this phone's location"
"""

import math
import random
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core import audit
from rvcc.core.contract import CardSpec, JobContext, ModuleManifest
from rvcc.core.deps import current_user, require_role
from rvcc.core.models import Role, User
from rvcc.db import get_db
from rvcc.modules.control_center import telemetry
from rvcc.modules.control_center.providers import polling_job

ENTITY = "location.fix"
PHONE = "location.phone"
STARLINK = "starlink.location"  # written by the starlink module
PHONE_FRESH_S = 30 * 86400  # a phone fix stays valid while parked; the card shows its age
MOVING_KPH = 5


class LocationSettings(BaseModel):
    provider: Literal["simulated", "manual", "starlink", "phone"] = Field("simulated", title="Provider")
    manual_place: str = Field("", title="Place name shown on the card (e.g. City, State)")
    manual_latitude: float | None = Field(None, ge=-90, le=90, title="Manual: latitude")
    manual_longitude: float | None = Field(None, ge=-180, le=180, title="Manual: longitude")
    timezone: str = Field("America/Chicago", title="Time zone (IANA name)")
    poll_seconds: int = Field(30, ge=5, le=3600, title="Update every (seconds)")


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
    moving, kph = _motion(prev, lat, lon, at) if source == "starlink" else (False, None)
    return telemetry.Reading(ENTITY, {
        "latitude": round(lat, 6), "longitude": round(lon, 6), "place": place or s.manual_place or None,
        "moving": moving, "speed_kph": kph if moving else 0, "heading": None, "timezone": s.timezone,
        "accuracy_m": accuracy,
    }, source=source, freshness_seconds=fresh, observed_at=at)


async def compute(s: LocationSettings, db: AsyncSession) -> list[telemetry.Reading]:
    rows = await telemetry.latest(db, [ENTITY, PHONE, STARLINK])
    if s.provider == "manual":
        if s.manual_latitude is None or s.manual_longitude is None:
            return []  # unconfigured until coordinates are entered
        return [_fix(s, s.manual_latitude, s.manual_longitude, source="manual", fresh=10 * 365 * 86400)]
    if s.provider in ("starlink", "phone"):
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


async def poll(ctx: JobContext, db: AsyncSession) -> list[telemetry.Reading]:
    return await compute(LocationSettings.model_validate(ctx.settings), db)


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
    if s.provider in ("phone", "starlink"):
        await telemetry.write(db, "location", await compute(s, db))


manifest = ModuleManifest(
    id="location", name="Location", version="0.4.0",
    description="Position from Starlink, a phone or typed coordinates; moving or parked; time zone.",
    depends_on=("control_center",), settings_model=LocationSettings,
    cards=[CardSpec(id="location.card", title="Location", default_order=10)],
    router=router, jobs=[polling_job("location", poll, 30)],
)
