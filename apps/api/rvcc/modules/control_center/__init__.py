"""Application 1: RV Control Center. At-a-glance RV status. Read-only: it never operates equipment.

Owns the telemetry store, configurable equipment, dashboard layouts and alerts storage.
Provider modules (location, weather, reservations, network, power, rv_sensors, alerts)
depend on it and add their own dashboard cards.
"""

from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator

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
    tv_backgrounds_url: str = Field("", max_length=300, title="TV ambient pictures: folder address (optional)",
                                    description="For example http://apps.home/backgrounds/ with a manifest.json in it. "
                                                "Empty = the built-in picture. See docs/TV-MODE.md.")

    @field_validator("tv_backgrounds_url")
    @classmethod
    def _backgrounds(cls, v: str) -> str:
        """Every signed-in screen can read this address, so it must not carry a password or key."""
        v = v.strip()
        if not v:
            return ""
        if v.startswith("/") and not v.startswith("//"):
            u = urlsplit("http://rvcc" + v)  # a folder on RVCC's own address
        else:
            try:
                u = urlsplit(v)
                bad = u.scheme not in ("http", "https") or not u.hostname
            except ValueError:
                bad = True
            if bad:
                raise ValueError("Use an address such as http://apps.home/backgrounds/ or /backgrounds/.")
        if u.username or u.password or u.query or u.fragment:
            raise ValueError("Leave out user names, passwords and anything after ? or #.")
        return v if v.endswith("/") else v + "/"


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
