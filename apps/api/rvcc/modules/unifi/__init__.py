"""Wi-Fi (UniFi): access points online, clients per AP, uptime. Read-only, with an API key.

The controller can be self-hosted anywhere the RV server can reach (even off-site). When the
RV has no internet, an off-site controller is unreachable and the card shows stale data.
Providers: simulated (demo) and controller (UniFi Network 9.0+ Integration API).

Nearby (presence): admins list devices by name and MAC address (a child's iPad, a phone). A
device counts as nearby while it is connected to the Wi-Fi, and for a short grace time after it
drops off, because phones leave Wi-Fi while they sleep. Nothing is hardcoded; the MAC addresses
are only shown to admins.
"""

import random
import re
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, SecretStr, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters import AdapterError
from rvcc.adapters import unifi as api
from rvcc.core.contract import CardSpec, JobContext, ModuleManifest, TestResult
from rvcc.core.deps import current_user, require_role
from rvcc.core.models import Role
from rvcc.db import get_db
from rvcc.modules.control_center import telemetry
from rvcc.modules.control_center.providers import NotConfigured, polling_job

ENTITY = "unifi.status"
_MAC = re.compile(r"^[0-9a-f]{12}$")


def normalize_mac(v: str) -> str:
    """'AA-BB-CC-DD-EE-FF', 'aabb.ccdd.eeff' or 'aa:bb:...' -> 'aa:bb:cc:dd:ee:ff'."""
    hexes = re.sub(r"[^0-9a-f]", "", str(v).lower())
    if not _MAC.match(hexes):
        raise ValueError(f"{v!r} is not a MAC address (12 hex digits, like a4:83:e7:12:34:56)")
    return ":".join(hexes[i:i + 2] for i in range(0, 12, 2))


class PresenceDevice(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)
    mac: str
    kind: Literal["phone", "tablet", "laptop", "watch", "other"] = "phone"

    @field_validator("mac")
    @classmethod
    def _mac(cls, v: str) -> str:
        return normalize_mac(v)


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
    presence: list[PresenceDevice] = Field(default_factory=list, max_length=40, title="Nearby devices")
    presence_grace_minutes: int = Field(
        10, ge=0, le=240, title="Keep a device Nearby after it leaves the Wi-Fi for (minutes)",
        description="Phones and tablets drop off Wi-Fi while they sleep. Turn off private (random) Wi-Fi "
                    "addresses for this network on the device, or its MAC address changes.")


DEMO_CLIENTS = [
    ("Kids iPad", "a4:83:e7:10:20:01", "Front AP"), ("Lukas iPhone", "f0:18:98:10:20:02", "Front AP"),
    ("Wall tablet", "3c:28:6d:10:20:03", "Front AP"), ("Living room TV", "b8:27:eb:10:20:04", "Rear AP"),
]


def _simulated_clients() -> list[dict]:
    return [{"mac": mac, "name": name, "ap": ap, "ip": f"10.100.0.{50 + i}", "signal_dbm": -50 - 4 * i,
             "wired": False} for i, (name, mac, ap) in enumerate(DEMO_CLIENTS)]


def _simulated() -> dict:
    devices = [
        {"id": "demo-ap-1", "name": "Front AP", "model": "U6 Lite", "state": "online", "is_ap": True,
         "clients": random.randint(3, 8), "uptime_s": 3 * 86400, "cpu_pct": 7, "firmware": "demo"},
        {"id": "demo-ap-2", "name": "Rear AP", "model": "U6 Lite", "state": "online", "is_ap": True,
         "clients": random.randint(1, 5), "uptime_s": 3 * 86400, "cpu_pct": 5, "firmware": "demo"},
    ]
    total = sum(d["clients"] for d in devices)
    return {"devices": devices, "clients_total": total, "clients_wireless": total, "aps_online": 2, "aps_total": 2}


async def read_controller(s: UnifiSettings) -> tuple[dict, list[dict]]:
    """(the unifi.status value, the connected clients normalised for presence)."""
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
    return api.summarize(devices, clients, stats) | {"site": site.get("name")}, api.client_list(devices, clients)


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
    return api.summarize_legacy(devices, clients) | {"site": site}, api.client_list_legacy(devices, clients)


def presence(devices: list[PresenceDevice], clients: list[dict], previous: list[dict] | None, now: datetime,
             grace_minutes: int) -> list[dict]:
    """Pure: who is nearby. A device stays nearby for the grace time after it was last connected."""
    by_mac = {c["mac"]: c for c in clients if c.get("mac")}
    before = {p.get("name"): p for p in previous or [] if isinstance(p, dict)}
    out = []
    for d in devices:
        c = by_mac.get(d.mac)
        prev = before.get(d.name) or {}
        if c is not None:
            since = prev.get("since") if prev.get("connected") else now.isoformat()
            out.append({"name": d.name, "kind": d.kind, "connected": True, "nearby": True, "ap": c.get("ap"),
                        "last_seen": now.isoformat(), "since": since})
            continue
        last = prev.get("last_seen")
        try:
            last_dt = datetime.fromisoformat(last) if last else None
        except ValueError:
            last_dt = None
        nearby = bool(last_dt and now - last_dt <= timedelta(minutes=grace_minutes))
        out.append({"name": d.name, "kind": d.kind, "connected": False, "nearby": nearby, "ap": None,
                    "last_seen": last, "since": prev.get("since") if nearby else None})
    return out


async def poll(ctx: JobContext, session: AsyncSession) -> list[telemetry.Reading]:
    s = UnifiSettings.model_validate(ctx.settings)
    fresh = max(180, s.poll_seconds * 4)
    if s.provider == "simulated":
        value, clients, source = _simulated(), _simulated_clients(), telemetry.SIMULATED
    else:
        (value, clients), source = await read_controller(s), "unifi"
    prev_row = (await telemetry.latest(session, [ENTITY])).get(ENTITY)
    previous = (prev_row.value or {}).get("presence") if prev_row and isinstance(prev_row.value, dict) else None
    value["presence"] = presence(s.presence, clients, previous, telemetry.now(), s.presence_grace_minutes)
    _emit_changes(session, previous, value["presence"])
    # The client list (with MAC addresses) is kept apart from the value, for admins picking devices.
    return [telemetry.Reading(ENTITY, value, source=source, freshness_seconds=fresh, raw={"clients": clients})]


def _emit_changes(session: AsyncSession, previous: list[dict] | None, now: list[dict]) -> None:
    from rvcc.core.events import emit

    before = {p.get("name"): bool(p.get("nearby")) for p in previous or [] if isinstance(p, dict)}
    for p in now:
        if p["name"] in before and before[p["name"]] != p["nearby"]:
            emit(session, "unifi.presence_changed", {"name": p["name"], "nearby": p["nearby"]})


async def test_connection(settings: dict) -> TestResult:
    s = UnifiSettings.model_validate(settings)
    if s.provider == "simulated":
        return TestResult(True, "Simulated. Choose the controller provider to read your UniFi controller.")
    try:
        v, clients = await read_controller(s)
    except (NotConfigured, AdapterError) as exc:
        return TestResult(False, str(exc))
    found = sum(1 for d in s.presence if any(c.get("mac") == d.mac for c in clients))
    extra = f" {found} of {len(s.presence)} Nearby devices connected." if s.presence else ""
    return TestResult(True, f"Site {v.get('site')}: {v['aps_online']}/{v['aps_total']} access points online, "
                            f"{v['clients_total']} clients.{extra}")


router = APIRouter(prefix="/api/unifi", tags=["unifi"])


@router.get("/current")
async def current(_=Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    row = (await telemetry.latest(db, [ENTITY])).get(ENTITY)
    v = telemetry.view(ENTITY, row)
    return {"status": v.status, "observed_at": v.observed_at, "source": v.source, **(v.value or {})}


@router.get("/clients")
async def clients(_=Depends(require_role(Role.admin)), db: AsyncSession = Depends(get_db)) -> dict:
    """Devices connected at the last read, with MAC addresses, to pick Nearby devices from (admins only)."""
    row = (await telemetry.latest(db, [ENTITY])).get(ENTITY)
    items = (row.raw or {}).get("clients", []) if row and isinstance(row.raw, dict) else []
    return {"observed_at": row.observed_at if row else None,
            "clients": sorted(items, key=lambda c: (c.get("wired", False), str(c.get("name") or "").lower()))}


manifest = ModuleManifest(
    id="unifi", name="Wi-Fi (UniFi)", version="0.14.0",
    description="Access points online, clients per access point and uptime, from a UniFi controller. "
                "Shows chosen family devices as Nearby while they are on the Wi-Fi.",
    depends_on=("control_center",), settings_model=UnifiSettings,
    cards=[CardSpec(id="unifi.card", title="Wi-Fi", default_order=42)],
    router=router, jobs=[polling_job("unifi", poll, 60)], test_connection=test_connection,
)
