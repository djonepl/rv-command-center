"""TBB Power: TBB devices (SF100-50 solar charger, NH2000L inverter) through Home Assistant. Read-only.

Readings come from the TBB Power custom integration in Home Assistant, via the Home Assistant
module's server-side cache. This module never talks to Home Assistant for live values itself and
never sends anything to it: it asks the Home Assistant module to watch its entities (read every
fast_poll_seconds, 5 s by default) and is called back when they change.

Devices and which entity provides each measurement are settings (seeded with the TBB Power v0.2.3
entities). Device kinds and their measurements are in devices.py. Device status comes from the
integration's last_successful_communication entity (see devices.device_view).

A missing, unavailable, unknown or stale reading is reported as such and never replaced by 0.
History is stored here (a row per device every sample_seconds), since Home Assistant keeps 10 days.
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
from rvcc.core.contract import CardSpec, JobContext, JobSpec, ModuleManifest, NavEntry
from rvcc.core.deps import current_user, require_role
from rvcc.core.events import Event
from rvcc.core.models import Role, User
from rvcc.core.realtime import hub
from rvcc.db import db as database
from rvcc.db import get_db
from rvcc.modules.homeassistant import MODULE as HA, NotSetUp, client_for, connection_info
from rvcc.modules.homeassistant import cache as ha_cache

from . import devices as dev
from .models import TBBSample

log = logging.getLogger("rvcc.tbb_power")

MODULE = "tbb_power"


class DeviceConfig(BaseModel):
    key: str = Field(min_length=1, max_length=24, pattern=r"^[a-z0-9_-]+$", title="Short id")
    name: str = Field(min_length=1, max_length=60, title="Display name")
    model: str = Field("", max_length=40, title="Model")
    kind: str = Field(title="Device kind")
    entities: dict[str, str | None] = Field(default_factory=dict, title="Home Assistant entity per measurement")
    rated_power_w: float | None = Field(None, gt=0, le=100000, title="Nominal capacity (W)",
                                        description="From the nameplate. Shown as a rating only.")
    enabled: bool = True

    @field_validator("kind")
    @classmethod
    def _kind(cls, v: str) -> str:
        if v not in dev.KINDS:
            raise ValueError(f"Unknown device kind {v!r}. Known: {', '.join(dev.KINDS)}.")
        return v

    @model_validator(mode="after")
    def _entities(self):
        kind = dev.KINDS[self.kind]
        unknown = [k for k in self.entities if kind.measure(k) is None]
        if unknown:
            raise ValueError(f"{self.name}: {', '.join(unknown)} is not a measurement of a {kind.label}.")
        self.entities = {m.key: ((self.entities.get(m.key) or "").strip() or None) for m in kind.measures}
        return self

    def entity(self, measure: str) -> str | None:
        return self.entities.get(measure)

    def ids(self) -> list[str]:
        return [e for e in self.entities.values() if e]


def default_devices() -> list[DeviceConfig]:
    return [DeviceConfig(key="solar", name="Solar charger", model="SF100-50", kind=dev.SOLAR_CHARGER.key,
                         entities=dict(dev.SOLAR_CHARGER.defaults)),
            DeviceConfig(key="inverter", name="Inverter", model="NH2000L-LV-BYP", kind=dev.INVERTER.key,
                         entities=dict(dev.INVERTER.defaults), rated_power_w=2000)]


class TBBSettings(BaseModel):
    devices: list[DeviceConfig] = Field(default_factory=default_devices, max_length=12, title="Devices")
    online_within_seconds: int = Field(15, ge=2, le=3600, title="Online: communication within (seconds)")
    stale_after_seconds: int = Field(45, ge=3, le=7200, title="Stale: no communication for (seconds)",
                                     description="Between the two: degraded.")
    fallback_stale_seconds: int = Field(60, ge=10, le=7200, title="Devices without a communication entity: "
                                        "stale after (seconds without a report)")
    sample_seconds: int = Field(60, ge=10, le=3600, title="History: store a sample every (seconds)")
    keep_days: int = Field(365, ge=7, le=3650, title="History: keep (days)")

    @model_validator(mode="after")
    def _unique(self):
        keys = [d.key for d in self.devices]
        if len(keys) != len(set(keys)):
            raise ValueError("Each device needs its own short id.")
        if self.stale_after_seconds <= self.online_within_seconds:
            raise ValueError("Stale must be later than online.")
        return self

    def freshness(self) -> dev.Freshness:
        return dev.Freshness(self.online_within_seconds, self.stale_after_seconds, self.fallback_stale_seconds)

    def active(self) -> list[DeviceConfig]:
        return [d for d in self.devices if d.enabled]


def settings_from(registry) -> TBBSettings:
    return TBBSettings.model_validate(registry.settings_for(MODULE) if registry is not None else {})


def _watched(registry) -> list[str]:
    return [e for d in settings_from(registry).active() for e in d.ids()]


ha_cache.watch(MODULE, _watched)


# ---- current state -----------------------------------------------------------------------------
def _reading(entity_id: str | None, v: ha_cache.EntityValue | None) -> dev.Reading:
    if not entity_id:
        return dev.Reading(None)
    if v is None:
        return dev.Reading(entity_id)
    return dev.Reading(entity_id, v.found, v.available, v.value, v.state, v.unit, v.reported_at)


async def snapshot(session: AsyncSession, registry, s: TBBSettings | None = None, at: datetime | None = None) -> dict:
    s = s or settings_from(registry)
    at = at or ha_cache.now()
    conn = await connection_info(session, registry)
    devices = s.active()
    values = await ha_cache.values(session, [e for d in devices for e in d.ids()])
    views = [dev.device_view(d.key, d.name, d.model, dev.KINDS[d.kind],
                             {m.key: _reading(d.entity(m.key), values.get(d.entity(m.key) or ""))
                              for m in dev.KINDS[d.kind].measures}, at, s.freshness(), conn["state"],
                             extra={"rated_power_w": d.rated_power_w})
             for d in devices]
    return {
        "at": at, "devices": views,
        "connection": {k: conn[k] for k in ("state", "last_success_at", "last_attempt_at", "last_error",
                                            "consecutive_failures", "fast_poll_seconds")},
    }


async def _broadcast(at: datetime) -> None:
    await hub.broadcast(Event(id=uuid.uuid4(), type="telemetry.updated", payload={"module": MODULE}, created_at=at))


async def _on_ha_update(session: AsyncSession, changed: set[str], registry) -> None:
    """Tell screens when one of our entities changed, or when the connection changed (changed is empty)."""
    ours = set(_watched(registry))
    if not changed or changed & ours:
        await _broadcast(ha_cache.now())


ha_cache.on_update(MODULE, _on_ha_update)


# ---- history -----------------------------------------------------------------------------------
_last_written: dict[str, datetime] = {}
_import_tried: set[str] = set()
_pruned = {"at": 0.0}


async def record(session: AsyncSession, registry) -> int:
    """Store one sample per device whose live readings are current. Returns how many rows were written."""
    s = settings_from(registry)
    snap = await snapshot(session, registry, s)
    at = snap["at"]
    n = 0
    for v in snap["devices"]:
        prev = _last_written.get(v["key"])
        if prev is not None and at - prev < timedelta(seconds=s.sample_seconds - 2):
            continue
        vals, units = dev.sample_values(v)
        if not vals:
            continue  # nothing current: leave a gap rather than store zeros
        session.add(TBBSample(device_key=v["key"], at=at, values=vals, units=units, source="live"))
        _last_written[v["key"]] = at
        n += 1
    if n:
        await session.commit()
    return n


async def sample_job(ctx: JobContext) -> None:
    async with database.session() as session:
        await record(session, ctx.registry)
        s = settings_from(ctx.registry)
        if time.monotonic() - _pruned["at"] > 3600:
            _pruned["at"] = time.monotonic()
            await session.execute(delete(TBBSample).where(TBBSample.at < ha_cache.now() - timedelta(days=s.keep_days)))
            await session.commit()
        # First run with a new device: fill history from Home Assistant's recorder (10 days by default).
        fresh = [d for d in s.active() if d.key not in _import_tried]
        if fresh and ctx.registry is not None and ctx.registry.is_enabled(HA):
            _import_tried.update(d.key for d in fresh)
            full = {**ctx.registry.settings_for(HA), **await ctx.registry.full_settings(session, HA)}
            try:
                await import_history(session, s, full, fresh, days=10)
            except (NotSetUp, AdapterError) as exc:
                _import_tried.difference_update(d.key for d in fresh)  # try again next time
                log.info("TBB history import skipped: %s", exc)


class _StepSeries:
    """Value of a state-change series at a time (held until the next change; unavailable = no value)."""

    def __init__(self, points: list[tuple[datetime, str]]) -> None:
        self.points, self.i = points, -1

    def at(self, t: datetime) -> float | None:
        while self.i + 1 < len(self.points) and self.points[self.i + 1][0] <= t:
            self.i += 1
        return ha_cache.to_number(self.points[self.i][1]) if self.i >= 0 else None


async def import_history(session: AsyncSession, s: TBBSettings, ha_settings: dict, devices: list[DeviceConfig],
                         days: int = 10) -> dict[str, int]:
    """Fill samples from Home Assistant's history, before each device's first stored sample.
    Devices that already have imported samples are skipped. History has no units, so the
    entity's current unit (from the cache) is used."""
    have = dict((await session.execute(select(TBBSample.device_key, func.count()).where(TBBSample.source == "import")
                                       .group_by(TBBSample.device_key))).all())
    todo = [d for d in devices if not have.get(d.key)]
    out = {d.key: 0 for d in devices}
    if not todo:
        return out
    end = ha_cache.now()
    start = end - timedelta(days=days)
    live = {d.key: [m.key for m in dev.KINDS[d.kind].measures
                    if m.role == "live" and m.value == "number" and d.entity(m.key)] for d in todo}
    ids = sorted({d.entity(m) for d in todo for m in live[d.key]})
    async with client_for(ha_settings) as client:
        series = parse_history(await client.history(ids, start, end))
    first = dict((await session.execute(select(TBBSample.device_key, func.min(TBBSample.at))
                                        .group_by(TBBSample.device_key))).all())
    units = {k: v.unit for k, v in (await ha_cache.values(session, ids)).items()}
    step = timedelta(seconds=s.sample_seconds)
    for d in todo:
        cursors = {m: _StepSeries(series.get(d.entity(m) or "", [])) for m in live[d.key]}
        stop = first.get(d.key) or end
        at, n = start, 0
        while at < stop:
            vals = {m: v for m in live[d.key] if (v := cursors[m].at(at)) is not None}
            if vals:
                session.add(TBBSample(device_key=d.key, at=at, values=vals, source="import",
                                      units={m: units[d.entity(m)] for m in vals if units.get(d.entity(m))}))
                n += 1
            at += step
        out[d.key] = n
    await session.commit()
    return out


RANGES = {"6h": timedelta(hours=6), "24h": timedelta(days=1), "7d": timedelta(days=7), "30d": timedelta(days=30)}


# ---- API ---------------------------------------------------------------------------------------
router = APIRouter(prefix="/api/tbb", tags=["tbb_power"])


@router.get("/kinds")
async def kinds(_: User = Depends(current_user)) -> dict:
    """Device kinds and their measurements (labels, display precision), for settings and screens."""
    return {"kinds": [k.public() for k in dev.KINDS.values()]}


@router.get("/current")
async def current(request: Request, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    reg = request.app.state.registry
    s = settings_from(reg)
    return await snapshot(db, reg, s) | {"thresholds": {
        "online_within_seconds": s.online_within_seconds, "stale_after_seconds": s.stale_after_seconds,
        "fallback_stale_seconds": s.fallback_stale_seconds}}


@router.get("/history")
async def history(request: Request, device: str, range: Literal["6h", "24h", "7d", "30d"] = "24h",
                  _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    s = settings_from(request.app.state.registry)
    d = next((x for x in s.devices if x.key == device), None)
    if d is None:
        raise HTTPException(404, detail={"code": "not_found", "message": f"No device {device!r}."})
    kind = dev.KINDS[d.kind]
    end = ha_cache.now()
    start = end - RANGES[range]
    rows = [(r.at, r.values or {}, r.units or {}) for r in (await db.execute(
        select(TBBSample).where(TBBSample.device_key == d.key, TBBSample.at >= start).order_by(TBBSample.at))).scalars()]
    series = {}
    for m in kind.measures:
        if not m.chart or not d.entity(m.key):
            continue
        pts, unit = dev.bucket_series(rows, m.key, start, end)
        series[m.key] = {"label": m.label, "decimals": m.decimals, "unit": unit, "points": pts}
    return {"device": d.key, "range": range, "start": start, "end": end, "samples": len(rows),
            "sample_seconds": s.sample_seconds, "series": series}


@router.post("/import-history")
async def import_now(request: Request, days: int = Query(10, ge=1, le=30), _: User = Depends(require_role(Role.admin)),
                     db: AsyncSession = Depends(get_db)) -> dict:
    """Fill history from Home Assistant's recorder for devices that have none imported yet."""
    reg = request.app.state.registry
    s = settings_from(reg)
    full = {**reg.settings_for(HA), **await reg.full_settings(db, HA)}
    try:
        counts = await import_history(db, s, full, s.active(), days)
    except NotSetUp as exc:
        raise HTTPException(400, detail={"code": "not_set_up", "message": str(exc)}) from exc
    except AdapterError as exc:
        raise HTTPException(502, detail={"code": "homeassistant_error", "message": str(exc)}) from exc
    return {"imported": counts}


manifest = ModuleManifest(
    id=MODULE, name="TBB Power", version="0.10.0",
    description="TBB solar charger and inverter readings, communication diagnostics and history from the TBB Power "
                "integration in Home Assistant. Monitoring only: it never sends commands.",
    depends_on=("control_center", HA), settings_model=TBBSettings,
    nav=[NavEntry(id="tbb_power.page", label="Solar & inverter", path="/tbb-power", icon="sun")],
    cards=[CardSpec(id="tbb_power.solar", title="Solar charger", default_order=11),
           CardSpec(id="tbb_power.inverter", title="Inverter", default_order=12)],
    router=router,
    jobs=[JobSpec(name="sample", interval_seconds=60, run=sample_job, interval_setting="sample_seconds")],
)
