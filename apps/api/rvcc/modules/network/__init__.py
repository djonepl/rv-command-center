"""Network: active internet connection (WAN), failover, latency, loss, throughput, signal and data usage.

The active WAN comes from the router's own interface/failover status, never a public IP lookup.
Providers: simulated (demo) and glinet (GL.iNet firmware 4.x, e.g. GL-X3000). Read-only, except
that an admin can change the failover priority (kmwan.set_config), which settings can turn off.
Data used per connection is kept in hourly buckets (see usage.py).
"""

import asyncio
import logging
import random
import statistics
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters import AdapterError
from rvcc.adapters import glinet
from rvcc.core import audit
from rvcc.core.contract import CardSpec, JobContext, ModuleManifest, NavEntry, TestResult
from rvcc.core.deps import current_user, require_role
from rvcc.core.models import Role, User
from rvcc.db import get_db
from rvcc.modules.control_center import telemetry
from rvcc.modules.control_center.providers import NotConfigured, polling_job

from . import models  # noqa: F401  (registers the usage table)
from .settings import NetworkSettings
from .tracking import models as _tracking_models  # noqa: F401  (registers the tracking tables)
from . import usage

log = logging.getLogger("rvcc.network")
ENTITY = "network.status"
_clients: dict[tuple, glinet.GlinetClient] = {}
_meter = usage.Meter()
_sim_order: list[str] = []  # demo: priority order an admin picked


def _sim_names(s: NetworkSettings) -> list[str]:
    names = [n.strip() for n in s.wan_names.split(",") if n.strip()] or ["WAN 1"]
    if _sim_order and sorted(_sim_order) == sorted(names):
        return list(_sim_order)
    return names


def _simulated(s: NetworkSettings) -> dict:
    names = _sim_names(s)
    wans = []
    for i, name in enumerate(names):
        up = not (i == 0 and s.simulate_failover)
        cellular = "cell" in name.lower() or "lte" in name.lower() or "5g" in name.lower()
        wans.append({
            "name": name, "interface": name, "priority": i + 1, "state": "up" if up else "down",
            "latency_ms": round(random.uniform(25, 60) if i == 0 else random.uniform(45, 90)) if up else None,
            "loss_pct": round(random.uniform(0, 1.5), 1) if up else None,
            "down_mbps": round(random.uniform(120, 220) if i == 0 else random.uniform(20, 60)) if up else None,
            "up_mbps": round(random.uniform(15, 30) if i == 0 else random.uniform(5, 15)) if up else None,
            "signal_dbm": round(random.uniform(-95, -75)) if cellular and up else None,
        })
    active = next((w["name"] for w in wans if w["state"] == "up"), None)
    for w in wans:
        w["in_use"] = w["name"] == active
    return {"active_wan": active, "failover_active": active is not None and active != names[0],
            "wans": wans, "priority_source": "settings", "can_change_priority": s.allow_priority_change}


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
    clients = await c.try_call("clients", "get_list")  # current rates and byte totals per device
    traffic = None
    for bus in glinet.modem_buses(status, modem):
        traffic = await c.try_call("modem", "get_traffic_config", {"bus": bus})
        if isinstance(traffic, dict) and traffic:
            break
    return {"status": status, "kmwan": kmwan, "kmwan_config": kmwan_config, "modem": modem, "clients": clients,
            "traffic": traffic}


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
    now = telemetry.now()
    if s.provider == "simulated":
        value = _simulated(s)
        # Demo traffic: a few hundred kB/s on average.
        dev = usage.Delta(int(random.uniform(1e5, 6e5) * s.poll_seconds), int(random.uniform(1e4, 6e4) * s.poll_seconds))
        await usage.record(db, now, usage.attribute(value, [], dev, {}, source="demo"))
        return [telemetry.Reading(ENTITY, value, freshness_seconds=fresh)]
    raw = await read_router(s)
    value = _summarize(s, raw)
    value["connected_devices"] = await _presence(raw.get("clients"), now)
    value["can_change_priority"] = s.allow_priority_change and not value.get("load_balance") \
        and isinstance((raw.get("kmwan_config") or {}).get("interfaces"), list)
    try:
        await _count_usage(db, s, raw, value, now)
    except Exception:  # usage must never cost the live status
        log.exception("network usage accounting failed")
    rates = glinet.throughput(raw.get("clients")) if s.router_throughput else None
    cell = value.get("cellular") or {}
    if isinstance(cell.get("traffic_bytes"), (int, float)):
        value["cellular_gb"] = round(cell["traffic_bytes"] / 1e9, 2)
    await _merge_starlink(db, value)
    measured = await probe(s.probe_targets) if value.get("active_wan") else None
    _fill_active(value, measured, rates)
    await _connections(value, now)
    return [telemetry.Reading(ENTITY, value, source="glinet", freshness_seconds=fresh,
                              raw={"kmwan": raw["kmwan"], "kmwan_config": raw.get("kmwan_config"), "network": (raw["status"] or {}).get("network")})]


async def _connections(value: dict, now) -> None:
    """Record a change of the connection in use (connection history). Never costs the live status."""
    try:
        from rvcc.db import db as database

        from .tracking import connections, importer
        async with database.session() as session:
            await connections.observe(session, value, now, importer.router_id())
    except Exception:
        log.exception("connection history update failed")


async def _presence(clients, now) -> int | None:
    """Device presence from the router's client list (usage tracking). Never costs the live status."""
    if clients is None:
        return None
    try:
        from rvcc.db import db as database

        from .tracking import importer, presence
        async with database.session() as session:
            res = await presence.update_from_router(session, clients, now, importer.router_id())
        return res["online"] if res else None
    except Exception:
        log.exception("device presence update failed")
        return None


async def _count_usage(db: AsyncSession, s: NetworkSettings, raw: dict, value: dict, now) -> None:
    clients = glinet.client_totals(raw.get("clients"))
    rates = glinet.throughput(raw.get("clients"))  # Mbps
    dev = _meter.step(now, clients, (rates[0] * 1e6 / 8, rates[1] * 1e6 / 8) if rates else None)
    labels = glinet.parse_label_map(s.glinet_interfaces)
    carriers = glinet.sim_carriers(raw.get("modem"))
    slot = _int_or_none((value.get("cellular") or {}).get("slot"))
    credits = usage.attribute(value, labels, dev, carriers, slot,
                              source="clients" if _meter.method == "device totals" else "estimate")
    await usage.record(db, now, credits)
    value["usage_meter"] = {"method": _meter.method, "devices": len(clients or {}),
                            "last_poll_bytes": dev.total}
    limits = glinet.sim_limits(raw.get("traffic"))
    if limits:
        value["sim_limits_gb"] = {usage.sim_line(slot_, labels, carriers)[0]: gb for slot_, gb in limits.items()}


def _int_or_none(v) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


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


@router.get("/usage")
async def usage_summary(request: Request, tz: str = "UTC", days: int = Query(30, ge=7, le=90),
                        _=Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Data used per connection and in total: today, last 7 days, this billing cycle, and per day."""
    s = NetworkSettings.model_validate(await request.app.state.registry.full_settings(db, "network"))
    row = (await telemetry.latest(db, [ENTITY])).get(ENTITY)
    value = row.value if row is not None and isinstance(row.value, dict) else {}
    order = [str(w.get("interface") or w.get("name")) for w in value.get("wans", [])]
    return await usage.summary(db, tz=tz, days=days, cycle_day=s.usage_cycle_day,
                               limits=usage.parse_limits(s.usage_limits),
                               router_limits=value.get("sim_limits_gb") or {}, now=telemetry.now(), order=order)


class PriorityIn(BaseModel):
    order: list[str] = Field(min_length=1, max_length=12, title="Connections, best first (their interface keys)")


@router.post("/priority")
async def set_priority(body: PriorityIn, request: Request, user: User = Depends(require_role(Role.admin)),
                       db: AsyncSession = Depends(get_db)) -> dict:
    """Change which connection the router prefers (failover order). Admins only.

    GL.iNet: rewrites the Multi-WAN priority with kmwan.set_config, exactly as the router's admin page
    does. The router restarts its multi-WAN service, which can drop connections for a few seconds.
    """
    reg = request.app.state.registry
    s = NetworkSettings.model_validate(await reg.full_settings(db, "network"))
    if not s.allow_priority_change:
        raise HTTPException(403, detail={"code": "priority_locked",
                                         "message": "Changing the priority from RV Command Center is turned off in Modules › Network."})
    if s.provider == "simulated":
        names = [n.strip() for n in s.wan_names.split(",") if n.strip()]
        if sorted(body.order) != sorted(names):
            raise HTTPException(422, detail={"code": "bad_order", "message": "List every connection once."})
        _sim_order[:] = body.order
        applied = body.order
    else:
        row = (await telemetry.latest(db, [ENTITY])).get(ENTITY)
        wans = (row.value or {}).get("wans", []) if row is not None and isinstance(row.value, dict) else []
        labels = {str(w.get("interface")): str(w.get("name")) for w in wans}
        clash = glinet.sim_order_conflict(body.order, [str(w.get("interface")) for w in wans])
        if clash:
            first, second = (labels.get(k, k) for k in clash)
            raise HTTPException(409, detail={"code": "same_modem", "message": (
                f"{first} and {second} are two SIMs in the same modem. The router's Multi-WAN treats them as one "
                f"Cellular link, so this order can move Cellular as a whole but cannot put {first} ahead of {second}. "
                "Which SIM the modem uses is set in the router under Cellular › SIM switching.")})
        try:
            c = _client(s)
            cfg = await c.call("kmwan", "get_config")
            payload = glinet.failover_payload(cfg, body.order)
            await c.call("kmwan", "set_config", payload)
        except NotConfigured as exc:
            raise HTTPException(409, detail={"code": "not_configured", "message": str(exc)}) from exc
        except AdapterError as exc:
            raise HTTPException(502, detail={"code": "router_error", "message": str(exc)}) from exc
        applied = [i["interface"] for i in payload["interfaces"]]
    audit.record(db, "network.priority_changed", actor_id=user.id, target=s.provider,
                 detail={"order": body.order, "router_order": applied})
    await db.commit()
    asyncio.get_running_loop().create_task(_refresh(reg, 0 if s.provider == "simulated" else 4))
    return {"ok": True, "order": body.order, "router_order": applied,
            "detail": "Saved. The router is switching over; the card updates in a few seconds."}


async def _refresh(registry, delay: float) -> None:
    """Re-read the router soon after a change, so the card does not wait for the next poll."""
    for wait in ((delay, 8) if delay else (0,)):
        await asyncio.sleep(wait)
        try:
            await polling_job("network", poll).run(JobContext("network", registry.settings_for("network"), registry=registry))
        except Exception:
            log.exception("network refresh after priority change failed")


DIAGNOSTIC_CALLS = [("system", "get_info"), ("system", "get_status"), ("kmwan", "get_config"), ("kmwan", "get_status"),
                    ("modem", "get_status"), ("modem", "get_info"), ("clients", "get_status"), ("clients", "get_list"), ("kmwan", "get_sensitivity")]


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
        for bus in glinet.modem_buses(out.get("system.get_status"), out.get("modem.get_status")):
            try:
                out[f"modem.get_traffic_config ({bus})"] = await c.try_call("modem", "get_traffic_config", {"bus": bus})
            except AdapterError as exc:
                out[f"modem.get_traffic_config ({bus})"] = {"error": str(exc)}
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


from .tracking.alerts import alert_conditions as _usage_alerts  # noqa: E402
from .tracking.jobs import JOBS as _tracking_jobs  # noqa: E402
from .tracking.routes import router as _tracking_router  # noqa: E402

router.include_router(_tracking_router)

manifest = ModuleManifest(
    id="network", name="Network / internet", version="0.6.0",
    description="Active connection, failover, latency, loss, speed, signal, data used per connection, "
                "the connection priority (admins can change it), and usage tracking imported from the network archive: "
                "Starlink / Cellular consumption, device usage, data plans and stay totals.",
    depends_on=("control_center",), settings_model=NetworkSettings,
    nav=[NavEntry(id="network.page", label="Internet", path="/internet", icon="globe")],
    cards=[CardSpec(id="network.card", title="Internet", default_order=40)],
    router=router, jobs=[polling_job("network", poll, 15), *_tracking_jobs], test_connection=test_connection,
    alert_conditions=_usage_alerts,
)


def _reset() -> None:
    """Tests: forget in-memory state."""
    global _meter
    _meter = usage.Meter()
    _sim_order.clear()
    _clients.clear()
