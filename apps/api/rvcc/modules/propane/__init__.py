"""Propane: tank levels from Mopeka Pro Check sensors through Home Assistant. Monitoring only.

The first consumer of the Home Assistant module. Tanks, their capacity and which Home Assistant
entity provides each measurement are settings (seeded with this RV's two 30 lb cylinders), so
nothing is hardcoded in the web app. The fill percentage comes from Home Assistant's template
sensors; only when a tank has no usable percentage entity is it calculated from liquid height.

Readings come from the Home Assistant cache, never straight from Home Assistant. A sample per
tank is stored every few minutes so history reaches back months (Home Assistant keeps 10 days).
"""

import logging
import time
import uuid
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters import AdapterError
from rvcc.adapters.homeassistant import parse_history
from rvcc.core.contract import AlertCondition, CardSpec, JobContext, JobSpec, ModuleManifest, NavEntry
from rvcc.core.deps import current_user, require_role
from rvcc.core.events import Event
from rvcc.core.models import Role, User
from rvcc.core.realtime import hub
from rvcc.db import db as database
from rvcc.db import get_db
from rvcc.modules.homeassistant import MODULE as HA, NotSetUp, client_for
from rvcc.modules.homeassistant import cache as ha_cache
from rvcc.modules.homeassistant.models import HAConnection

from . import calc
from .models import PropaneSample

log = logging.getLogger("rvcc.propane")

MODULE = "propane"
MEASURES = ("percent", "height", "temperature", "battery", "quality")


class FloorplanPosition(BaseModel):
    x: float = Field(ge=0, le=100, title="Across the floorplan (%)")
    y: float = Field(ge=0, le=100, title="Down the floorplan (%)")


class TankConfig(BaseModel):
    key: str = Field(min_length=1, max_length=24, pattern=r"^[a-z0-9_-]+$", title="Short id")
    location: str = Field(min_length=1, max_length=12, title="Location label (e.g. DRV)")
    name: str = Field(min_length=1, max_length=60, title="Display name")
    capacity_lb: float = Field(30, gt=0, le=1000, title="Capacity (lb)")
    percent_entity: str | None = Field(None, max_length=255, title="Fill percentage entity")
    height_entity: str | None = Field(None, max_length=255, title="Liquid height entity")
    temperature_entity: str | None = Field(None, max_length=255, title="Temperature entity")
    battery_entity: str | None = Field(None, max_length=255, title="Battery entity")
    quality_entity: str | None = Field(None, max_length=255, title="Reading quality entity")
    enabled: bool = True
    # Where the tank's percent shows on the RV floorplan (shared with Compass Connect), in %.
    floorplan: FloorplanPosition | None = Field(None, title="Floorplan position")

    @field_validator("percent_entity", "height_entity", "temperature_entity", "battery_entity", "quality_entity")
    @classmethod
    def _entity(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        return v or None

    def entity(self, measure: str) -> str | None:
        return getattr(self, f"{measure}_entity")


def _mopeka(key: str, location: str, name: str, suffix: str, helper: str) -> TankConfig:
    base = f"sensor.basement_pro_check_{suffix}"
    return TankConfig(key=key, location=location, name=name, capacity_lb=30, percent_entity=helper,
                      height_entity=f"{base}_tank_level", temperature_entity=f"{base}_temperature",
                      battery_entity=f"{base}_battery", quality_entity=f"{base}_reading_quality")


def default_tanks() -> list[TankConfig]:
    return [
        _mopeka("drv", "DRV", "DRV Side Tank", "5b05", "sensor.drv_side_tank_percentage"),
        _mopeka("psg", "PSG", "PSG Side Tank", "0d31", "sensor.psg_side_tank_percentage"),
    ]


STALE_DEFAULT = 120  # minutes; was 10 before 0.19.0


class PropaneSettings(BaseModel):
    tanks: list[TankConfig] = Field(default_factory=default_tanks, max_length=8, title="Tanks")
    height_fallback: bool = Field(True, title="Calculate % from liquid height when there is no percentage entity")
    full_height_in: float = Field(15, gt=0, le=100, title="Liquid height of a full tank (in), for that calculation")
    low_pct: float = Field(20, ge=0, le=100, title="Low propane (%)")
    critical_pct: float = Field(10, ge=0, le=100, title="Critical propane (%)")
    battery_low_pct: float = Field(20, ge=0, le=100, title="Low sensor battery (%)")
    battery_critical_pct: float = Field(10, ge=0, le=100, title="Critical sensor battery (%)")
    quality_poor_pct: float = Field(50, ge=0, le=100, title="Poor reading quality below (%)")
    # Mopeka sensors report rarely when the level does not change, so a short limit raises false alarms.
    stale_minutes: float = Field(STALE_DEFAULT, ge=1, le=1440, title="Stale after (minutes without a report)")
    sensor_alert_level: Literal["off", "info", "warning"] = Field(
        "info", title="Sensor not reporting: alert level",
        description="info shows it in Alerts without announcing it (speakers announce warning and critical by default).")
    alerts: bool = Field(True, title="Raise alerts")
    sample_minutes: int = Field(5, ge=1, le=60, title="History: store a sample every (minutes)")
    keep_days: int = Field(400, ge=7, le=3650, title="History: keep (days)")
    refill_min_pct: float = Field(15, ge=3, le=100, title="Refill: a rise of at least (%)")
    # An empty Mopeka tank has no liquid to measure, so its reading jumps around (0%, then 20%, then 0%).
    # Once a tank has gone critical, its level alerts hold quietly until it reads this high again.
    rearm_pct: float = Field(80, ge=0, le=100, title="After a critical alert: alert again only once refilled to (%)")
    forecast_min_days: float = Field(3, ge=1, le=60, title="Forecast: needs at least (days of readings)")

    @model_validator(mode="before")
    @classmethod
    def _upgrade(cls, data):
        # Settings saved before 0.19.0 carry the old 10-minute default: move them to the new default once.
        if isinstance(data, dict) and "sensor_alert_level" not in data and data.get("stale_minutes") == 10:
            data = {**data, "stale_minutes": STALE_DEFAULT}
        return data

    @model_validator(mode="after")
    def _check(self):
        keys = [t.key for t in self.tanks]
        if len(keys) != len(set(keys)):
            raise ValueError("Each tank needs its own short id.")
        if self.critical_pct > self.low_pct:
            raise ValueError("Critical propane must be at or below low propane.")
        if self.battery_critical_pct > self.battery_low_pct:
            raise ValueError("Critical battery must be at or below low battery.")
        return self

    def thresholds(self) -> calc.Thresholds:
        return calc.Thresholds(self.low_pct, self.critical_pct, self.battery_low_pct, self.battery_critical_pct,
                               self.quality_poor_pct, self.stale_minutes)

    def active_tanks(self) -> list[TankConfig]:
        return [t for t in self.tanks if t.enabled]


def settings_from(registry) -> PropaneSettings:
    return PropaneSettings.model_validate(registry.settings_for(MODULE) if registry is not None else {})


# ---- current state ---------------------------------------------------------------------------
async def _last_samples(session: AsyncSession, keys: list[str]) -> dict[str, PropaneSample]:
    if not keys:
        return {}
    newest = (select(PropaneSample.tank_key, func.max(PropaneSample.at).label("at"))
              .where(PropaneSample.tank_key.in_(keys)).group_by(PropaneSample.tank_key).subquery())
    rows = (await session.execute(select(PropaneSample).join(
        newest, (PropaneSample.tank_key == newest.c.tank_key) & (PropaneSample.at == newest.c.at)))).scalars()
    return {r.tank_key: r for r in rows}


def _measure(v: ha_cache.EntityValue | None) -> calc.Measure:
    if v is None:
        return calc.Measure()
    return calc.Measure(v.value, v.unit, v.available and v.value is not None, v.found, v.reported_at)


async def snapshot(session: AsyncSession, s: PropaneSettings, at: datetime | None = None,
                   ha_enabled: bool = True) -> dict:
    at = at or ha_cache.now()
    tanks = s.active_tanks()
    ids = [t.entity(m) for t in tanks for m in MEASURES]
    values = await ha_cache.values(session, [i for i in ids if i]) if ha_enabled else {}
    last = await _last_samples(session, [t.key for t in tanks])
    views = []
    for t in tanks:
        lk = last.get(t.key)
        ti = calc.TankInput(t.key, t.location, t.name, t.capacity_lb,
                            **{m: _measure(values.get(t.entity(m) or "")) for m in MEASURES},
                            last_known={"percent": lk.percent, "lb": lk.lb, "at": lk.at} if lk else None)
        view = calc.tank_view(ti, s.thresholds(), at, full_height_in=s.full_height_in,
                              height_fallback=s.height_fallback)
        view["floorplan"] = t.floorplan.model_dump() if t.floorplan else None
        views.append(view)
    return {"tanks": views, "combined": calc.combined_view(views), "at": at}


# ---- sampling --------------------------------------------------------------------------------
_last_written: dict[str, datetime] = {}


async def record(session: AsyncSession, registry) -> dict:
    """Store a sample for each current tank (at most every sample_minutes) and tell screens."""
    s = settings_from(registry)
    snap = await snapshot(session, s, ha_enabled=registry is None or registry.is_enabled(HA))
    at = snap["at"]
    known = await _last_samples(session, [t["key"] for t in snap["tanks"] if t["key"] not in _last_written])
    for k, row in known.items():
        _last_written[k] = row.at
    wrote = False
    for t in snap["tanks"]:
        if not t["is_current"]:
            continue
        prev = _last_written.get(t["key"])
        if prev is not None and at - prev < timedelta(minutes=s.sample_minutes) - timedelta(seconds=5):
            continue
        session.add(PropaneSample(tank_key=t["key"], at=at, percent=t["percent"], lb=t["remaining_lb"],
                                  height_in=t["height_in"], temp_c=t["temp_c"], battery=t["battery_pct"],
                                  quality=t["quality_pct"], source="live"))
        _last_written[t["key"]] = at
        wrote = True
    if wrote:
        await session.commit()
        _estimate_cache.clear()
    await hub.broadcast(Event(id=uuid.uuid4(), type="telemetry.updated", payload={"module": MODULE}, created_at=at))
    return snap


async def _on_ha_update(session: AsyncSession, changed: set[str], registry) -> None:
    await record(session, registry)


ha_cache.on_update(MODULE, _on_ha_update)

_import_tried: set[str] = set()


async def check_job(ctx: JobContext) -> None:
    """Keeps samples and staleness moving even when Home Assistant stops answering; prunes old history."""
    async with database.session() as session:
        await record(session, ctx.registry)
        s = settings_from(ctx.registry)
        await session.execute(delete(PropaneSample).where(PropaneSample.at < ha_cache.now() - timedelta(days=s.keep_days)))
        await session.commit()
        # First run with a new tank: fill history from Home Assistant's recorder (10 days by default).
        fresh = [t for t in s.active_tanks() if t.key not in _import_tried]
        if fresh and ctx.registry is not None and ctx.registry.is_enabled(HA):
            counts = dict((await session.execute(
                select(PropaneSample.tank_key, func.count()).where(PropaneSample.source == "import")
                .group_by(PropaneSample.tank_key))).all())
            todo = [t for t in fresh if not counts.get(t.key)]
            _import_tried.update(t.key for t in fresh)
            if todo:
                full = {**ctx.registry.settings_for(HA), **await ctx.registry.full_settings(session, HA)}
                try:
                    await import_history(session, s, full, todo, days=10)
                except (NotSetUp, AdapterError) as exc:
                    _import_tried.difference_update(t.key for t in todo)  # try again next time
                    log.info("propane history import skipped: %s", exc)


async def import_history(session: AsyncSession, s: PropaneSettings, ha_settings: dict,
                         tanks: list[TankConfig], days: int = 10) -> dict[str, int]:
    """Fill samples from Home Assistant's history, before the first live sample of each tank."""
    end = ha_cache.now()
    start = end - timedelta(days=days)
    ids = sorted({t.entity(m) for t in tanks for m in MEASURES if t.entity(m)})
    async with client_for(ha_settings) as client:
        series = parse_history(await client.history(ids, start, end))
    first = dict((await session.execute(select(PropaneSample.tank_key, func.min(PropaneSample.at))
                                        .where(PropaneSample.source == "live").group_by(PropaneSample.tank_key))).all())
    have_import = dict((await session.execute(select(PropaneSample.tank_key, func.count())
                                              .where(PropaneSample.source == "import")
                                              .group_by(PropaneSample.tank_key))).all())
    step = timedelta(minutes=s.sample_minutes)
    out = {}
    for t in tanks:
        if have_import.get(t.key):
            out[t.key] = 0
            continue
        stop = first.get(t.key) or end
        cursors = {m: _StepSeries(series.get(t.entity(m) or "", [])) for m in MEASURES}
        # History has no units; use each entity's current unit from the cache.
        units = {k: v.unit for k, v in (await ha_cache.values(
            session, [t.height_entity or "", t.temperature_entity or ""])).items()}
        n, at = 0, start
        while at < stop:
            vals = {m: cursors[m].at(at) for m in MEASURES}
            height_in = calc.to_inches(vals["height"], units.get(t.height_entity or "") or "in")
            pct = vals["percent"]
            if pct is None and s.height_fallback and height_in is not None:
                pct = calc.pct_from_height(height_in, s.full_height_in)
            if pct is not None:
                pct = calc.clamp_pct(pct)
                session.add(PropaneSample(
                    tank_key=t.key, at=at, percent=round(pct, 1), lb=round(pct / 100 * t.capacity_lb, 2),
                    height_in=height_in, temp_c=calc.to_celsius(vals["temperature"], units.get(t.temperature_entity or "")),
                    battery=vals["battery"], quality=vals["quality"], source="import"))
                n += 1
            at += step
        out[t.key] = n
    await session.commit()
    _estimate_cache.clear()
    return out


class _StepSeries:
    """Value of a state-change series at a time (held until the next change; unavailable = no value)."""

    def __init__(self, points: list[tuple[datetime, str]]) -> None:
        self.points, self.i = points, -1

    def at(self, t: datetime) -> float | None:
        while self.i + 1 < len(self.points) and self.points[self.i + 1][0] <= t:
            self.i += 1
        return ha_cache.to_number(self.points[self.i][1]) if self.i >= 0 else None


# ---- history and estimates -------------------------------------------------------------------
RANGES = {"24h": 1, "7d": 7, "30d": 30, "90d": 90}
_estimate_cache: dict[tuple, tuple[float, dict]] = {}


async def _points(session: AsyncSession, keys: list[str], since: datetime) -> dict[str, list[PropaneSample]]:
    rows = (await session.execute(select(PropaneSample).where(PropaneSample.tank_key.in_(keys), PropaneSample.at >= since)
                                  .order_by(PropaneSample.at))).scalars().all()
    out: dict[str, list[PropaneSample]] = {k: [] for k in keys}
    for r in rows:
        out[r.tank_key].append(r)
    return out


async def estimate(session: AsyncSession, s: PropaneSettings, tz: str = "UTC", days: int = 30) -> dict:
    key = (tz, days, tuple((t.key, t.capacity_lb) for t in s.active_tanks()), s.refill_min_pct, s.forecast_min_days)
    hit = _estimate_cache.get(key)
    if hit and time.monotonic() - hit[0] < 600:
        return hit[1]
    now = ha_cache.now()
    tanks = s.active_tanks()
    pts = await _points(session, [t.key for t in tanks], now - timedelta(days=max(days, 1) + 1))
    est = calc.consumption(
        [calc.TankHistory(t.key, t.location, t.capacity_lb, [(p.at, p.percent) for p in pts[t.key]]) for t in tanks],
        now=now, refill_min_pct=s.refill_min_pct, min_days=s.forecast_min_days, tz=tz, window_days=min(days, 30))
    _estimate_cache[key] = (time.monotonic(), est)
    return est


# ---- alerts ----------------------------------------------------------------------------------
HYSTERESIS = {"level": 2.0, "battery": 2.0, "quality": 5.0}


async def alert_conditions(session: AsyncSession, registry) -> list[AlertCondition]:
    from rvcc.modules.control_center.models import Alert

    s = settings_from(registry)
    if not s.alerts:
        return []
    active = {a.key: a for a in (await session.execute(
        select(Alert).where(Alert.cleared_at.is_(None), Alert.key.like("propane:%")))).scalars()}
    snap = await snapshot(session, s, ha_enabled=registry is None or registry.is_enabled(HA))
    # Sensor problems only count while Home Assistant itself answers; otherwise its own alert says so.
    conn = await session.get(HAConnection, 1)
    ha_ok = conn is not None and conn.last_success_at is not None and not conn.consecutive_failures
    return conditions(snap["tanks"], s, active, sensors=ha_ok)


def conditions(tanks: list[dict], s: PropaneSettings, active: dict, sensors: bool = True) -> list[AlertCondition]:
    """Pure: alert conditions for the tank views. Already-raised alerts get a small margin before clearing."""
    out: list[AlertCondition] = []
    th = s.thresholds()

    def add(key, sev, title, detail=""):
        out.append(AlertCondition(key, sev, title, detail, MODULE, None))

    def keep(key):  # sensor stale or gone: keep a raised level alert rather than clear and re-raise it
        if key in active:
            a = active[key]
            add(key, a.severity, a.title, a.detail)

    for t in tanks:
        name, k = t["name"], f"propane:{t['key']}"
        if not t["is_current"]:
            keep(f"{k}:level")
            keep(f"{k}:battery")
            what = "not found in Home Assistant" if t["availability"] == "not_found" else \
                "unavailable" if t["availability"] == "unavailable" else "not reporting"
            detail = f"Last reading {t['percent']:g}% (kept, marked stale)." if t["percent"] is not None else ""
            if sensors and s.sensor_alert_level != "off":
                add(f"{k}:sensor", s.sensor_alert_level, f"Propane sensor {what}: {name}", detail)
            elif not sensors:
                keep(f"{k}:sensor")
            continue
        pct = t["percent"]
        m = HYSTERESIS["level"]
        level = active.get(f"{k}:level")
        rearm = max(s.rearm_pct, th.low_pct + m)  # never below where the low alert would clear anyway
        if level is not None and level.severity == "critical" and pct < rearm:
            # Already announced as critical. Hold that one alert (no clear, no re-raise, no new announcement)
            # through the jumpy readings of an empty tank until it is refilled.
            add(f"{k}:level", "critical", f"Propane critical: {name}",
                f"Last reading {pct:.0f}%. No more alerts for this tank until it reads {rearm:g}% or more "
                "after a refill.")
        elif pct <= th.critical_pct + (m if f"{k}:level" in active and active[f"{k}:level"].severity == "critical" else 0):
            add(f"{k}:level", "critical", f"Propane critical: {name} {pct:.0f}%", f"About {t['remaining_lb']:g} lb left (estimate).")
        elif pct <= th.low_pct + (m if f"{k}:level" in active else 0):
            add(f"{k}:level", "warning", f"Propane low: {name} {pct:.0f}%", f"About {t['remaining_lb']:g} lb left (estimate).")
        b = t["battery_pct"]
        if b is not None:
            m = HYSTERESIS["battery"] if f"{k}:battery" in active else 0
            if b <= th.battery_critical_pct + (m if active.get(f"{k}:battery") and active[f"{k}:battery"].severity == "critical" else 0):
                add(f"{k}:battery", "critical", f"Propane sensor battery critical: {name} {b:.0f}%")
            elif b <= th.battery_low_pct + m:
                add(f"{k}:battery", "warning", f"Propane sensor battery low: {name} {b:.0f}%")
        q = t["quality_pct"]
        if q is not None and q < th.quality_poor_pct + (HYSTERESIS["quality"] if f"{k}:quality" in active else 0):
            add(f"{k}:quality", "info", f"Propane reading quality poor: {name} {q:.0f}%",
                "The ultrasonic reading may be off. Check that the sensor sits level and centered under the tank.")
    return out


# ---- API -------------------------------------------------------------------------------------
router = APIRouter(prefix="/api/propane", tags=["propane"])


def _registry(request: Request):
    return request.app.state.registry


@router.get("/current")
async def current(request: Request, tz: str = "UTC", _: User = Depends(current_user),
                  db: AsyncSession = Depends(get_db)) -> dict:
    reg = _registry(request)
    s = settings_from(reg)
    snap = await snapshot(db, s, ha_enabled=reg.is_enabled(HA))
    est = await estimate(db, s, tz)
    c = snap["combined"]
    return snap | {
        "thresholds": {k: getattr(s, k) for k in ("low_pct", "critical_pct", "battery_low_pct", "battery_critical_pct",
                                                  "quality_poor_pct", "stale_minutes", "rearm_pct")},
        "estimate": {"avg_lb_per_day": est["avg_lb_per_day"], "forecast_ok": est["forecast_ok"], "reason": est["reason"],
                     "days_remaining": calc.days_remaining(c["remaining_lb"], est, c["complete"])},
        "homeassistant_enabled": reg.is_enabled(HA),
    }


class Positions(BaseModel):
    positions: dict[str, FloorplanPosition | None]


@router.put("/positions")
async def set_positions(body: Positions, request: Request, user: User = Depends(require_role(Role.admin)),
                        db: AsyncSession = Depends(get_db)) -> dict:
    """Place (or remove, with null) tank percentages on the RV floorplan. Positions are percentages."""
    reg = _registry(request)
    s = settings_from(reg)
    known = {t.key for t in s.tanks}
    unknown = [k for k in body.positions if k not in known]
    if unknown:
        raise HTTPException(404, detail={"code": "not_found", "message": f"No tank {', '.join(unknown)}."})
    tanks = [t.model_copy(update={"floorplan": body.positions[t.key]}) if t.key in body.positions else t for t in s.tanks]
    await reg.update_settings(db, MODULE, {"tanks": [t.model_dump(mode="json") for t in tanks]}, user.id)
    await hub.broadcast(Event(id=uuid.uuid4(), type="telemetry.updated", payload={"module": MODULE}, created_at=ha_cache.now()))
    return {"positions": {t.key: t.floorplan.model_dump() for t in tanks if t.floorplan}}


@router.get("/history")
async def history(request: Request, range: Literal["24h", "7d", "30d", "90d"] = "24h", tz: str = "UTC",
                  _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    s = settings_from(_registry(request))
    tanks = s.active_tanks()
    end = ha_cache.now()
    start = end - timedelta(days=RANGES[range])
    pts = await _points(db, [t.key for t in tanks], start)
    series = {}
    for t in tanks:
        rows = [(p.at, {"percent": p.percent, "lb": p.lb, "temp_c": p.temp_c, "battery": p.battery,
                        "quality": p.quality}) for p in pts[t.key]]
        series[t.key] = calc.downsample(rows, start, end)
    # Combined: only where every tank has a sample in the same bucket (never assume a missing tank is empty).
    combined = []
    by_t = [{p["t"]: p for p in series[t.key]} for t in tanks]
    if by_t:
        cap = sum(t.capacity_lb for t in tanks)
        for stamp in sorted(set.intersection(*(set(b) for b in by_t))):
            lb = sum(b[stamp]["lb"] for b in by_t)
            combined.append({"t": stamp, "lb": round(lb, 2), "percent": round(lb / cap * 100, 1)})
    est = await estimate(db, s, tz, days=max(30, RANGES[range]))
    since_day = start.date().isoformat()
    return {
        "range": range, "start": start, "end": end,
        "tanks": [{"key": t.key, "location": t.location, "name": t.name, "capacity_lb": t.capacity_lb} for t in tanks],
        "series": series, "combined": combined,
        "daily": [d for d in est["daily"] if d["date"] >= since_day],
        "refills": [r for r in est["refills"] if r["at"] >= start],
        "estimate": {k: est[k] for k in ("avg_lb_per_day", "forecast_ok", "reason", "span_days", "used_lb")},
    }


@router.get("/diagnostics")
async def diagnostics(request: Request, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Each tank's mapped Home Assistant entities as they are in the cache, plus stored history counts."""
    reg = _registry(request)
    s = settings_from(reg)
    ids = [t.entity(m) for t in s.active_tanks() for m in MEASURES]
    values = await ha_cache.values(db, [i for i in ids if i])
    counts = dict((await db.execute(select(PropaneSample.tank_key, func.count()).group_by(PropaneSample.tank_key))).all())
    oldest = dict((await db.execute(select(PropaneSample.tank_key, func.min(PropaneSample.at))
                                    .group_by(PropaneSample.tank_key))).all())
    return {"tanks": [{
        "key": t.key, "name": t.name, "samples": counts.get(t.key, 0), "history_since": oldest.get(t.key),
        "entities": [{"measure": m, **(values[t.entity(m)].out() if t.entity(m) in values else
                                       {"entity_id": None, "found": False, "available": False})} for m in MEASURES],
    } for t in s.active_tanks()]}


@router.post("/import-history")
async def import_now(request: Request, days: int = Query(10, ge=1, le=90), _: User = Depends(require_role(Role.admin)),
                     db: AsyncSession = Depends(get_db)) -> dict:
    reg = _registry(request)
    s = settings_from(reg)
    full = {**reg.settings_for(HA), **await reg.full_settings(db, HA)}
    try:
        counts = await import_history(db, s, full, s.active_tanks(), days)
    except NotSetUp as exc:
        raise HTTPException(400, detail={"code": "not_set_up", "message": str(exc)}) from exc
    except AdapterError as exc:
        raise HTTPException(502, detail={"code": "homeassistant_error", "message": str(exc)}) from exc
    return {"imported": counts}


manifest = ModuleManifest(
    id=MODULE, name="Propane", version="0.8.0",
    description="Propane tank levels, sensor health, history and estimated use, from Mopeka sensors in Home Assistant.",
    depends_on=("control_center", HA), settings_model=PropaneSettings,
    nav=[NavEntry(id="propane.page", label="Propane", path="/propane", icon="flame")],
    cards=[CardSpec(id="propane.card", title="Propane", default_order=19)],
    router=router, alert_conditions=alert_conditions,
    jobs=[JobSpec(name="check", interval_seconds=60, run=check_job)],
)
