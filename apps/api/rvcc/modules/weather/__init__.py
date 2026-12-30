"""Weather: temperature, conditions, wind and gusts, forecast and severe weather alerts.

Weather alerts here are supplemental and never the only emergency warning.
Providers:
  simulated   demo values
  open_meteo  real weather from Open-Meteo at the RV's current position (the location module),
              or at fixed coordinates from settings; US severe weather alerts from the National
              Weather Service. The last answer is kept in the telemetry store, so the card shows
              it with its age while the RV is offline.
"""

import math
import random
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters import AdapterError
from rvcc.adapters import weather as wx
from rvcc.core.contract import CardSpec, JobContext, ModuleManifest, TestResult
from rvcc.core.deps import current_user
from rvcc.db import get_db
from rvcc.modules.control_center import telemetry
from rvcc.modules.control_center.providers import NotConfigured, polling_job

ENTITY = "weather.current"
CONDITIONS = ["Clear", "Partly cloudy", "Cloudy", "Light rain", "Windy", "Mostly clear", "Thunderstorm"]


LOCATION = "location.fix"


class WeatherSettings(BaseModel):
    provider: Literal["simulated", "open_meteo"] = Field("simulated", title="Provider")
    us_alerts: bool = Field(True, title="US severe weather alerts (National Weather Service)")
    fallback_latitude: float | None = Field(None, ge=-90, le=90, title="Latitude when there is no GPS position")
    fallback_longitude: float | None = Field(None, ge=-180, le=180, title="Longitude when there is no GPS position")
    open_meteo_url: str = Field(wx.OPEN_METEO_URL, title="Open-Meteo server")
    simulate_alert: bool = Field(False, title="Demo: show a sample severe weather alert")
    poll_seconds: int = Field(600, ge=60, le=86400, title="Update every (seconds)")


async def _position(s: WeatherSettings, db: AsyncSession) -> tuple[float, float, str | None]:
    """The RV's last known position (even a stale one beats nothing), else the fallback coordinates."""
    loc = (await telemetry.latest(db, [LOCATION])).get(LOCATION)
    v = loc.value if loc is not None and isinstance(loc.value, dict) else None
    if v and v.get("latitude") is not None and loc.source != telemetry.SIMULATED:
        return v["latitude"], v["longitude"], v.get("place")
    if s.fallback_latitude is not None and s.fallback_longitude is not None:
        return s.fallback_latitude, s.fallback_longitude, None
    raise NotConfigured("needs a position: set up the Location module, or enter fallback coordinates under Modules > Weather")


async def fetch(s: WeatherSettings, db: AsyncSession) -> list[telemetry.Reading]:
    lat, lon, place = await _position(s, db)
    value = await wx.forecast(lat, lon, base_url=s.open_meteo_url)
    observed = value.pop("observed_at", None)  # local model time; the reading uses the fetch time instead
    prev = (await telemetry.latest(db, [ENTITY])).get(ENTITY)
    alerts, alerts_ok = [], True
    if s.us_alerts:
        try:
            alerts = await wx.alerts(lat, lon)
        except AdapterError:
            # Keep the last known alerts rather than silently clearing a warning.
            alerts_ok = False
            if prev is not None and isinstance(prev.value, dict):
                alerts = prev.value.get("alerts") or []
    value.update(place=place, latitude=round(lat, 4), longitude=round(lon, 4), alerts=alerts,
                 alerts_ok=alerts_ok, model_time=observed)
    return [telemetry.Reading(ENTITY, value, source="open_meteo", freshness_seconds=max(3600, s.poll_seconds * 3))]


async def test_connection(settings: dict) -> TestResult:
    s = WeatherSettings.model_validate(settings)
    if s.provider != "open_meteo":
        return TestResult(True, "Simulated weather: nothing to connect to. Choose open_meteo for real weather.")
    from rvcc.db import db as database

    try:
        async with database.session() as session:
            lat, lon, place = await _position(s, session)
        v = await wx.forecast(lat, lon, base_url=s.open_meteo_url)
    except (NotConfigured, AdapterError) as exc:
        return TestResult(False, str(exc))
    where = place or f"{lat:.3f}, {lon:.3f}"
    return TestResult(True, f"{v['condition']}, {v['temperature_c']} °C at {where} ({v['timezone']}).")


async def poll(ctx: JobContext, db: AsyncSession) -> list[telemetry.Reading]:
    s = WeatherSettings.model_validate(ctx.settings)
    if s.provider == "open_meteo":
        # An AdapterError shows as module health; the last forecast stays on the card with its age.
        return await fetch(s, db)
    now = datetime.now(UTC)
    # Optional consumer: use the location module's fix when it exists.
    loc = (await telemetry.latest(db, [LOCATION])).get(LOCATION)
    place = (loc.value or {}).get("place") if loc and loc.value else None
    hour = now.hour + now.minute / 60
    temp = 16 + 8 * math.sin((hour - 9) / 24 * 2 * math.pi) + random.uniform(-0.3, 0.3)
    wind = max(0, 12 + random.uniform(-4, 4))
    forecast = []
    for d in range(0, 6):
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
        "gust_kph": round(wind * 1.6, 1), "thunder": CONDITIONS[now.hour // 5 % len(CONDITIONS)] == "Thunderstorm", "hourly": [], "today": forecast[0], "forecast": forecast[1:], "alerts": alerts,
    }, freshness_seconds=max(1800, s.poll_seconds * 3))]


router = APIRouter(prefix="/api/weather", tags=["weather"])


@router.get("/current")
async def current(_=Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    row = (await telemetry.latest(db, [ENTITY])).get(ENTITY)
    v = telemetry.view(ENTITY, row)
    return {"status": v.status, "observed_at": v.observed_at, "source": v.source, **(v.value or {})}


manifest = ModuleManifest(
    id="weather", name="Weather", version="0.5.0",
    description="Open-Meteo weather at the RV's position: temperature, forecast, wind and gusts, US severe weather alerts.",
    depends_on=("control_center",), settings_model=WeatherSettings,
    cards=[CardSpec(id="weather.card", title="Weather", default_order=20)],
    router=router, jobs=[polling_job("weather", poll, 600)], test_connection=test_connection,
)
