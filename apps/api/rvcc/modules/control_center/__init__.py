"""Application 1: RV Control Center. At-a-glance RV status. Read-only: it never operates equipment.

Owns the telemetry store, configurable equipment, dashboard layouts and alerts storage.
Provider modules (location, weather, reservations, network, power, rv_sensors, alerts)
depend on it and add their own dashboard cards.
"""

from typing import Literal

from pydantic import BaseModel, Field

from rvcc.core.contract import JobContext, JobSpec, ModuleManifest, NavEntry
from rvcc.db import db as database

from . import models  # noqa: F401  (register tables)
from . import telemetry
from .routes import router


class ControlCenterSettings(BaseModel):
    units: Literal["imperial", "metric"] = Field("imperial", title="Units (°F, gal, mph or °C, L, km/h)")
    night_dim_start: int = Field(22, ge=0, le=23, title="Wall display: dim from hour (0-23)")
    night_dim_end: int = Field(7, ge=0, le=23, title="Wall display: dim until hour (0-23)")
    kiosk_return_seconds: int = Field(120, ge=15, le=3600, title="Wall display: return to dashboard after idle seconds")


async def _prune(ctx: JobContext) -> None:
    async with database.session() as session:
        await telemetry.prune(session)


manifest = ModuleManifest(
    id="control_center",
    name="Control Center",
    version="0.3.0",
    description="At-a-glance RV status: location, weather, stays, internet, power and sensors. Read-only.",
    is_app=True,
    settings_model=ControlCenterSettings,
    nav=[NavEntry(id="control_center.dashboard", label="Control Center", path="/control-center", icon="gauge")],
    router=router,
    jobs=[JobSpec(name="prune-history", interval_seconds=3600, run=_prune)],
)
