"""Propane: tank levels from Mopeka Pro Check sensors through Home Assistant. Monitoring only.

The first consumer of the Home Assistant module. Tanks, their capacity and which Home Assistant
entity provides each measurement are settings (seeded with this RV's two 30 lb cylinders), so
nothing is hardcoded in the web app. The fill percentage comes from Home Assistant's template
sensors; only when a tank has no usable percentage entity is it calculated from liquid height.

Readings come from the Home Assistant cache, never straight from Home Assistant. A sample per
tank is stored every few minutes so history reaches back months (Home Assistant keeps 10 days).

Spare tanks have no sensor. They are kept apart from the measured tanks, so they never count in the
totals, forecast or alerts: people say whether one is full, partly used or empty, and log its refills.
Refills of any tank can be logged with what they cost.
"""

import logging
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters import AdapterError
from rvcc.adapters.homeassistant import parse_history
from rvcc.core import audit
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
from .models import PropaneRefill, PropaneSample, SpareState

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


class SpareTank(BaseModel):
    """A tank with no sensor. Its state is what people last entered."""

    key: str = Field(min_length=1, max_length=24, pattern=r"^[a-z0-9_-]+$", title="Short id")
    location: str = Field(min_length=1, max_length=12, title="Label (e.g. Spare)")
    name: str = Field(min_length=1, max_length=60, title="Display name")
    capacity_lb: float = Field(20, gt=0, le=1000, title="Capacity (lb)")
    enabled: bool = True


def default_spares() -> list[SpareTank]:
    return [SpareTank(key="spare-20lb", location="Spare", name="Spare 20 lb Tank", capacity_lb=20)]


def default_tanks() -> list[TankConfig]:
    return [
        _mopeka("drv", "DRV", "DRV Side Tank", "5b05", "sensor.drv_side_tank_percentage"),
        _mopeka("psg", "PSG", "PSG Side Tank", "0d31", "sensor.psg_side_tank_percentage"),
    ]


STALE_DEFAULT = 120  # minutes; was 10 before 0.19.0


class PropaneSettings(BaseModel):
    tanks: list[TankConfig] = Field(default_factory=default_tanks, max_length=8, title="Tanks")
    spares: list[SpareTank] = Field(default_factory=default_spares, max_length=8, title="Spare tanks without a sensor")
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
        keys = [t.key for t in (*self.tanks, *self.spares)]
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

    def active_spares(self) -> list[SpareTank]:
        return [t for t in self.spares if t.enabled]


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


# ---- spare tanks and the refill log ------------------------------------------------------------
async def spare_views(session: AsyncSession, s: PropaneSettings) -> list[dict]:
    spares = s.active_spares()
    keys = [t.key for t in spares]
    states = {r.tank_key: r for r in (await session.execute(
        select(SpareState).where(SpareState.tank_key.in_(keys)))).scalars()}
    filled = dict((await session.execute(select(PropaneRefill.tank_key, func.max(PropaneRefill.filled_on))
                                         .where(PropaneRefill.tank_key.in_(keys)).group_by(PropaneRefill.tank_key))).all())
    return [{"key": t.key, "location": t.location, "name": t.name, "capacity_lb": t.capacity_lb,
             "state": states[t.key].state if t.key in states else None,
             "since": states[t.key].since if t.key in states else None,
             "last_refill": filled.get(t.key)} for t in spares]


async def _set_spare(session: AsyncSession, key: str, state: str, since: date) -> None:
    row = await session.get(SpareState, key)
    if row is None:
        session.add(SpareState(tank_key=key, state=state, since=since))
    elif row.state != state or state == "full":
        row.state, row.since = state, since


async def logged_refills(session: AsyncSession, first: date | None = None, last: date | None = None) -> list[PropaneRefill]:
    """Logged refills, newest first, optionally between two dates (inclusive)."""
    q = select(PropaneRefill)
    if first is not None:
        q = q.where(PropaneRefill.filled_on >= first)
    if last is not None:
        q = q.where(PropaneRefill.filled_on <= last)
    return list((await session.execute(
        q.order_by(PropaneRefill.filled_on.desc(), PropaneRefill.created_at.desc()))).scalars())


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
        "spares": await spare_views(db, s),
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


async def _changed(db: AsyncSession) -> None:
    await db.commit()
    await hub.broadcast(Event(id=uuid.uuid4(), type="telemetry.updated", payload={"module": MODULE}, created_at=ha_cache.now()))


class SpareStateIn(BaseModel):
    state: Literal["full", "partial", "empty"]
    on: date | None = None  # the person's own date; the server only knows UTC


def _not_ahead(v: date | None) -> date | None:
    # A day of slack: it can already be tomorrow where the person is.
    if v is not None and v > datetime.now(UTC).date() + timedelta(days=1):
        raise ValueError("The date is in the future.")
    return v


@router.put("/spares/{key}", status_code=204)
async def set_spare_state(key: str, body: SpareStateIn, request: Request, user: User = Depends(require_role(Role.member)),
                          db: AsyncSession = Depends(get_db)) -> None:
    """Say whether a spare tank is full, partly used or empty."""
    if key not in {t.key for t in settings_from(_registry(request)).spares}:
        raise HTTPException(404, detail={"code": "not_found", "message": "Spare tank not found."})
    today = datetime.now(UTC).date()
    on = body.on if body.on and abs(body.on - today) <= timedelta(days=1) else today
    await _set_spare(db, key, body.state, on)
    audit.record(db, "propane.spare_state", actor_id=user.id, target=key, detail={"state": body.state})
    await _changed(db)


class RefillIn(BaseModel):
    tank_key: str = Field(min_length=1, max_length=24)
    filled_on: date
    gallons: float | None = Field(None, gt=0, le=1000)
    cost: Decimal | None = Field(None, ge=0, le=Decimal("99999999.99"), decimal_places=2)
    place: str = Field("", max_length=120)
    notes: str = Field("", max_length=2000)

    _date = field_validator("filled_on")(_not_ahead)


def _refill_out(r: PropaneRefill, names: dict[str, tuple[str, str]]) -> dict:
    location, name = names.get(r.tank_key, (r.tank_name, r.tank_name))
    return {"id": str(r.id), "tank_key": r.tank_key, "location": location, "tank": name, "filled_on": r.filled_on,
            "gallons": r.gallons, "cost": None if r.cost is None else float(r.cost),
            "per_gallon": calc.per_gallon(r.cost, r.gallons), "place": r.place, "notes": r.notes}


@router.get("/refills")
async def refills(request: Request, tz: str = "UTC", _: User = Depends(current_user),
                  db: AsyncSession = Depends(get_db)) -> dict:
    """The refill log, what it cost this year, and refills the sensors saw that are not logged yet."""
    s = settings_from(_registry(request))
    rows = await logged_refills(db)
    names = {t.key: (t.location, t.name) for t in (*s.tanks, *s.spares)}
    capacity = {t.key: t.capacity_lb for t in s.tanks}
    zone = calc.zone_of(tz)
    est = await estimate(db, s, tz)
    seen = [{"tank_key": d["tank"], "location": d["location"], "on": d["at"].astimezone(zone).date(),
             "from_pct": d["from_pct"], "to_pct": d["to_pct"],
             "gallons": round((d["to_pct"] - d["from_pct"]) / 100 * capacity[d["tank"]] / calc.LB_PER_GALLON, 1)}
            for d in est["refills"]]
    year = ha_cache.now().astimezone(zone).year
    this_year = [r for r in rows if r.filled_on.year == year]
    return {
        "refills": [_refill_out(r, names) for r in rows],
        "unlogged": calc.unlogged(seen, [(r.tank_key, r.filled_on) for r in rows]),
        "year": {"year": year, "count": len(this_year), **calc.cost_summary([(r.cost, r.gallons) for r in this_year])},
    }


async def _save_refill(db: AsyncSession, request: Request, r: PropaneRefill, body: RefillIn) -> None:
    s = settings_from(_registry(request))
    tank = next((t for t in (*s.tanks, *s.spares) if t.key == body.tank_key), None)
    if tank is None and body.tank_key != r.tank_key:  # an old entry may keep a tank that was removed since
        raise HTTPException(404, detail={"code": "not_found", "message": "Tank not found."})
    r.tank_key, r.filled_on, r.gallons, r.cost = body.tank_key, body.filled_on, body.gallons, body.cost
    r.place, r.notes = body.place.strip(), body.notes.strip()
    if tank is not None:
        r.tank_name = tank.name


@router.post("/refills", status_code=201)
async def add_refill(request: Request, body: RefillIn, user: User = Depends(require_role(Role.adult)),
                     db: AsyncSession = Depends(get_db)) -> dict:
    """Log a refill. A spare tank counts as full from that day, unless its state was changed later."""
    r = PropaneRefill(id=uuid.uuid4(), created_by=user.id)
    await _save_refill(db, request, r, body)
    db.add(r)
    if r.tank_key in {t.key for t in settings_from(_registry(request)).spares}:
        state = await db.get(SpareState, r.tank_key)
        if state is None or state.since <= r.filled_on:
            await _set_spare(db, r.tank_key, "full", r.filled_on)
    audit.record(db, "propane.refill_add", actor_id=user.id, target=str(r.id), detail={"tank": r.tank_name})
    await _changed(db)
    return {"id": str(r.id)}


async def _refill(db: AsyncSession, refill_id: uuid.UUID) -> PropaneRefill:
    r = await db.get(PropaneRefill, refill_id)
    if r is None:
        raise HTTPException(404, detail={"code": "not_found", "message": "Refill not found."})
    return r


@router.put("/refills/{refill_id}", status_code=204)
async def update_refill(request: Request, refill_id: uuid.UUID, body: RefillIn,
                        user: User = Depends(require_role(Role.adult)), db: AsyncSession = Depends(get_db)) -> None:
    r = await _refill(db, refill_id)
    await _save_refill(db, request, r, body)
    audit.record(db, "propane.refill_update", actor_id=user.id, target=str(r.id), detail={"tank": r.tank_name})
    await _changed(db)


@router.delete("/refills/{refill_id}", status_code=204)
async def delete_refill(refill_id: uuid.UUID, user: User = Depends(require_role(Role.adult)),
                        db: AsyncSession = Depends(get_db)) -> None:
    r = await _refill(db, refill_id)
    await db.delete(r)
    audit.record(db, "propane.refill_delete", actor_id=user.id, target=str(refill_id), detail={"tank": r.tank_name})
    await _changed(db)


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
    id=MODULE, name="Propane", version="0.36.0",
    description="Propane tank levels, sensor health, history and estimated use, from Mopeka sensors in Home Assistant. Spare tanks and refill prices are kept by hand.",
    depends_on=("control_center", HA), settings_model=PropaneSettings,
    nav=[NavEntry(id="propane.page", label="Propane", path="/propane", icon="flame")],
    cards=[CardSpec(id="propane.card", title="Propane", default_order=19)],
    router=router, alert_conditions=alert_conditions,
    jobs=[JobSpec(name="check", interval_seconds=60, run=check_job)],
)
