"""Weather: temperature, conditions, wind and gusts, forecast and severe weather alerts.

Weather alerts here are supplemental and never the only emergency warning.
Providers: simulated (demo). Internet providers arrive in phase 4 and are cached for offline use.
"""

import math
import random
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core.contract import CardSpec, JobContext, ModuleManifest
from rvcc.core.deps import current_user
from rvcc.db import get_db
from rvcc.modules.control_center import telemetry
from rvcc.modules.control_center.providers import polling_job

ENTITY = "weather.current"
CONDITIONS = ["Clear", "Partly cloudy", "Cloudy", "Light rain", "Windy"]


class WeatherSettings(BaseModel):
    provider: Literal["simulated"] = Field("simulated", title="Provider")
    simulate_alert: bool = Field(False, title="Demo: show a sample severe weather alert")
    poll_seconds: int = Field(300, ge=30, le=86400, title="Update every (seconds)")


async def poll(ctx: JobContext, db: AsyncSession) -> list[telemetry.Reading]:
    s = WeatherSettings.model_validate(ctx.settings)
    now = datetime.now(UTC)
    # Optional consumer: use the location module's fix when it exists.
    loc = (await telemetry.latest(db, ["location.fix"])).get("location.fix")
    place = (loc.value or {}).get("place") if loc and loc.value else None
    hour = now.hour + now.minute / 60
    temp = 16 + 8 * math.sin((hour - 9) / 24 * 2 * math.pi) + random.uniform(-0.3, 0.3)
    wind = max(0, 12 + random.uniform(-4, 4))
    forecast = []
    for d in range(1, 4):
        day = (now + timedelta(days=d)).date().isoformat()
        hi = 20 + random.uniform(-4, 4)
        forecast.append({"date": day, "high_c": round(hi, 1), "low_c": round(hi - 10, 1),
                         "condition": CONDITIONS[(now.day + d) % len(CONDITIONS)], "precip_pct": random.choice([0, 10, 20, 60])})
    alerts = []
    if s.simulate_alert:
        alerts.append({"id": "demo-wind", "event": "Wind Advisory (demo)", "severity": "warning",
                       "headline": "Demo alert: gusts up to 45 mph this afternoon. Consider retracting awnings.",
                       "expires": (now + timedelta(hours=6)).isoformat()})
    return [telemetry.Reading(ENTITY, {
        "place": place, "temperature_c": round(temp, 1), "humidity_pct": round(45 + random.uniform(-5, 5)),
        "condition": CONDITIONS[now.hour // 5 % len(CONDITIONS)], "wind_kph": round(wind, 1),
        "gust_kph": round(wind * 1.6, 1), "forecast": forecast, "alerts": alerts,
    }, freshness_seconds=max(1800, s.poll_seconds * 3))]


router = APIRouter(prefix="/api/weather", tags=["weather"])


@router.get("/current")
async def current(_=Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    row = (await telemetry.latest(db, [ENTITY])).get(ENTITY)
    v = telemetry.view(ENTITY, row)
    return {"status": v.status, "observed_at": v.observed_at, "source": v.source, **(v.value or {})}


manifest = ModuleManifest(
    id="weather", name="Weather", version="0.3.0",
    description="Temperature, forecast, wind and gusts, and severe weather alerts (supplemental only).",
    depends_on=("control_center",), settings_model=WeatherSettings,
    cards=[CardSpec(id="weather.card", title="Weather", default_order=20)],
    router=router, jobs=[polling_job("weather", poll, 300)],
)
