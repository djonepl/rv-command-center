"""Location: GPS position, place name, moving/stationary, time zone and last fix.

Providers: simulated (demo), manual (typed coordinates). gpsd arrives with real hardware.
"""

import math
import random
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core.contract import CardSpec, JobContext, ModuleManifest
from rvcc.core.deps import current_user
from rvcc.db import get_db
from rvcc.modules.control_center import telemetry
from rvcc.modules.control_center.providers import polling_job

ENTITY = "location.fix"


class LocationSettings(BaseModel):
    provider: Literal["simulated", "manual"] = Field("simulated", title="Provider")
    manual_place: str = Field("", title="Manual: place name (e.g. City, State)")
    manual_latitude: float | None = Field(None, ge=-90, le=90, title="Manual: latitude")
    manual_longitude: float | None = Field(None, ge=-180, le=180, title="Manual: longitude")
    timezone: str = Field("America/Chicago", title="Time zone (IANA name)")
    poll_seconds: int = Field(30, ge=5, le=3600, title="Update every (seconds)")


async def poll(ctx: JobContext, _: AsyncSession) -> list[telemetry.Reading]:
    s = LocationSettings.model_validate(ctx.settings)
    if s.provider == "manual":
        if s.manual_latitude is None or s.manual_longitude is None:
            return []  # unconfigured until coordinates are entered
        return [telemetry.Reading(ENTITY, {
            "latitude": s.manual_latitude, "longitude": s.manual_longitude, "place": s.manual_place or None,
            "moving": False, "speed_kph": 0, "heading": None, "timezone": s.timezone, "accuracy_m": None,
        }, source="manual", freshness_seconds=10 * 365 * 86400)]
    # Simulated: a fictional spot with small GPS jitter.
    return [telemetry.Reading(ENTITY, {
        "latitude": round(39.5 + random.uniform(-0.00005, 0.00005), 6),
        "longitude": round(-98.35 + random.uniform(-0.00005, 0.00005), 6),
        "place": "Demo location", "moving": False, "speed_kph": 0,
        "heading": None, "timezone": s.timezone, "accuracy_m": round(3 + 2 * abs(math.sin(random.random())), 1),
    }, freshness_seconds=max(120, s.poll_seconds * 4))]


router = APIRouter(prefix="/api/location", tags=["location"])


@router.get("/current")
async def current(_=Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    row = (await telemetry.latest(db, [ENTITY])).get(ENTITY)
    v = telemetry.view(ENTITY, row)
    return {"status": v.status, "observed_at": v.observed_at, "source": v.source, **(v.value or {})}


manifest = ModuleManifest(
    id="location", name="Location", version="0.3.0",
    description="GPS position, place, moving or stationary, time zone and last fix.",
    depends_on=("control_center",), settings_model=LocationSettings,
    cards=[CardSpec(id="location.card", title="Location", default_order=10)],
    router=router, jobs=[polling_job("location", poll, 30)],
)
