"""Network: active internet connection (WAN), failover, latency, loss, throughput, signal and data usage.

The active WAN must come from the router's routing/failover status, never a public IP lookup.
Providers: simulated (demo). Router-specific adapters arrive once the hardware is confirmed.
"""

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

ENTITY = "network.status"
_usage = {"gb": 0.0}


class NetworkSettings(BaseModel):
    provider: Literal["simulated"] = Field("simulated", title="Provider")
    wan_names: str = Field("Satellite, Cellular", title="Demo: connection names, in priority order (comma separated)")
    simulate_failover: bool = Field(False, title="Demo: simulate the primary connection failing")
    poll_seconds: int = Field(15, ge=5, le=3600, title="Update every (seconds)")


async def poll(ctx: JobContext, _: AsyncSession) -> list[telemetry.Reading]:
    s = NetworkSettings.model_validate(ctx.settings)
    names = [n.strip() for n in s.wan_names.split(",") if n.strip()] or ["WAN 1"]
    wans = []
    for i, name in enumerate(names):
        up = not (i == 0 and s.simulate_failover)
        cellular = "cell" in name.lower() or "lte" in name.lower() or "5g" in name.lower()
        wans.append({
            "name": name, "priority": i + 1, "state": "up" if up else "down",
            "latency_ms": round(random.uniform(25, 60) if i == 0 else random.uniform(45, 90)) if up else None,
            "loss_pct": round(random.uniform(0, 1.5), 1) if up else None,
            "down_mbps": round(random.uniform(120, 220) if i == 0 else random.uniform(20, 60)) if up else None,
            "up_mbps": round(random.uniform(15, 30) if i == 0 else random.uniform(5, 15)) if up else None,
            "signal_dbm": round(random.uniform(-95, -75)) if cellular and up else None,
        })
    active = next((w["name"] for w in wans if w["state"] == "up"), None)
    _usage["gb"] += random.uniform(0.001, 0.01)
    return [telemetry.Reading(ENTITY, {
        "active_wan": active, "failover_active": active is not None and active != names[0],
        "wans": wans, "usage_gb_month": round(_usage["gb"], 2),
    }, freshness_seconds=max(60, s.poll_seconds * 4))]


router = APIRouter(prefix="/api/network", tags=["network"])


@router.get("/current")
async def current(_=Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    row = (await telemetry.latest(db, [ENTITY])).get(ENTITY)
    v = telemetry.view(ENTITY, row)
    return {"status": v.status, "observed_at": v.observed_at, "source": v.source, **(v.value or {})}


manifest = ModuleManifest(
    id="network", name="Network / internet", version="0.3.0",
    description="Active connection, failover, latency, loss, speed, signal and data usage.",
    depends_on=("control_center",), settings_model=NetworkSettings,
    cards=[CardSpec(id="network.card", title="Internet", default_order=40)],
    router=router, jobs=[polling_job("network", poll, 15)],
)
