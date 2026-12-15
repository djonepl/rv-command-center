"""Starlink: dish connection state, latency, speed, obstructions, alerts and (optionally) GPS.

Read-only. Providers: simulated (demo) and dish (the dish's local gRPC API).

Besides the starlink.status value, each poll writes plain numbers (download, upload, latency,
power draw and data used since the last poll) so the telemetry history can chart them and add
up data use. That history is kept for 7 days like all telemetry history.
"""

import random
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import text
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
# Numeric series for charts: entity id -> key in the status value.
SERIES = {"starlink.down_mbps": "down_mbps", "starlink.up_mbps": "up_mbps", "starlink.latency_ms": "latency_ms",
          "starlink.power_w": "power_w"}
USAGE = {"starlink.download_mb": "download_mb", "starlink.upload_mb": "upload_mb"}


class StarlinkSettings(BaseModel):
    provider: Literal["simulated", "dish"] = Field("simulated", title="Provider")
    address: str = Field(dish.DEFAULT_TARGET, title="Dish address (host:port)")
    share_location: bool = Field(True, title="Use the dish's GPS for the RV location")
    poll_seconds: int = Field(15, ge=5, le=3600, title="Update every (seconds)")


def _simulated(poll_seconds: int = 15) -> dict:
    down, up = round(random.uniform(80, 220), 1), round(random.uniform(8, 25), 1)
    return {
        "state": "CONNECTED", "connected": True, "latency_ms": round(random.uniform(28, 55), 1),
        "drop_rate": round(random.uniform(0, 0.01), 3), "down_mbps": down,
        "up_mbps": up, "obstructed_pct": 0.4, "currently_obstructed": False,
        "uptime_s": 86400, "software_version": "demo", "gps_sats": 12, "alerts": [], "update_pending": False,
        "obstruction_interval_s": None, "obstruction_duration_s": None, "hardware_version": "demo",
        "azimuth_deg": 12, "elevation_deg": 64, "gps_ready": True, "snr_ok": True,
        "power_w": round(random.uniform(45, 70), 1),
        # Real traffic is far below the speed the dish could carry; a few percent of it is typical.
        "download_mb": round(down * 0.03 * poll_seconds / 8, 2), "upload_mb": round(up * 0.03 * poll_seconds / 8, 2),
    }


def series_readings(value: dict, source: str, fresh: int) -> list[telemetry.Reading]:
    """The plain numbers in a status value, as their own readings (kept in history for charts)."""
    out = []
    for entity, key in {**SERIES, **USAGE}.items():
        v = value.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out.append(telemetry.Reading(entity, float(v), source=source, freshness_seconds=fresh))
    return out


async def poll(ctx: JobContext, _: AsyncSession) -> list[telemetry.Reading]:
    s = StarlinkSettings.model_validate(ctx.settings)
    fresh = max(60, s.poll_seconds * 4)
    if s.provider == "simulated":
        v = _simulated(s.poll_seconds)
        return [telemetry.Reading(ENTITY, v, freshness_seconds=fresh), *series_readings(v, telemetry.SIMULATED, fresh)]
    raw = await dish.read(s.address, want_location=s.share_location)
    v = dish.summarize(raw)
    out = [telemetry.Reading(ENTITY, v, source="starlink", freshness_seconds=fresh,
                             raw={"status": _jsonable(raw.get("status"))}),
           *series_readings(v, "starlink", fresh)]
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


BUCKETS = 96  # points per chart


@router.get("/history")
async def history(hours: int = Query(24, ge=1, le=24 * 7), _=Depends(current_user),
                  db: AsyncSession = Depends(get_db)) -> dict:
    """Speed, latency and power over time (average and peak per bucket), and data used."""
    bucket = max(60, hours * 3600 // BUCKETS)
    since = telemetry.now() - timedelta(hours=hours)
    rows = (await db.execute(text(
        "SELECT entity_id, to_timestamp(floor(extract(epoch FROM observed_at) / :b) * :b) AS t, "
        "avg(value), max(value) FROM cc_reading_history "
        "WHERE entity_id = ANY(:ids) AND observed_at >= :since GROUP BY 1, 2 ORDER BY 2"),
        {"b": bucket, "ids": list(SERIES), "since": since})).all()
    points: dict[str, dict] = {}
    for entity, t, avg, peak in rows:
        p = points.setdefault(t.isoformat(), {"t": t.isoformat()})
        key = SERIES[entity]
        p[key] = round(avg, 1)
        if key in ("down_mbps", "up_mbps"):
            p[key.replace("_mbps", "_peak")] = round(peak, 1)
    totals = (await db.execute(text(
        "SELECT entity_id, sum(value) FILTER (WHERE observed_at >= :day), sum(value), count(*) "
        "FROM cc_reading_history WHERE entity_id = ANY(:ids) AND observed_at >= :week GROUP BY 1"),
        {"ids": list(USAGE), "day": telemetry.now() - timedelta(hours=24),
         "week": telemetry.now() - timedelta(days=7)})).all()
    usage = {USAGE[e].replace("_mb", ""): {"day_gb": round((d or 0) / 1000, 2), "week_gb": round((w or 0) / 1000, 2)}
             for e, d, w, _n in totals}

    def stat(key: str) -> dict | None:
        vals = [p[key] for p in points.values() if key in p]
        return {"avg": round(sum(vals) / len(vals), 1), "min": min(vals), "max": max(vals)} if vals else None

    peak_down = [p["down_peak"] for p in points.values() if "down_peak" in p]
    return {"hours": hours, "bucket_seconds": bucket, "points": list(points.values()),
            "summary": {"down": stat("down_mbps"), "up": stat("up_mbps"), "latency": stat("latency_ms"),
                        "power": stat("power_w"), "peak_down": max(peak_down) if peak_down else None},
            "usage": usage or None}


manifest = ModuleManifest(
    id="starlink", name="Starlink", version="0.14.0",
    description="Dish status, speed and latency history, obstructions, power draw, data used and alerts. "
                "Can provide the RV's GPS location.",
    depends_on=("control_center",), settings_model=StarlinkSettings,
    cards=[CardSpec(id="starlink.card", title="Starlink", default_order=38)],
    router=router, jobs=[polling_job("starlink", poll, 15)], test_connection=test_connection,
)
