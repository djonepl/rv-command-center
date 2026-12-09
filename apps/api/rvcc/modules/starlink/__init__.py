"""Starlink: dish connection state, latency, speed, obstructions, alerts and (optionally) GPS.

Read-only. Providers: simulated (demo) and dish (the dish's local gRPC API).
"""

import random
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters import AdapterError
from rvcc.adapters import starlink as dish
from rvcc.core.contract import CardSpec, JobContext, ModuleManifest, TestResult
from rvcc.core.deps import current_user
from rvcc.db import get_db
from rvcc.modules.control_center import telemetry
from rvcc.modules.control_center.providers import polling_job

ENTITY = "starlink.status"
LOCATION = "starlink.location"


class StarlinkSettings(BaseModel):
    provider: Literal["simulated", "dish"] = Field("simulated", title="Provider")
    address: str = Field(dish.DEFAULT_TARGET, title="Dish address (host:port)")
    share_location: bool = Field(True, title="Use the dish's GPS for the RV location")
    poll_seconds: int = Field(15, ge=5, le=3600, title="Update every (seconds)")


def _simulated() -> dict:
    return {
        "state": "CONNECTED", "connected": True, "latency_ms": round(random.uniform(28, 55), 1),
        "drop_rate": round(random.uniform(0, 0.01), 3), "down_mbps": round(random.uniform(80, 220), 1),
        "up_mbps": round(random.uniform(8, 25), 1), "obstructed_pct": 0.4, "currently_obstructed": False,
        "uptime_s": 86400, "software_version": "demo", "gps_sats": 12, "alerts": [], "update_pending": False,
        "obstruction_interval_s": None,
    }


async def poll(ctx: JobContext, _: AsyncSession) -> list[telemetry.Reading]:
    s = StarlinkSettings.model_validate(ctx.settings)
    fresh = max(60, s.poll_seconds * 4)
    if s.provider == "simulated":
        return [telemetry.Reading(ENTITY, _simulated(), freshness_seconds=fresh)]
    raw = await dish.read(s.address, want_location=s.share_location)
    out = [telemetry.Reading(ENTITY, dish.summarize(raw), source="starlink", freshness_seconds=fresh,
                             raw={"status": _jsonable(raw.get("status"))})]
    loc = dish.location_of(raw)
    if s.share_location and loc:
        out.append(telemetry.Reading(LOCATION, loc, source="starlink", freshness_seconds=fresh))
    return out


def _jsonable(d):
    if not isinstance(d, dict):
        return None
    return {k: v for k, v in d.items() if isinstance(v, (str, int, float, bool)) or v is None}


async def test_connection(settings: dict) -> TestResult:
    s = StarlinkSettings.model_validate(settings)
    if s.provider == "simulated":
        return TestResult(True, "Simulated. Choose the dish provider to read your Starlink.")
    try:
        raw = await dish.read(s.address, want_location=True)
    except AdapterError as exc:
        return TestResult(False, str(exc))
    v = dish.summarize(raw)
    gps = "GPS shared" if dish.location_of(raw) else \
        "no GPS (turn on 'Allow access on local network' in the Starlink app)"
    return TestResult(True, f"{v['state']}, {v['latency_ms']} ms, firmware {v['software_version']}, {gps}.")


router = APIRouter(prefix="/api/starlink", tags=["starlink"])


@router.get("/current")
async def current(_=Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    row = (await telemetry.latest(db, [ENTITY])).get(ENTITY)
    v = telemetry.view(ENTITY, row)
    return {"status": v.status, "observed_at": v.observed_at, "source": v.source, **(v.value or {})}


manifest = ModuleManifest(
    id="starlink", name="Starlink", version="0.4.0",
    description="Dish status, latency, speed, obstructions and alerts. Can provide the RV's GPS location.",
    depends_on=("control_center",), settings_model=StarlinkSettings,
    cards=[CardSpec(id="starlink.card", title="Starlink", default_order=38)],
    router=router, jobs=[polling_job("starlink", poll, 15)], test_connection=test_connection,
)
