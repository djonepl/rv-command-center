"""API for internet usage tracking: /api/network/tracking/...

Reports from PostgreSQL, filled by the archive import (importer.py). Never talks to the router and
never sees router credentials. A manual refresh runs an archive import now.
"""

import csv
import io
import uuid
from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core import audit
from rvcc.core.deps import current_user, require_role
from rvcc.core.models import Role, User
from rvcc.db import get_db

from ..settings import NetworkSettings
from . import devices as dev_logic
from . import report as r
from .models import DataPlan, NetDevice
from . import timeline
from .zones import day_bounds, local_day

router = APIRouter(prefix="/tracking", tags=["network usage"])
Adult = Depends(require_role(Role.adult))
Admin = Depends(require_role(Role.admin))


async def _settings(request: Request, db: AsyncSession) -> NetworkSettings:
    try:
        return NetworkSettings.model_validate(request.app.state.registry.settings_for("network") or
                                              await request.app.state.registry.full_settings(db, "network"))
    except Exception:
        return NetworkSettings()


async def _period(db: AsyncSession, s: NetworkSettings, period: str, start: date | None, end: date | None,
                  cycle_of: str) -> r.Period:
    today = local_day(r.utcnow(), await timeline.load(db, s))
    plans = await r.plans(db, s)
    cycle_day = plans[cycle_of].cycle_day if cycle_of in plans else s.usage_cycle_day
    try:
        return r.resolve_period(period, today, cycle_day=cycle_day, start=start, end=end)
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "bad_period", "message": str(exc)}) from None


def _period_dict(p: r.Period) -> dict:
    return {"key": p.key, "label": p.label, "start": p.start.isoformat(), "end": p.end.isoformat(),
            "days": (p.end - p.start).days + 1}


async def _owners(db: AsyncSession) -> dict:
    return {u.id: u.display_name for u in (await db.execute(select(User))).scalars()}


def _devices_ok(st: dict, now: datetime) -> bool:
    d = st.get("devices")
    return d is not None and d.last_success_at is not None and (now - d.last_success_at).total_seconds() < 300


# ---- overview -------------------------------------------------------------------------------
@router.get("/overview")
async def overview(request: Request, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    from rvcc.modules.control_center import telemetry

    s = await _settings(request, db)
    now = r.utcnow()
    z = await timeline.load(db, s)
    today = local_day(now, z)
    ifaces = r.interfaces(s)
    info = r.info_interfaces(s)
    days = await r.wan_by_day(db, [*ifaces.values(), *(i for i, _ in info)], today, today, z)
    t = days.get(today, {})
    providers = {}
    for prov, iface in ifaces.items():
        rx, tx = t.get(iface, [0, 0])
        providers[prov] = {"today_down": rx, "today_up": tx, "today_total": rx + tx}
    live = await r.wan_live(db, s, now)
    st = await r.collector_status(db)
    plans = await r.plan_status(db, s, now)
    net = (await telemetry.latest(db, ["network.status"])).get("network.status")
    netv = telemetry.view("network.status", net)
    value = netv.value if isinstance(netv.value, dict) else {}
    wan_meta = (st["wan"].meta or {}) if "wan" in st else {}
    uptime = wan_meta.get("uptime")
    if uptime is not None and st["wan"].last_success_at:
        uptime = uptime + (now - st["wan"].last_success_at).total_seconds()
    for prov in ifaces:
        providers[prov].update(live[prov])
        plan = next(p for p in plans if p["provider"] == prov)
        providers[prov]["name"] = plan["display_name"]
        providers[prov]["cycle"] = {k: plan[k] for k in ("cycle_start", "cycle_end", "used_gb", "pct", "allowance_gb",
                                                         "unlimited", "days_remaining", "remaining_gb")}
        providers[prov]["link"] = _link_status(value, prov, plan["display_name"])
    combined_down = sum(providers[p]["down_mbps"] or 0 for p in ifaces)
    combined_up = sum(providers[p]["up_mbps"] or 0 for p in ifaces)
    any_live = any(providers[p]["down_mbps"] is not None for p in ifaces)
    return {
        "tz": (await timeline.load(db, s)).key, "today": today.isoformat(),
        "active_wan": value.get("active_wan"), "failover_active": value.get("failover_active"),
        "network_status": netv.status,
        "providers": providers,
        "speed": {"down_mbps": round(combined_down, 2) if any_live else None, "up_mbps": round(combined_up, 2) if any_live else None},
        "today_total": sum(p["today_total"] for p in providers.values()),
        "cycle_total_gb": round(sum(p["used_gb"] for p in plans), 3),
        "info": [{"interface": i, "name": n, "today_down": t.get(i, [0, 0])[0], "today_up": t.get(i, [0, 0])[1]} for i, n in info],
        "router_uptime_s": round(uptime) if uptime is not None else None,
        "health": r.health(st, now, s),
        "has_data": bool(st),
    }


def _link_status(value: dict, prov: str, name: str) -> dict | None:
    """The live router status (network module) for this provider, matched by interface or name."""
    for w in value.get("wans", []) or []:
        key = str(w.get("interface") or "").lower()
        nm = str(w.get("name") or "").lower()
        if (prov == "starlink" and (key == "wan" or "starlink" in nm or nm == name.lower())) or \
                (prov == "cellular" and (key.startswith("modem") or "cell" in nm or nm == name.lower())):
            return {"name": w.get("name"), "state": w.get("state"), "in_use": bool(w.get("in_use")),
                    "latency_ms": w.get("latency_ms"), "signal_dbm": w.get("signal_dbm"), "carrier": w.get("carrier")}
    return None


# ---- history --------------------------------------------------------------------------------
@router.get("/history")
async def history(request: Request, period: str = "7d", start: date | None = None, end: date | None = None,
                  cycle_of: str = "starlink", _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    s = await _settings(request, db)
    p = await _period(db, s, period, start, end, cycle_of)
    return await _history(db, s, p)


async def _history(db: AsyncSession, s: NetworkSettings, p: r.Period) -> dict:
    z = await timeline.load(db, s)
    ifaces = r.interfaces(s)
    info = r.info_interfaces(s)
    by = await r.wan_by_day(db, [*ifaces.values(), *(i for i, _ in info)], p.start, p.end, z)
    days = []
    totals = {prov: {"down": 0, "up": 0} for prov in ifaces}
    info_tot = {i: {"name": n, "down": 0, "up": 0} for i, n in info}
    for d in r.days_in(p):
        row = {"date": d.isoformat()}
        comb = 0
        for prov, iface in ifaces.items():
            rx, tx = by.get(d, {}).get(iface, [0, 0])
            row[prov] = {"down": rx, "up": tx, "total": rx + tx}
            totals[prov]["down"] += rx
            totals[prov]["up"] += tx
            comb += rx + tx
        row["combined"] = comb
        for i in info_tot:
            rx, tx = by.get(d, {}).get(i, [0, 0])
            info_tot[i]["down"] += rx
            info_tot[i]["up"] += tx
        days.append(row)
    for v in totals.values():
        v["total"] = v["down"] + v["up"]
    start_dt, _ = day_bounds(p.start, z)
    _, end_dt = day_bounds(p.end, z)
    tp = await r.throughput(db, ifaces, start_dt, min(end_dt, r.utcnow() + timedelta(minutes=1)))
    combined = {k: sum(v[k] for v in totals.values()) for k in ("down", "up", "total")}
    return {"period": _period_dict(p), "tz": (await timeline.load(db, s)).key, "days": days, "totals": totals,
            "combined": combined, "info": list(info_tot.values()), "throughput": tp,
            "names": {prov: pl.display_name for prov, pl in (await r.plans(db, s)).items()}}


@router.get("/export/history.csv")
async def export_history(request: Request, period: str = "30d", start: date | None = None, end: date | None = None,
                         cycle_of: str = "starlink", _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> Response:
    s = await _settings(request, db)
    h = await _history(db, s, await _period(db, s, period, start, end, cycle_of))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["date", "starlink_download_bytes", "starlink_upload_bytes", "starlink_total_bytes",
                "cellular_download_bytes", "cellular_upload_bytes", "cellular_total_bytes", "combined_bytes"])
    for d in h["days"]:
        w.writerow([d["date"], d["starlink"]["down"], d["starlink"]["up"], d["starlink"]["total"],
                    d["cellular"]["down"], d["cellular"]["up"], d["cellular"]["total"], d["combined"]])
    return _csv(buf, f"internet-usage-{h['period']['start']}-to-{h['period']['end']}.csv")


def _csv(buf: io.StringIO, name: str) -> Response:
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---- devices --------------------------------------------------------------------------------
@router.get("/devices")
async def devices(request: Request, period: str = "today", start: date | None = None, end: date | None = None,
                  include_hidden: bool = False, q: str = Query("", max_length=80), _: User = Depends(current_user),
                  db: AsyncSession = Depends(get_db)) -> dict:
    s = await _settings(request, db)
    p = await _period(db, s, period, start, end, "starlink")
    return await _devices(db, s, p, include_hidden, q)


async def _devices(db: AsyncSession, s: NetworkSettings, p: r.Period, include_hidden: bool, q: str) -> dict:
    now = r.utcnow()
    z = await timeline.load(db, s)
    totals = await r.device_totals(db, p.start, p.end, z)
    st = await r.collector_status(db)
    rows = await r.device_rows(db, totals, now, include_hidden=include_hidden, devices_ok=_devices_ok(st, now),
                               owners=await _owners(db))
    if q.strip():
        needle = q.strip().lower()
        rows = [x for x in rows if any(needle in str(x.get(k) or "").lower()
                                       for k in ("name", "hostname", "router_name", "ip", "mac", "category", "owner", "group"))]
    hidden = (await db.execute(select(NetDevice.id).where(NetDevice.hidden.is_(True)))).scalars().all()
    return {"period": _period_dict(p), "devices": rows, "tracked_bytes": sum(x["total_bytes"] for x in rows),
            "hidden_count": len(hidden), "categories": r.CATEGORIES,
            "groups": sorted({x["group"] for x in rows if x.get("group")}),
            "people": [{"id": str(u.id), "name": u.display_name} for u in
                       (await db.execute(select(User).where(User.is_active.is_(True)).order_by(User.display_name))).scalars()],
            "estimate_note": "Estimated from the router's BandwidthD (IPv4 on the LAN, can include local transfers). "
                             "Internet totals come from the WAN counters."}


@router.get("/export/devices.csv")
async def export_devices(request: Request, period: str = "30d", start: date | None = None, end: date | None = None,
                         include_hidden: bool = True, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> Response:
    s = await _settings(request, db)
    p = await _period(db, s, period, start, end, "starlink")
    d = await _devices(db, s, p, include_hidden, "")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["name", "mac", "ip", "category", "owner", "group", "download_bytes", "upload_bytes", "total_bytes",
                "pct_of_tracked", "last_seen", "hidden", "unattributed"])
    for x in d["devices"]:
        w.writerow([x["name"], x["mac"] or "", x["ip"] or "", x["category"] or "", x["owner"] or "", x["group"] or "",
                    x["download_bytes"], x["upload_bytes"], x["total_bytes"], x["pct"],
                    x["last_seen"].isoformat() if x["last_seen"] else "", x["hidden"], x["unattributed"]])
    return _csv(buf, f"device-usage-{p.start}-to-{p.end}.csv")


async def _device(db: AsyncSession, device_id: int) -> NetDevice:
    d = await db.get(NetDevice, device_id)
    if d is None:
        raise HTTPException(404, detail={"code": "not_found", "message": "Device not found."})
    return d


@router.get("/devices/{device_id}")
async def device_detail(request: Request, device_id: int, period: str = "30d", start: date | None = None,
                        end: date | None = None, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    s = await _settings(request, db)
    d = await _device(db, device_id)
    if d.merged_into_id:
        device_id = d.merged_into_id
        d = await _device(db, device_id)
    p = await _period(db, s, period, start, end, "starlink")
    now = r.utcnow()
    st = await r.collector_status(db)
    owners = await _owners(db)
    hist = await r.device_history(db, device_id, p.start, p.end, await timeline.load(db, s))
    return {"period": _period_dict(p), "device": {
        "id": d.id, "name": r.display_name(d), "custom_name": d.name, "hostname": d.hostname, "router_name": d.router_name,
        "icon": d.icon, "category": d.category, "owner_id": str(d.owner_id) if d.owner_id else None,
        "owner": owners.get(d.owner_id), "group": d.group_name, "hidden": d.hidden, "mac": d.mac, "ip": d.last_ip,
        "notes": d.notes, "first_seen": d.first_seen, "last_seen": d.last_seen,
        "status": r.online_state(d, now, _devices_ok(st, now))}, **hist}


@router.get("/export/devices/{device_id}.csv")
async def export_device(request: Request, device_id: int, period: str = "30d", start: date | None = None,
                        end: date | None = None, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> Response:
    s = await _settings(request, db)
    d = await _device(db, device_id)
    p = await _period(db, s, period, start, end, "starlink")
    hist = await r.device_history(db, d.merged_into_id or d.id, p.start, p.end, await timeline.load(db, s))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["date", "download_bytes", "upload_bytes", "total_bytes"])
    for x in hist["days"]:
        w.writerow([x["date"], x["download_bytes"], x["upload_bytes"], x["total_bytes"]])
    return _csv(buf, f"device-{d.id}-{p.start}-to-{p.end}.csv")


class DeviceIn(BaseModel):
    name: str | None = Field(None, max_length=80)
    icon: str | None = Field(None, max_length=32)
    category: str | None = Field(None, max_length=32)
    owner_id: uuid.UUID | None = None
    group: str | None = Field(None, max_length=60)
    hidden: bool | None = None
    notes: str | None = Field(None, max_length=2000)

    @field_validator("name", "group", "icon", "category")
    @classmethod
    def _blank(cls, v: str | None) -> str | None:
        return v.strip() or None if isinstance(v, str) else v


@router.patch("/devices/{device_id}")
async def edit_device(device_id: int, body: DeviceIn, user: User = Adult, db: AsyncSession = Depends(get_db)) -> dict:
    d = await _device(db, device_id)
    data = body.model_dump(exclude_unset=True)
    if "category" in data and data["category"] and data["category"] not in r.CATEGORIES:
        raise HTTPException(422, detail={"code": "bad_category", "message": "Pick one of the listed categories."})
    if data.get("owner_id") and await db.get(User, data["owner_id"]) is None:
        raise HTTPException(422, detail={"code": "bad_owner", "message": "Unknown family member."})
    for k, v in data.items():
        setattr(d, "group_name" if k == "group" else k, v if k != "notes" else (v or ""))
    audit.record(db, "network.device_edited", actor_id=user.id, target=f"net_device:{d.id}",
                 detail={k: str(v) for k, v in data.items() if k != "notes"})
    await db.commit()
    return {"ok": True}


class MergeIn(BaseModel):
    into: int


@router.post("/devices/{device_id}/merge")
async def merge_device(device_id: int, body: MergeIn, user: User = Adult, db: AsyncSession = Depends(get_db)) -> dict:
    """Merge an old identity (e.g. a phone's previous private MAC) into another device."""
    src, dst = await _device(db, device_id), await _device(db, body.into)
    target = dst.merged_into_id or dst.id
    if target == src.id:
        raise HTTPException(422, detail={"code": "same_device", "message": "Pick a different device."})
    await dev_logic.merge(db, src.id, target)
    audit.record(db, "network.device_merged", actor_id=user.id, target=f"net_device:{src.id}", detail={"into": target})
    await db.commit()
    return {"ok": True, "into": target}


@router.post("/devices/{device_id}/unmerge")
async def unmerge_device(device_id: int, user: User = Adult, db: AsyncSession = Depends(get_db)) -> dict:
    d = await _device(db, device_id)
    d.merged_into_id = None
    audit.record(db, "network.device_unmerged", actor_id=user.id, target=f"net_device:{d.id}")
    await db.commit()
    return {"ok": True}


# ---- plans ----------------------------------------------------------------------------------
@router.get("/plans")
async def get_plans(request: Request, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    s = await _settings(request, db)
    return {"plans": await r.plan_status(db, s, r.utcnow()), "tz": (await timeline.load(db, s)).key}


class PlanIn(BaseModel):
    display_name: str = Field(min_length=1, max_length=60)
    cycle_day: int = Field(1, ge=1, le=31)
    allowance_gb: float | None = Field(None, gt=0, le=1_000_000)
    unlimited: bool = False
    warn_pcts: list[int] = Field(default_factory=lambda: [75, 90, 100], max_length=6)
    monthly_cost: float | None = Field(None, ge=0, le=100_000)
    overage_cost_per_gb: float | None = Field(None, ge=0, le=10_000)
    overage_note: str = Field("", max_length=200)
    daily_alert_gb: float | None = Field(None, gt=0, le=100_000)

    @field_validator("warn_pcts")
    @classmethod
    def _pcts(cls, v: list[int]) -> list[int]:
        if any(p < 1 or p > 200 for p in v):
            raise ValueError("Thresholds are percentages between 1 and 200.")
        return sorted(set(v))


@router.put("/plans/{provider}")
async def put_plan(request: Request, provider: str, body: PlanIn, user: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    if provider not in r.PROVIDERS:
        raise HTTPException(404, detail={"code": "not_found", "message": "Unknown provider."})
    if not body.unlimited and not body.allowance_gb:
        raise HTTPException(422, detail={"code": "no_allowance", "message": "Enter the monthly allowance, or choose Unlimited."})
    row = await db.get(DataPlan, provider)
    if row is None:
        row = DataPlan(provider=provider)
        db.add(row)
    for k, v in body.model_dump().items():
        setattr(row, k, v)
    audit.record(db, "network.plan_changed", actor_id=user.id, target=f"plan:{provider}", detail=body.model_dump())
    await db.commit()
    s = await _settings(request, db)
    return {"plans": await r.plan_status(db, s, r.utcnow())}


# ---- stays ----------------------------------------------------------------------------------
async def stay_usage(db: AsyncSession, s: NetworkSettings, start: datetime, end: datetime, top: int = 5) -> dict:
    now = r.utcnow()
    open_end = end >= now
    end = min(end, now)
    ifaces = r.interfaces(s)
    if end <= start:
        return {"started": False}
    w = await r.wan_window(db, list(ifaces.values()), start, end, open_end)
    out = {prov: {"down": w[i][0], "up": w[i][1], "total": w[i][0] + w[i][1]} for prov, i in ifaces.items()}
    combined = sum(v["total"] for v in out.values())
    days = max((end - start).total_seconds() / 86400, 1 / 24)
    dev = await r.device_window(db, start, end, open_end)
    rows = await r.device_rows(db, dev, now, include_hidden=True, devices_ok=False, owners={})
    rows = [x for x in rows if x["total_bytes"] > 0][:top]
    return {"started": True, "from": start, "to": end, **out, "combined": combined,
            "daily_avg": round(combined / max(days, 1.0)) if days >= 1 else combined, "days": round(days, 2),
            "top_devices": [{"id": x["id"], "name": x["name"], "total_bytes": x["total_bytes"]} for x in rows]}


@router.get("/stays")
async def stays(request: Request, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Internet use per stay (current and past stays), keyed by stay id. Compact, for the Stays page."""
    try:
        from rvcc.modules.reservations import timing
        from rvcc.modules.reservations.models import Stay
    except ImportError:  # pragma: no cover
        return {"stays": {}}
    s = await _settings(request, db)
    now = r.utcnow()
    rows = (await db.execute(select(Stay).where(Stay.cancelled_at.is_(None)).order_by(Stay.arrival_date.desc()).limit(60))).scalars()
    out = {}
    for st in rows:
        tm = timing.timing(st.arrival_date, st.departure_date, st.timezone, st.check_in_time, st.check_out_time, now)
        if tm.phase == "upcoming":
            continue
        u = await stay_usage(db, s, tm.check_in_at.astimezone(UTC), tm.check_out_at.astimezone(UTC), top=3)
        out[str(st.id)] = u
    return {"stays": out}


@router.get("/stays/{stay_id}")
async def stay(request: Request, stay_id: uuid.UUID, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    from rvcc.modules.reservations import timing
    from rvcc.modules.reservations.models import Stay

    st = await db.get(Stay, stay_id)
    if st is None:
        raise HTTPException(404, detail={"code": "not_found", "message": "Stay not found."})
    s = await _settings(request, db)
    tm = timing.timing(st.arrival_date, st.departure_date, st.timezone, st.check_in_time, st.check_out_time, r.utcnow())
    return {"stay_id": str(st.id), "name": st.name, "phase": tm.phase,
            **await stay_usage(db, s, tm.check_in_at.astimezone(UTC), tm.check_out_at.astimezone(UTC), top=8)}


# ---- diagnostics ----------------------------------------------------------------------------
@router.get("/diagnostics")
async def diagnostics(request: Request, _: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    from sqlalchemy import func

    from . import importer
    from .models import (ArchiveCheckpoint, DeviceHourly, DeviceInterval, IpHistory, UsageZone, WanDaily, WanHourly,
                         WanSample)

    now = r.utcnow()
    st = await r.collector_status(db)
    n_dev = (await db.execute(select(func.count()).select_from(NetDevice).where(NetDevice.merged_into_id.is_(None)))).scalar()
    n_int = (await db.execute(select(func.count()).select_from(DeviceInterval))).scalar()
    unattributed = (await db.execute(select(func.count()).select_from(DeviceInterval).where(DeviceInterval.device_id.is_(None)))).scalar()
    cps = {c.stream: c.position for c in (await db.execute(select(ArchiveCheckpoint))).scalars()}
    s = await _settings(request, db)
    tl_rows = (await db.execute(select(UsageZone).order_by(UsageZone.effective_from))).scalars().all()
    health = r.health(st, now, s)

    async def count(model) -> int:
        return (await db.execute(select(func.count()).select_from(model))).scalar() or 0

    arc_meta = (st["archive"].meta or {}) if "archive" in st else {}
    stored = {"wan_samples": await count(WanSample), "wan_hourly": await count(WanHourly), "wan_daily": await count(WanDaily),
              "device_intervals": n_int, "device_hourly": await count(DeviceHourly), "devices": await count(NetDevice),
              "ip_history": await count(IpHistory), "checkpoints": len(cps)}
    imported = {k: {"total": st[k].imported, "duplicates": st[k].duplicates, "malformed": st[k].malformed,
                    "stale_skipped": st[k].stale_skipped,
                    "last_run": (st[k].meta or {}).get("last_imported")} for k in ("wan", "devices") if k in st}
    out = {"now": now, "tz": (await timeline.load(db, s)).key, "tracked_devices": n_dev, "stored_intervals": n_int,
           "unattributed_intervals": unattributed, "interfaces": r.interfaces(s),
           "info_interfaces": dict(r.info_interfaces(s)), "archive_path": importer.archive_path(),
           "checkpoints": cps, "health": health,
           "summary": {
               "archive": health["archive"]["reason"],
               "last_successful_import": health["last_import"]["at"],
               "latest_wan_ts": health["latest_wan"]["at"],
               "latest_device_interval_ts": health["latest_interval"]["at"],
               "lag_s": health["sync"]["lag_s"],
               "stored": stored,
               "archive_rows": {k: arc_meta.get(f"{k}_rows") for k in ("wan", "traffic", "identities")},
               "imported": imported},
           "zones": [{"from": z.effective_from, "tz": z.tz, "source": z.source} for z in tl_rows]}
    for k in ("wan", "devices", "archive", "sync"):
        d = r.status_dict(st.get(k), now)
        if d is not None:
            d["raw"] = st[k].last_raw
        out[k] = d
    return out


@router.post("/refresh")
async def refresh(request: Request, user: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    """Import new archive rows now (otherwise every 30 seconds)."""
    from rvcc.db import db as database

    from . import importer

    s = await _settings(request, db)
    audit.record(db, "network.archive_refresh", actor_id=user.id)
    await db.commit()
    res = await importer.run(database.session, s, budget_s=10, registry=request.app.state.registry)
    if res.get("archive") != "ok":
        return {"ok": False, "detail": f"The archive is not available: {res.get('error')}"}
    errors = [k for k in ("wan", "devices") if "error" in (res.get(k) or {})]
    if errors:
        return {"ok": False, "detail": "Imported with errors (" + ", ".join(errors) + "). See Diagnostics."}
    behind = (res.get("devices") or {}).get("behind") or 0
    return {"ok": True, "detail": "Imported the latest archive rows." + (" Still catching up; more is imported every 30 seconds." if behind else "")}
