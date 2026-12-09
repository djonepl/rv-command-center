"""Wi-Fi (UniFi): access points online, clients per AP, uptime. Read-only, with an API key.

The controller can be self-hosted anywhere the RV server can reach (even off-site). When the
RV has no internet, an off-site controller is unreachable and the card shows stale data.
Providers: simulated (demo) and controller (UniFi Network 9.0+ Integration API).
"""

import random
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters import AdapterError
from rvcc.adapters import unifi as api
from rvcc.core.contract import CardSpec, JobContext, ModuleManifest, TestResult
from rvcc.core.deps import current_user
from rvcc.db import get_db
from rvcc.modules.control_center import telemetry
from rvcc.modules.control_center.providers import NotConfigured, polling_job

ENTITY = "unifi.status"


class UnifiSettings(BaseModel):
    provider: Literal["simulated", "controller"] = Field("simulated", title="Provider")
    url: str = Field("", title="Controller address (e.g. https://unifi.example.com:8443)")
    auth: Literal["api_key", "password"] = Field(
        "api_key", title="Sign in with (API key on UniFi Network 9+, or a view-only admin's username and password)")
    api_key: SecretStr | None = Field(None, title="API key")
    username: str = Field("", title="Username (view-only admin)")
    password: SecretStr | None = Field(None, title="Password")
    site: str = Field("default", title="Site name")
    verify_tls: bool = Field(False, title="Check the controller's certificate (turn off for self-signed)")
    poll_seconds: int = Field(60, ge=15, le=3600, title="Update every (seconds)")


def _simulated() -> dict:
    devices = [
        {"id": "demo-ap-1", "name": "Front AP", "model": "U6 Lite", "state": "online", "is_ap": True,
         "clients": random.randint(3, 8), "uptime_s": 3 * 86400, "cpu_pct": 7, "firmware": "demo"},
        {"id": "demo-ap-2", "name": "Rear AP", "model": "U6 Lite", "state": "online", "is_ap": True,
         "clients": random.randint(1, 5), "uptime_s": 3 * 86400, "cpu_pct": 5, "firmware": "demo"},
    ]
    total = sum(d["clients"] for d in devices)
    return {"devices": devices, "clients_total": total, "clients_wireless": total, "aps_online": 2, "aps_total": 2}


async def read_controller(s: UnifiSettings) -> dict:
    if not s.url:
        raise NotConfigured("enter the controller address under Modules > Wi-Fi (UniFi)")
    if s.auth == "password":
        return await _read_legacy(s)
    if not s.api_key or not s.api_key.get_secret_value():
        raise NotConfigured("enter the API key (or choose username and password) under Modules > Wi-Fi (UniFi)")
    c = api.UnifiClient(s.url, s.api_key.get_secret_value(), verify_tls=s.verify_tls)
    try:
        site = api.pick_site(await c.sites(), s.site)
        devices = await c.devices(site["id"])
        clients = await c.clients(site["id"])
        stats = {d["id"]: await c.device_stats(site["id"], d["id"]) for d in devices if d.get("id")}
    finally:
        await c.aclose()
    return api.summarize(devices, clients, stats) | {"site": site.get("name")}


async def _read_legacy(s: UnifiSettings) -> dict:
    if not s.username or not s.password or not s.password.get_secret_value():
        raise NotConfigured("enter the view-only admin's username and password under Modules > Wi-Fi (UniFi)")
    site = (s.site or "default").strip()
    c = api.LegacyUnifiClient(s.url, s.username, s.password.get_secret_value(), verify_tls=s.verify_tls)
    try:
        await c.login()
        devices, clients = await c.devices(site), await c.clients(site)
    finally:
        await c.aclose()
    return api.summarize_legacy(devices, clients) | {"site": site}


async def poll(ctx: JobContext, _: AsyncSession) -> list[telemetry.Reading]:
    s = UnifiSettings.model_validate(ctx.settings)
    fresh = max(180, s.poll_seconds * 4)
    if s.provider == "simulated":
        return [telemetry.Reading(ENTITY, _simulated(), freshness_seconds=fresh)]
    return [telemetry.Reading(ENTITY, await read_controller(s), source="unifi", freshness_seconds=fresh)]


async def test_connection(settings: dict) -> TestResult:
    s = UnifiSettings.model_validate(settings)
    if s.provider == "simulated":
        return TestResult(True, "Simulated. Choose the controller provider to read your UniFi controller.")
    try:
        v = await read_controller(s)
    except (NotConfigured, AdapterError) as exc:
        return TestResult(False, str(exc))
    return TestResult(True, f"Site {v.get('site')}: {v['aps_online']}/{v['aps_total']} access points online, "
                            f"{v['clients_total']} clients.")


router = APIRouter(prefix="/api/unifi", tags=["unifi"])


@router.get("/current")
async def current(_=Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    row = (await telemetry.latest(db, [ENTITY])).get(ENTITY)
    v = telemetry.view(ENTITY, row)
    return {"status": v.status, "observed_at": v.observed_at, "source": v.source, **(v.value or {})}


manifest = ModuleManifest(
    id="unifi", name="Wi-Fi (UniFi)", version="0.4.1",
    description="Access points online, clients per access point and uptime, from a UniFi controller.",
    depends_on=("control_center",), settings_model=UnifiSettings,
    cards=[CardSpec(id="unifi.card", title="Wi-Fi", default_order=42)],
    router=router, jobs=[polling_job("unifi", poll, 60)], test_connection=test_connection,
)
