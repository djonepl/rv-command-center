"""Power: batteries, solar, shore power, loads, voltages and inverter/charger state.

Which of these exist is configured as equipment (Control Center > Equipment), never hardcoded.
Providers: simulated (demo). With the homeassistant provider, each item's Source key is a Home Assistant entity id.
"""

from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core.contract import CardSpec, JobContext, ModuleManifest
from rvcc.core.deps import current_user
from rvcc.db import get_db
from rvcc.modules.control_center import simulate, telemetry
from rvcc.modules.control_center.providers import equipment_for, polling_job
from rvcc.modules.control_center.routes import equipment_with_readings

MODULE = "power"


class PowerSettings(BaseModel):
    provider: Literal["simulated", "homeassistant"] = Field(
        "simulated", title="Provider",
        description="homeassistant reads each equipment item's Source key as a Home Assistant entity id.")
    poll_seconds: int = Field(10, ge=2, le=3600, title="Update every (seconds)")


async def poll(ctx: JobContext, session: AsyncSession) -> list[telemetry.Reading]:
    s = PowerSettings.model_validate(ctx.settings)
    if s.provider == "homeassistant":
        from rvcc.modules.homeassistant.equipment import readings_for

        return await readings_for(session, await equipment_for(session, MODULE), ctx.registry,
                                  freshness=max(900, s.poll_seconds * 4))
    at = telemetry.now()
    return [
        telemetry.Reading(e.id, simulate.value_for(e, at), simulate.unit_for(e), at,
                          freshness_seconds=max(60, s.poll_seconds * 4))
        for e in await equipment_for(session, MODULE)
    ]


router = APIRouter(prefix="/api/power", tags=["power"])


@router.get("/summary")
async def summary(request: Request, _=Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    items = await equipment_with_readings(db, MODULE, request)

    def total(role: str) -> float | None:
        vals = [i.reading.value for i in items
                if i.kind == "power" and i.config.get("role") == role and isinstance(i.reading.value, (int, float))]
        return sum(vals) if vals else None

    return {"equipment": items, "solar_w": total("solar"), "shore_w": total("shore"), "load_w": total("load")}


manifest = ModuleManifest(
    id=MODULE, name="Power", version="0.3.0",
    description="Batteries, solar, shore power, loads and inverter state.",
    depends_on=("control_center",), settings_model=PowerSettings,
    cards=[CardSpec(id="power.card", title="Power", default_order=10)],
    router=router, jobs=[polling_job(MODULE, poll, 10)],
)
