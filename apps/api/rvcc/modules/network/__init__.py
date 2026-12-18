"""Network: active internet connection (WAN), failover, latency, loss, throughput, signal and data usage.

The active WAN comes from the router's own interface/failover status, never a public IP lookup.
Providers: simulated (demo) and glinet (GL.iNet firmware 4.x, e.g. GL-X3000), read-only.
"""

import asyncio
import random
import statistics
import time
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters import AdapterError
from rvcc.adapters import glinet
from rvcc.core.contract import CardSpec, JobContext, ModuleManifest, TestResult
from rvcc.core.deps import current_user, require_role
from rvcc.core.models import Role, User
from rvcc.db import get_db
from rvcc.modules.control_center import telemetry
from rvcc.modules.control_center.providers import NotConfigured, polling_job

ENTITY = "network.status"
_usage = {"gb": 0.0}
_clients: dict[tuple, glinet.GlinetClient] = {}


class NetworkSettings(BaseModel):
    provider: Literal["simulated", "glinet"] = Field("simulated", title="Provider")
    wan_names: str = Field("Satellite, Cellular", title="Demo: connection names, in priority order (comma separated)")
    simulate_failover: bool = Field(False, title="Demo: simulate the primary connection failing")
    glinet_url: str = Field("http://192.168.8.1", title="GL.iNet: router address")
    glinet_username: str = Field("root", title="GL.iNet: username")
    glinet_password: SecretStr | None = Field(None, title="GL.iNet: admin password")
    glinet_interfaces: str = Field(
        "wan=Starlink, modem=Cellular, wwan=Wi-Fi repeater",
        title="GL.iNet: interface=name pairs in failover priority order (wan = Ethernet WAN, modem = cellular, "
              "modem_0001_s1 / _s2 = SIM 1 / SIM 2, wwan = Wi-Fi repeater)")
    poll_seconds: int = Field(15, ge=5, le=3600, title="Update every (seconds)")
    probe_targets: str = Field(
        "1.1.1.1:443, 8.8.8.8:443",
        title="Latency check: host:port targets reached through the connection in use (blank = off)")
    router_throughput: bool = Field(True, title="GL.iNet: show current down/up from the router's client traffic")


def _simulated(s: NetworkSettings) -> dict:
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
    return {"active_wan": active, "failover_active": active is not None and active != names[0],
            "wans": wans, "usage_gb_month": round(_usage["gb"], 2)}


def _client(s: NetworkSettings) -> glinet.GlinetClient:
    if not s.glinet_password or not s.glinet_password.get_secret_value():
        raise NotConfigured("enter the GL.iNet admin password under Modules > Network")
    key = (s.glinet_url, s.glinet_username, s.glinet_password.get_secret_value())
    if key not in _clients:  # reuse the session between polls
        _clients.clear()
        _clients[key] = glinet.GlinetClient(s.glinet_url, s.glinet_username, s.glinet_password.get_secret_value())
    return _clients[key]


async def read_router(s: NetworkSettings) -> dict:
    c = _client(s)
    status = await c.call("system", "get_status")
    kmwan = await c.try_call("kmwan", "get_status")
    kmwan_config = await c.try_call("kmwan", "get_config")
    modem = await c.try_call("modem", "get_status")
    clients = await c.try_call("clients", "get_list") if s.router_throughput else None
    return {"status": status, "kmwan": kmwan, "kmwan_config": kmwan_config, "modem": modem, "clients": clients}


def _targets(spec: str) -> list[tuple[str, int]]:
    out = []
    for part in spec.split(","):
        host, _, port = part.strip().rpartition(":")
        if host and port.isdigit():
            out.append((host.strip("[]"), int(port)))
        elif part.strip():
            out.append((part.strip(), 443))
    return out


async def _connect_ms(host: str, port: int, timeout: float) -> float | None:
    start = time.perf_counter()
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    except (OSError, asyncio.TimeoutError):
        return None
    ms = (time.perf_counter() - start) * 1000
    writer.close()
    try:
        await writer.wait_closed()
    except OSError:
        pass
    return ms


async def measure(spec: str, rounds: int = 3, timeout: float = 2.0) -> dict | None:
    """Latency and loss of the connection in use, measured from this server.

    TCP connects (no root needed, unlike ping) to each target, `rounds` times. The router sends
    them out through whichever link is in use, so this works for cellular as well as Starlink.
    Latency = median connect time; loss = failed connects / attempts.
    """
    targets = _targets(spec)
    if not targets:
        return None
    results = await asyncio.gather(*[_connect_ms(h, p, timeout) for _ in range(rounds) for h, p in targets])
    ok = [r for r in results if r is not None]
    return {"latency_ms": round(statistics.median(ok)) if ok else None,
            "loss_pct": round(100 * (len(results) - len(ok)) / len(results), 1)}


async def probe(spec: str) -> dict | None:
    return await measure(spec)


def _fill_active(value: dict, measured: dict | None, rates: tuple[float, float] | None) -> None:
    """Give the link in use the server's own latency/loss and the router's current traffic, where
    nothing better (the Starlink dish) filled them already."""
    for w in value.get("wans", []):
        if not w.get("in_use"):
            continue
        if measured and w.get("latency_ms") is None:
            w["latency_ms"], w["loss_pct"] = measured["latency_ms"], measured["loss_pct"]
        if rates and w.get("down_mbps") is None and not (value.get("load_balance") and len(value["wans"]) > 1):
            w["down_mbps"], w["up_mbps"] = rates
    if rates:
        value["throughput_mbps"] = {"down": rates[0], "up": rates[1]}


def _summarize(s: NetworkSettings, raw: dict) -> dict:
    return glinet.summarize(raw["status"], glinet.parse_label_map(s.glinet_interfaces), raw.get("kmwan"),
                            raw.get("modem"), raw.get("kmwan_config"))


async def _merge_starlink(db: AsyncSession, value: dict) -> None:
    """Fill Starlink's latency and speed from the dish, when the starlink module provides them."""
    row = (await telemetry.latest(db, ["starlink.status"])).get("starlink.status")
    if row is None or telemetry.status_of(row) not in ("live", "demo") or not isinstance(row.value, dict):
        return
    for w in value.get("wans", []):
        if "starlink" in str(w.get("name", "")).lower() and w.get("state") == "up":
            w.update(latency_ms=row.value.get("latency_ms"), down_mbps=row.value.get("down_mbps"),
                     up_mbps=row.value.get("up_mbps"))
            drop = row.value.get("drop_rate")
            w["loss_pct"] = round(drop * 100, 1) if isinstance(drop, (int, float)) else None


async def poll(ctx: JobContext, db: AsyncSession) -> list[telemetry.Reading]:
    s = NetworkSettings.model_validate(ctx.settings)
    fresh = max(60, s.poll_seconds * 4)
    if s.provider == "simulated":
        return [telemetry.Reading(ENTITY, _simulated(s), freshness_seconds=fresh)]
    raw = await read_router(s)
    value = _summarize(s, raw)
    cell = value.get("cellular") or {}
    if isinstance(cell.get("traffic_bytes"), (int, float)):
        value["cellular_gb"] = round(cell["traffic_bytes"] / 1e9, 2)
    await _merge_starlink(db, value)
    measured = await probe(s.probe_targets) if value.get("active_wan") else None
    _fill_active(value, measured, glinet.throughput(raw.get("clients")))
    return [telemetry.Reading(ENTITY, value, source="glinet", freshness_seconds=fresh,
                              raw={"kmwan": raw["kmwan"], "kmwan_config": raw.get("kmwan_config"), "network": (raw["status"] or {}).get("network")})]


async def test_connection(settings: dict) -> TestResult:
    s = NetworkSettings.model_validate(settings)
    if s.provider == "simulated":
        return TestResult(True, "Simulated. Choose the glinet provider to read your router.")
    try:
        raw = await read_router(s)
    except NotConfigured as exc:
        return TestResult(False, str(exc))
    except AdapterError as exc:
        return TestResult(False, str(exc))
    v = _summarize(s, raw)
    states = ", ".join(f"{w['name']} {w['state']}" for w in v["wans"])
    return TestResult(True, f"Signed in. Active: {v['active_wan'] or 'none'}. {states}.")


router = APIRouter(prefix="/api/network", tags=["network"])


@router.get("/current")
async def current(_=Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    row = (await telemetry.latest(db, [ENTITY])).get(ENTITY)
    v = telemetry.view(ENTITY, row)
    return {"status": v.status, "observed_at": v.observed_at, "source": v.source, **(v.value or {})}


DIAGNOSTIC_CALLS = [("system", "get_info"), ("system", "get_status"), ("kmwan", "get_config"), ("kmwan", "get_status"),
                    ("modem", "get_status"), ("modem", "get_info"), ("clients", "get_status")]


@router.get("/diagnostics")
async def diagnostics(request: Request, _: User = Depends(require_role(Role.admin)),
                      db: AsyncSession = Depends(get_db)) -> dict:
    """Raw answers from the router's read methods, for fine-tuning the adapter. Admins only."""
    s = NetworkSettings.model_validate(await request.app.state.registry.full_settings(db, "network"))
    out: dict = {}
    try:
        c = _client(s)
        for module, method in DIAGNOSTIC_CALLS:
            try:
                out[f"{module}.{method}"] = await c.try_call(module, method)
            except AdapterError as exc:
                out[f"{module}.{method}"] = {"error": str(exc)}
    except NotConfigured as exc:
        out["error"] = str(exc)
    return _redact(out)


def _redact(v):
    """Remove values that identify the SIM, the line or credentials before showing them."""
    secret = ("password", "pin", "iccid", "imei", "imsi", "phone", "mac", "key", "sid", "token", "serial", "sn")
    if isinstance(v, dict):
        return {k: ("•••" if any(t == k.lower() or k.lower().endswith("_" + t) or k.lower().startswith(t + "_") for t in secret)
                    else _redact(x)) for k, x in v.items()}
    if isinstance(v, list):
        return [_redact(x) for x in v]
    return v


manifest = ModuleManifest(
    id="network", name="Network / internet", version="0.4.1",
    description="Active connection, failover, latency, loss, speed, signal and data usage.",
    depends_on=("control_center",), settings_model=NetworkSettings,
    cards=[CardSpec(id="network.card", title="Internet", default_order=40)],
    router=router, jobs=[polling_job("network", poll, 15)], test_connection=test_connection,
)
