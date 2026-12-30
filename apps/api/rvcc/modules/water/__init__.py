"""Water meter: city and tank-fill water entering the RV, from a Bluetooth flow meter in Home Assistant.

Monitoring only. The meter sits in the wet bay and sees everything that enters the rig: city water in
use on hookups and water that fills the freshwater tank. It does not see black tank flushing, nor
water the pump draws from the freshwater tank. So intake is never added to tank use, and nothing here
says anything about the holding tanks.

Readings come from the Home Assistant module's cache; RVCC never talks to the meter or to Bluetooth.
engine.py decides what to count, store.py writes it, report.py adds it up. Which entity provides
which reading is a setting.
"""

import asyncio
import csv
import io
import logging
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters import AdapterError
from rvcc.core import audit
from rvcc.core.contract import AlertCondition, CardSpec, JobContext, JobSpec, ModuleManifest, NavEntry
from rvcc.core.deps import current_user, require_role
from rvcc.core.events import Event
from rvcc.core.models import Role, User
from rvcc.core.realtime import hub
from rvcc.db import db as database
from rvcc.db import get_db
from rvcc.modules.homeassistant import MODULE as HA
from rvcc.modules.homeassistant import NotSetUp, connection_info, history_points, refresh_watched
from rvcc.modules.homeassistant import cache as ha_cache

from . import alerts, analytics, engine, fills, filltalk, fresh, report, stays, store, units
from .models import WaterEvent, WaterFill, WaterSession, WaterState

log = logging.getLogger("rvcc.water")

MODULE = "water"
PREFIX = "sensor.eb06ce622ix5zfcp"
VOLUMES = ("session", "total", "day", "spare_total", "spare_day")
MEASURES = ("flow", *VOLUMES, "battery")
HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"
RECORDER_DAYS = 9  # Home Assistant keeps 10 days of history


class WaterSettings(BaseModel):
    name: str = Field("Water meter", min_length=1, max_length=60, title="Name")
    flow_entity: str | None = Field(f"{PREFIX}_flow_velocity", max_length=255, title="Live flow")
    total_entity: str | None = Field(f"{PREFIX}_total_usage_after_reset", max_length=255, title="Cumulative counter",
                                     description="The authoritative reading: every gallon counted comes from its rises.")
    session_entity: str | None = Field(f"{PREFIX}_water_once", max_length=255, title="Current or last session")
    day_entity: str | None = Field(f"{PREFIX}_day_usage_after_reset", max_length=255, title="Meter's daily counter",
                                   description="Shown for comparison only.")
    battery_entity: str | None = Field(f"{PREFIX}_battery", max_length=255, title="Battery")
    spare_total_entity: str | None = Field(f"{PREFIX}_water_use_data", max_length=255, title="Water use data",
                                           description="Reports unknown today. Shown in the diagnostics only.")
    spare_day_entity: str | None = Field(f"{PREFIX}_day_water_usage", max_length=255, title="Day water usage",
                                         description="Reports unknown today. Shown in the diagnostics only.")
    min_flow_gpm: float = Field(0.02, ge=0, le=5, title="Count as running above (gal/min)")
    merge_seconds: int = Field(30, ge=0, le=900, title="A pause shorter than this belongs to the same session (seconds)")
    settle_seconds: int = Field(120, ge=10, le=900, title="Wait for the counter after the water stops (seconds)")
    flow_stale_seconds: int = Field(120, ge=30, le=3600, title="Running flow is out of date after (seconds without a report)")
    outage_seconds: int = Field(180, ge=60, le=3600, title="Outage: contact lost for more than (seconds)")
    quiet_hours: float = Field(24, ge=1, le=720, title="Mark the meter as quiet after (hours without a report)")
    max_gpm: float = Field(15, ge=1, le=200, title="Highest possible flow (gal/min), to reject counter glitches")
    battery_low_pct: float = Field(20, ge=0, le=100, title="Low battery (%)")
    fresh_capacity_gal: float | None = Field(None, gt=0, le=1000, title="Freshwater tank capacity (gal)",
                                             description="Empty: the capacity under RV info, else the one in the tank's own settings.")
    fill_target_pct: float = Field(100, ge=10, le=100, title="Fill the freshwater tank up to (%)")
    fill_idle_minutes: int = Field(30, ge=5, le=240, title="End a fill after (minutes without water)")
    fill_detect: bool = Field(True, title="Suggest a fill when the freshwater level rises while water comes in")
    fill_detect_gallons: float = Field(5, ge=0.5, le=200, title="Suggest a fill from (gallons)")
    # Alerts. Each has its own switch.
    alert_flow: bool = Field(True, title="Water running without a break")
    alert_flow_minutes: float = Field(10, ge=1, le=720, title="Warn after (minutes)")
    alert_long: bool = Field(True, title="Still running: critical alert")
    alert_long_minutes: float = Field(20, ge=1, le=1440, title="Critical after (minutes)")
    alert_night: bool = Field(True, title="Water running at night")
    alert_night_minutes: float = Field(3, ge=0.5, le=240, title="At night, warn after (minutes)")
    night_start: str = Field("23:00", pattern=HHMM, title="Night from (local time)")
    night_end: str = Field("06:00", pattern=HHMM, title="Night until (local time)")
    alert_session: bool = Field(True, title="Much water in one session")
    alert_session_gallons: float = Field(20, ge=1, le=1000, title="Warn from (gallons in one session)")
    alert_day: bool = Field(True, title="Much water in one day")
    alert_day_gallons: float = Field(75, ge=1, le=5000, title="Warn from (gallons in one day, without tank fills)")
    alert_unusual: bool = Field(True, title="More water than usual")
    alert_unusual_pct: float = Field(50, ge=5, le=500, title="Warn from (% above the average day)")
    alert_unusual_days: int = Field(7, ge=2, le=30, title="The average needs at least (full days)")
    alert_unusual_min_gallons: float = Field(10, ge=0, le=1000, title="Never below (gallons)")
    alert_high: bool = Field(True, title="Very high flow")
    alert_high_gpm: float = Field(6, ge=0.5, le=100, title="Warn from (gal/min)")
    alert_cycles: bool = Field(True, title="Water keeps starting and stopping")
    alert_cycles_count: int = Field(12, ge=3, le=200, title="Warn from (short runs)")
    alert_cycles_minutes: int = Field(60, ge=10, le=720, title="Within (minutes)")
    alert_slow: bool = Field(True, title="Possible slow leak")
    alert_slow_hours: int = Field(24, ge=6, le=72, title="Warn when no hour was without water for (hours)")
    alert_lost: bool = Field(True, title="Contact lost while water was running")
    alert_lost_minutes: float = Field(5, ge=1, le=240, title="Warn after (minutes)")
    alert_silent: bool = Field(False, title="No news from the meter for long")
    alert_counter: bool = Field(True, title="The meter's counter restarted or jumped")
    alert_battery: bool = Field(True, title="Meter battery low")
    alert_offline: bool = Field(True, title="Meter disconnected")
    alert_offline_minutes: float = Field(15, ge=1, le=1440, title="Warn after (minutes without readings)")
    alert_fill: bool = Field(True, title="Freshwater fill: target reached, contact lost or running very long")
    fill_lost_minutes: float = Field(2, ge=0.5, le=30, title="During a fill, contact counts as lost after (minutes)")
    fill_repeat_seconds: int = Field(60, ge=30, le=900, title="Repeat the warnings of a fill every (seconds)")
    fill_max_minutes: int = Field(120, ge=10, le=1440, title="A fill runs very long after (minutes)")
    announce_alerts: bool = Field(True, title="Speak water alerts on the announcement speakers")
    announce_fill: bool = Field(True, title="Speak the progress of a freshwater fill")
    fill_info_marks: list[float] = Field([75], max_length=6, title="Tell the progress at (% of the planned water)")
    fill_warn_marks: list[float] = Field([90, 95], max_length=6, title="Warn at (% of the planned water)")
    fill_soon_minutes: float = Field(2, ge=0, le=30, title="Warn before the end (minutes, 0 = not)")
    fill_urgent_minutes: float = Field(1, ge=0, le=15, title="Urgent before the end (minutes, 0 = not)")
    occupants: int | None = Field(None, ge=1, le=20, title="People in the RV",
                                  description="For the use per person. Empty: the adults and children in Atlas's family list.")
    address_name: str = Field("", max_length=40, title="Atlas may address (name, empty = nobody)")
    volume_unit: Literal["gal", "L"] = Field("gal", title="Show volumes in")
    volume_decimals: int = Field(2, ge=0, le=4, title="Decimals for sessions and days")
    flow_decimals: int = Field(2, ge=0, le=4, title="Decimals for flow")
    timezone: str = Field("", max_length=64, title="Time zone for days (IANA name)",
                          description="Empty: the RV's own, from the Location module.")

    @field_validator("flow_entity", "total_entity", "session_entity", "day_entity", "battery_entity",
                     "spare_total_entity", "spare_day_entity")
    @classmethod
    def _entity(cls, v: str | None) -> str | None:
        return (v or "").strip() or None

    @field_validator("fill_info_marks", "fill_warn_marks")
    @classmethod
    def _marks(cls, v: list[float]) -> list[float]:
        if any(not 1 <= x <= 99 for x in v):
            raise ValueError("Use percentages from 1 to 99.")
        return sorted(set(v))

    @field_validator("address_name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v.isprintable() or any(c in v for c in "{}<>"):
            raise ValueError("Use a plain name.")
        return v

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        v = v.strip()
        if v and _zone(v) is None:
            raise ValueError("Unknown time zone. Use an IANA name such as America/Chicago, or leave it empty.")
        return v

    @model_validator(mode="after")
    def _distinct(self):
        used = [e for e in self.entities().values() if e]
        if len(used) != len(set(used)):
            raise ValueError("Each reading needs its own entity.")
        if self.settle_seconds < self.merge_seconds:
            raise ValueError("Waiting for the counter must take at least as long as a pause inside a session.")
        if self.alert_flow and self.alert_long and self.alert_long_minutes <= self.alert_flow_minutes:
            raise ValueError("The critical alert must come later than the warning for running water.")
        return self

    def display(self) -> dict:
        return {"unit": self.volume_unit, "decimals": self.volume_decimals, "flow_decimals": self.flow_decimals}

    def entities(self) -> dict[str, str | None]:
        return {m: getattr(self, f"{m}_entity") for m in MEASURES}

    def engine_config(self) -> engine.Config:
        return engine.Config(min_flow_gpm=self.min_flow_gpm, merge_seconds=self.merge_seconds,
                             settle_seconds=self.settle_seconds, max_gap_seconds=self.outage_seconds, max_gpm=self.max_gpm)


def settings_from(registry) -> WaterSettings:
    return WaterSettings.model_validate(registry.settings_for(MODULE) if registry is not None else {})


def _watched(registry) -> list[str]:
    return [e for e in settings_from(registry).entities().values() if e]


ha_cache.watch(MODULE, _watched)


# ---- the RV's time zone ----------------------------------------------------------------------------
def _zone(name: str | None) -> ZoneInfo | None:
    try:
        return ZoneInfo(name) if name else None
    except (ZoneInfoNotFoundError, ValueError):
        return None


async def local_zone(session: AsyncSession, registry, s: WaterSettings, last: str | None = None) -> ZoneInfo:
    """The setting, else the zone of the RV's position. Without a position the zone in use stays as it is."""
    from rvcc.modules.network.tracking.timeline import gps_zone

    fallback = registry.settings_for("location").get("timezone") if registry is not None else None
    return (_zone(s.timezone) or _zone(await gps_zone(session)) or _zone(last) or _zone(fallback)
            or ZoneInfo("America/Chicago"))


# ---- readings --------------------------------------------------------------------------------------
def _convert(measure: str, v: ha_cache.EntityValue | None) -> float | None:
    """The reading in gallons, gal/min or %. None when unavailable, not a number, negative or in an unknown unit."""
    if v is None or not v.available or v.value is None or v.value < 0:
        return None
    if measure == "flow":
        return units.to_gpm(v.value, v.unit)
    if measure in VOLUMES:
        return units.to_gallons(v.value, v.unit)
    return v.value if v.value <= 100 else None


def _problem(measure: str, entity: str | None, v: ha_cache.EntityValue | None) -> str | None:
    if entity is None:
        return "not_set"
    if v is None or not v.found:
        return "not_found"
    if not v.available:
        return "unavailable"
    if v.value is None:
        return "not_a_number"
    return "unit" if _convert(measure, v) is None else None


async def _values(session: AsyncSession, s: WaterSettings) -> dict[str, ha_cache.EntityValue | None]:
    ids = s.entities()
    got = await ha_cache.values(session, [e for e in ids.values() if e])
    return {m: got.get(e) if e else None for m, e in ids.items()}


def _reported(vals: dict[str, ha_cache.EntityValue | None]) -> datetime | None:
    return max((v.reported_at for v in vals.values() if v and v.available and v.reported_at), default=None)


def _flow_now(s: WaterSettings, vals: dict, now: datetime) -> tuple[float | None, bool]:
    """(gal/min, stale). A running flow nobody confirmed lately is unknown: the last value may be stuck."""
    flow, v = _convert("flow", vals["flow"]), vals["flow"]
    if flow is not None and flow > s.min_flow_gpm:
        at = max((x.reported_at for x in (v, vals["session"]) if x and x.available and x.reported_at), default=None)
        if at is None or (now - at).total_seconds() > s.flow_stale_seconds:
            return None, True
    return flow, False


async def _replay(session: AsyncSession, registry, s: WaterSettings, vals: dict, start: datetime,
                  now: datetime) -> list[engine.Obs]:
    """What the meter did while RVCC was not looking (a restart, a lost connection), from Home Assistant's recorder.
    Empty when Home Assistant cannot tell; the missed water is then counted as recovered, without a time."""
    ids = {m: e for m, e in s.entities().items() if e and m in ("flow", "total", "session")}
    if "total" not in ids or now - start > timedelta(days=RECORDER_DAYS):
        return []
    try:
        series = await history_points(session, registry, list(ids.values()), start, now)
    except (NotSetUp, AdapterError) as exc:
        log.info("water history not available: %s", exc)
        return []
    if not series.get(ids["total"]):
        return []
    factor = {"flow": units.flow_factor, "total": units.volume_factor, "session": units.volume_factor}
    scale = {m: factor[m](vals[m].unit) if vals[m] else None for m in ids}  # history carries no units
    held: dict[str, float | None] = dict.fromkeys(("flow", "total", "session"))
    changes = sorted(((t, m, v) for m, e in ids.items() for t, v in series.get(e, [])), key=lambda x: x[0])
    out: list[engine.Obs] = []
    for t, m, raw in changes:
        n = ha_cache.to_number(raw)
        held[m] = n * scale[m] if n is not None and n >= 0 and scale[m] is not None else None
        o = engine.Obs(t, held["total"], held["flow"], held["session"], continuous=True)
        if out and out[-1].at == t:
            out[-1] = o
        elif start < t < now:
            out.append(o)
    # What held at `start` (Home Assistant's first point per entity) is the state the replay begins with.
    return out


_lock = asyncio.Lock()


async def process(session: AsyncSession, registry, now: datetime | None = None) -> bool:
    """Take the current readings into account. False when Home Assistant cannot be read (nothing is assumed then)."""
    async with _lock:
        now = now or ha_cache.now()
        if registry is None or not registry.is_enabled(HA):
            return False
        s = settings_from(registry)
        if (await connection_info(session, registry))["state"] != "connected":
            notices = await filltalk.progress(session, registry, s, now, None)  # somebody may be filling the tank right now
            await session.commit()
            await filltalk.deliver(session, registry, notices, now)
            return False
        vals = await _values(session, s)
        row = await session.get(WaterState, 1, with_for_update=True)
        counter = _convert("total", vals["total"])
        if row is None:
            if counter is None:
                return True  # tracking begins with the first reading of the counter
            tz = await local_zone(session, registry, s)
            row = WaterState(id=1, tracking_since=now, timezone=tz.key, data={})
            session.add(row)
        tz = await local_zone(session, registry, s, row.timezone)
        st = engine.State.load(row.data)
        cfg = s.engine_config()
        effects: list[engine.Effect] = []
        if st.source != s.total_entity:
            if st.source is not None:
                # Another counter: its number says nothing about water used, so counting starts from it.
                if st.session is not None:
                    st.session.ended_at = st.session.ended_at or st.flow_at or st.session.started_at
                    effects.append(engine.SaveSession(st.session))
                effects.append(engine.Note(now, "meter_changed", {"from": st.source, "to": s.total_entity}))
                st = engine.State()
            st.source = s.total_entity
        flow, stale = _flow_now(s, vals, now)
        continuous = False
        if st.last_at is not None and (now - st.last_at).total_seconds() > s.outage_seconds:
            missed = await _replay(session, registry, s, vals, st.last_at, now)
            for o in missed:
                effects += engine.step(st, o, cfg)
            continuous = bool(missed)
        effects += engine.step(st, engine.Obs(now, counter, flow, _convert("session", vals["session"]), continuous), cfg)
        if flow is not None:
            st.fast_since = (st.fast_since or now) if flow >= s.alert_high_gpm else None
        await store.apply(session, effects, tz)
        row.data, row.timezone = st.dump(), tz.key
        await fills.follow(session, registry, s, now, flow)
        notices = await filltalk.progress(session, registry, s, now, flow, stale)
        await session.commit()
    await filltalk.deliver(session, registry, notices, now)
    return True


async def alert_conditions(session: AsyncSession, registry) -> list[AlertCondition]:
    return await alerts.conditions(session, registry, ha_cache.now())


def _register_override() -> None:
    try:
        from rvcc.modules.announcements import register_override

        register_override(alerts.announcement_override)
    except Exception:  # noqa: BLE001
        log.exception("could not register the announcement override")


_register_override()


def _own_messages() -> None:
    from rvcc.modules import notifications

    for key in (alerts.FILL, alerts.FILL_LOST):  # filltalk.py sends these itself, with repeats until the water is off
        notifications.own_alerts(key)


_own_messages()


async def _broadcast() -> None:
    await hub.broadcast(Event(id=uuid.uuid4(), type="telemetry.updated", payload={"module": MODULE},
                              created_at=ha_cache.now()))


async def _on_ha_update(session: AsyncSession, changed: set[str], registry) -> None:
    if changed and not changed & set(_watched(registry)):
        return
    await process(session, registry)
    await _broadcast()


ha_cache.on_update(MODULE, _on_ha_update)


async def tick_job(ctx: JobContext) -> None:
    """Keeps sessions closing and coverage counting while the meter has nothing new to say."""
    async with database.session() as session:
        await process(session, ctx.registry)


# ---- current state ---------------------------------------------------------------------------------
def _status(conn: str, vals: dict, reported: datetime | None, s: WaterSettings, now: datetime) -> str:
    if conn != "connected":
        return "disconnected"
    problem = _problem("total", s.total_entity, vals["total"])
    if problem in ("not_set", "not_found"):
        return problem
    if problem is not None:
        return "unavailable" if problem == "unavailable" else "problem"
    if reported is not None and now - reported > timedelta(hours=s.quiet_hours):
        return "quiet"
    return "online"


async def snapshot(session: AsyncSession, registry, now: datetime | None = None) -> dict:
    now = now or ha_cache.now()
    s = settings_from(registry)
    conn = (await connection_info(session, registry))["state"]
    vals = await _values(session, s)
    row = await session.get(WaterState, 1)
    st = engine.State.load(row.data if row else None)
    tz = await local_zone(session, registry, s, row.timezone if row else None)
    reported = _reported(vals)
    status = _status(conn, vals, reported, s, now)
    flow, stale = _flow_now(s, vals, now) if conn == "connected" else (None, False)
    battery = _convert("battery", vals["battery"]) if conn == "connected" else None

    x = st.session if st.session is not None and st.session.ended_at is None else None
    current = None
    if x is not None:
        gallons, basis = x.gallons()
        current = {"started_at": x.started_at, "start_known": x.start_known, "gallons": report.r1(gallons),
                   "basis": basis, "peak_gpm": report.r1(x.peak), "in_contact": flow is not None}
    pending = engine.pending(st, now)  # ran, but the counter has not shown it yet
    last = (await session.execute(select(WaterSession).where(WaterSession.ended_at.is_not(None))
                                  .order_by(WaterSession.started_at.desc()).limit(1))).scalars().first()
    out = {
        "at": now, "name": s.name, "timezone": tz.key, "status": status, "connection": conn, "last_update": reported,
        "flow_gpm": report.r1(flow), "flow_stale": stale, "running": bool(flow is not None and flow > s.min_flow_gpm),
        "battery_pct": battery, "battery_low": battery is not None and battery <= s.battery_low_pct,
        "current": current, "last_session": report.session_out(last) if last else None,
        "estimated_gallons": report.r1(sum(pending.values())), "display": s.display(),
        "tracking_since": row.tracking_since if row else None,
        "alerts_paused_until": row.alerts_paused_until if row and row.alerts_paused_until and row.alerts_paused_until > now else None,
        "totals": None, "breakdown": None, "stay": None, "fill": None, "fresh": None, "suggested_fill": None,
    }
    tank = await fills.tank(session, registry, s)
    out["tank"] = {"name": tank.name, "pct": tank.pct, "capacity_gal": tank.capacity, "capacity_from": tank.capacity_from,
                   "target_pct": s.fill_target_pct}
    filling = await fills.active(session)
    if filling is not None:
        out["fill"] = await fills.current(session, filling, tank, flow, now, contact=status in ("online", "quiet") and not stale)
    hint = (await session.execute(select(WaterFill).where(WaterFill.status == "suggested")
                                  .order_by(WaterFill.started_at.desc()).limit(1))).scalars().first()
    if hint is not None:
        out["suggested_fill"] = fills.fill_out(hint, (await fills.measured(session, [hint.id]))[hint.id])
    if row is not None:
        out["totals"] = await report.totals(session, now, tz, row.tracking_since, pending)
        midnight = datetime.combine(now.astimezone(tz).date(), datetime.min.time(), tz)
        today = out["totals"]["today"]
        soon = now + timedelta(seconds=1)
        today |= await report.breakdown(session, today["gallons"], midnight, soon)
        first, tot = midnight.date(), out["totals"]
        since = {"month": datetime.combine(first.replace(day=1), datetime.min.time(), tz),
                 "year": datetime.combine(first.replace(month=1, day=1), datetime.min.time(), tz), "lifetime": row.tracking_since - timedelta(seconds=1)}
        out["breakdown"] = {k: {"gallons": tot[k], "estimated": tot["estimated"][k], **await report.breakdown(session, tot[k], at, soon)}
                            for k, at in since.items()}
        out["breakdown"]["today"] = {k: today[k] for k in ("gallons", "estimated", "fill_gallons", "direct_gallons", "unclassified_gallons")}
        window = await report.stay_window(session, registry, now)
        if window is not None:
            part = await report.between(session, window["since"], now)
            est = sum(v for h, v in pending.items() if h + timedelta(hours=1) > window["since"])
            total = report.r1(part["gallons"] + est)
            out["stay"] = {**window, **part, "gallons": total,
                           **await report.breakdown(session, total, window["since"], now + timedelta(seconds=1)),
                           "estimated": report.r1(est),
                           "from_tracking": row.tracking_since > window["since"]}
        out["fresh"] = await fresh.stock(session, tank, now, tz, out["fill"], out["totals"]["today"]["direct_gallons"] or 0.0)
    return out


# ---- API ---------------------------------------------------------------------------------------------
router = APIRouter(prefix="/api/water", tags=["water"])
DEFAULT_COUNT = {"hour": 24, "day": 30, "week": 12, "month": 12}
MAX_COUNT = {"hour": 24 * 14, "day": 400, "week": 160, "month": 120}


@router.get("/current")
async def current(request: Request, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    return await snapshot(db, request.app.state.registry)


@router.get("/history")
async def history(request: Request, unit: Literal["hour", "day", "week", "month"] = "day",
                  count: int | None = Query(None, ge=1, le=400), _: User = Depends(current_user),
                  db: AsyncSession = Depends(get_db)) -> dict:
    """Intake per hour, day, week or month. gallons is null (not 0) where the meter was not being read."""
    reg = request.app.state.registry
    row = await db.get(WaterState, 1)
    tz = await local_zone(db, reg, settings_from(reg), row.timezone if row else None)
    pending = engine.pending(engine.State.load(row.data if row else None), ha_cache.now())
    out = {"unit": unit, "timezone": tz.key, "tracking_since": row.tracking_since if row else None, "points": [], "records": None}
    if row is None:
        return out
    now = ha_cache.now()
    n = min(count or DEFAULT_COUNT[unit], MAX_COUNT[unit])
    if unit == "hour":
        out["points"] = await report.hourly(db, now, n, row.tracking_since)
        start = out["points"][0]["at"]
    else:
        out["points"] = await report.by_days(db, now.astimezone(tz).date(), unit, n,
                                             row.tracking_since.astimezone(tz).date())
        start = datetime.combine(out["points"][0]["at"], datetime.min.time(), tz)
    out["points"] = report.add_pending(out["points"], unit, pending, tz)
    out["records"] = await report.records(db, start.astimezone(UTC))
    return out


@router.get("/sessions")
async def sessions(limit: int = Query(20, ge=1, le=200), offset: int = Query(0, ge=0), _: User = Depends(current_user),
                   db: AsyncSession = Depends(get_db)) -> dict:
    rows = (await db.execute(select(WaterSession).where(WaterSession.ended_at.is_not(None))
                             .order_by(WaterSession.started_at.desc()).offset(offset).limit(limit + 1))).scalars().all()
    return {"sessions": [report.session_out(r) for r in rows[:limit]], "more": len(rows) > limit}


class SessionEdit(BaseModel):
    category: Literal["general", "shower", "kitchen", "laundry", "dishwasher", "ro", "fresh_fill", "maintenance",
                      "other"] | None = None
    note: str | None = Field(None, max_length=500)


@router.patch("/sessions/{session_id}")
async def edit_session(session_id: uuid.UUID, body: SessionEdit, request: Request, user: User = Depends(require_role(Role.member)),
                       db: AsyncSession = Depends(get_db)) -> dict:
    """What the water was used for. A category of null takes the choice back. Gallons cannot be edited."""
    row = await db.get(WaterSession, session_id)
    if row is None:
        raise HTTPException(404, detail={"code": "not_found", "message": "This session does not exist."})
    if "category" in body.model_fields_set:
        reg = request.app.state.registry
        if body.category == fills.FILL and row.ended_at is not None:
            await fills.classify(db, reg, settings_from(reg), row, user.id)
        elif body.category != fills.FILL and row.fill_id is not None:
            await fills.unclassify(db, row)
        row.category = body.category
    if body.note is not None:
        row.note = body.note.strip()
    await db.commit()
    await _broadcast()
    return report.session_out(row)


# ---- filling the freshwater tank ----
class FillPlan(BaseModel):
    """How far to fill: a level or a number of gallons. start_pct corrects what the tank sensor says (null: the sensor again)."""

    target_pct: float | None = Field(None, ge=1, le=100)
    target_gallons: float | None = Field(None, ge=0.5, le=1000)
    start_pct: float | None = Field(None, ge=0, le=100)

    @model_validator(mode="after")
    def _one(self):
        if self.target_pct is not None and self.target_gallons is not None:
            raise ValueError("Choose a level or a number of gallons, not both.")
        return self


async def _plan(db: AsyncSession, f: WaterFill, body: FillPlan, t: fills.Tank) -> None:
    if body.target_gallons is not None:
        f.target_pct, f.target_gallons = None, body.target_gallons
    elif body.target_pct is not None:
        f.target_pct, f.target_gallons = body.target_pct, None
    if body.start_pct is not None:
        f.start_pct, f.start_from = body.start_pct, "person"
        f.step_pct, f.step_gallons = t.pct, None  # what somebody saw counts from here on, until the sensor steps up again
    elif "start_pct" in body.model_fields_set and f.start_from == "person":
        f.start_pct, f.start_from = await fills.level_at(db, t.key, f.started_at), "sensor"
    f.notices = [x for x in f.notices or [] if x in ("started", "flowing")]  # another plan: its marks are ahead again


async def _changed(db: AsyncSession, reg) -> dict:
    await db.commit()
    await _broadcast()
    return await snapshot(db, reg)


async def _active_fill(db: AsyncSession) -> WaterFill:
    f = await fills.active(db)
    if f is None:
        raise HTTPException(409, detail={"code": "no_fill", "message": "No freshwater fill is running."})
    return f


@router.post("/fill/start")
async def fill_start(request: Request, body: FillPlan | None = None, user: User = Depends(require_role(Role.member)),
                     db: AsyncSession = Depends(get_db)) -> dict:
    """From now on incoming water is for the freshwater tank. It only labels water: nothing is opened."""
    reg = request.app.state.registry
    s, body = settings_from(reg), body or FillPlan()
    async with _lock:
        row = await db.get(WaterState, 1)
        if row is None:
            raise HTTPException(409, detail={"code": "not_tracking", "message": "The meter has not reported yet."})
        if await fills.active(db) is not None:
            raise HTTPException(409, detail={"code": "fill_running", "message": "A freshwater fill is already running."})
        t = await fills.tank(db, reg, s)
        again = await fills.unfinished(db, s, ha_cache.now())
        if again is not None:  # finished by mistake: the same water is still running
            again.status, again.ended_at, again.ended_by, again.end_pct, again.est_end_pct = "active", None, None, None, None
            await _plan(db, again, body, t)
            await db.flush()
            return await _changed(db, reg)
        f = WaterFill(id=uuid.uuid4(), status="active", source="manual", started_at=ha_cache.now(), start_pct=t.pct,
                      start_from="sensor" if t.pct is not None else None, capacity_gal=t.capacity, target_pct=s.fill_target_pct,
                      counter_start=(row.data or {}).get("counter"), notices=[], created_by=user.id)
        await _plan(db, f, body, t)
        await fills.begin(db, f)
        now = ha_cache.now()
        await fills.follow(db, reg, s, now)
        notices = filltalk.started(s, f, await fills.current(db, f, t, None, now))
        await db.commit()
        await filltalk.deliver(db, reg, notices, now)
        return await _changed(db, reg)


@router.patch("/fill")
async def fill_target(request: Request, body: FillPlan, _: User = Depends(require_role(Role.member)),
                      db: AsyncSession = Depends(get_db)) -> dict:
    async with _lock:
        f = await _active_fill(db)
        reg = request.app.state.registry
        await _plan(db, f, body, await fills.tank(db, reg, settings_from(reg)))
        return await _changed(db, reg)


@router.post("/fill/{action}")
async def fill_end(action: Literal["stop", "cancel", "pause", "resume"], request: Request, _: User = Depends(require_role(Role.member)),
                   db: AsyncSession = Depends(get_db)) -> dict:
    """stop keeps the fill; cancel gives its water back to general usage. A pause only holds back progress messages and the
    automatic end: the water is still counted, and reaching the target still raises its alert."""
    reg = request.app.state.registry
    now, notices = ha_cache.now(), []
    async with _lock:
        f = await _active_fill(db)
        if action == "stop":
            await fills.finish(db, f, now, "person", (await fills.tank(db, reg, settings_from(reg))).pct)
            notices = await filltalk.finished(db, settings_from(reg), f, now)
        elif action in ("pause", "resume"):
            f.paused_at = (f.paused_at or now) if action == "pause" else None
        else:
            await fills.release(db, f)
            f.status, f.ended_at, f.ended_by = "cancelled", now, "person"
            notices = filltalk.cancelled(f)
        out = await _changed(db, reg)
    await filltalk.deliver(db, reg, notices, now)
    return out


class Pause(BaseModel):
    minutes: int = Field(ge=0, le=1440)


@router.post("/alerts/pause")
async def pause_alerts(body: Pause, request: Request, user: User = Depends(require_role(Role.member)),
                       db: AsyncSession = Depends(get_db)) -> dict:
    """No alerts about water use for a while (0 = on again). The meter and a full tank still raise theirs."""
    async with _lock:
        row = await db.get(WaterState, 1)
        if row is None:
            raise HTTPException(409, detail={"code": "not_tracking", "message": "The meter has not reported yet."})
        row.alerts_paused_until = ha_cache.now() + timedelta(minutes=body.minutes) if body.minutes else None
        audit.record(db, "water.alerts_paused", actor_id=user.id, target="water", detail={"minutes": body.minutes})
        return await _changed(db, request.app.state.registry)


@router.get("/fills")
async def list_fills(limit: int = Query(20, ge=1, le=200), _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    rows = (await db.execute(select(WaterFill).where(WaterFill.status.in_(("done", "suggested")))
                             .order_by(WaterFill.started_at.desc()).limit(limit))).scalars().all()
    m = await fills.measured(db, [f.id for f in rows])
    return {"fills": [fills.fill_out(f, m[f.id]) for f in rows]}


@router.post("/fills/{fill_id}/{answer}")
async def answer_fill(fill_id: uuid.UUID, answer: Literal["confirm", "dismiss", "release"], request: Request,
                      user: User = Depends(require_role(Role.member)), db: AsyncSession = Depends(get_db)) -> dict:
    """Was the suggested fill one? release: a finished fill was none after all, and its water becomes ordinary use."""
    async with _lock:
        f = await db.get(WaterFill, fill_id)
        if answer == "release":
            if f is None or f.status != "done":
                raise HTTPException(404, detail={"code": "not_found", "message": "This is not a finished fill."})
            await fills.release(db, f)
            f.status = "cancelled"
            return await _changed(db, request.app.state.registry)
        if f is None or f.status != "suggested":
            raise HTTPException(404, detail={"code": "not_found", "message": "This suggestion was already answered."})
        rows = (await db.execute(select(WaterSession).where(WaterSession.fill_id == f.id))).scalars().all()
        for x in rows:
            if answer == "confirm":
                x.category = fills.FILL
        # A dismissed session keeps its link, so that it is not suggested again.
        f.status, f.created_by = ("done" if answer == "confirm" else "dismissed"), user.id
        return await _changed(db, request.app.state.registry)


@router.get("/stays")
async def stay_stats(request: Request, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Water per campground stay (current and past), keyed by the stay's id."""
    reg = request.app.state.registry
    return {"stays": await stays.stats(db, reg, ha_cache.now()), "display": settings_from(reg).display()}


@router.get("/places")
async def place_stats(request: Request, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Water per stop of the RV's trips, newest first."""
    reg = request.app.state.registry
    return {"places": await stays.places(db, reg, ha_cache.now())}


async def _people(db: AsyncSession, reg, s: WaterSettings) -> tuple[int | None, str | None]:
    """How many live here: the setting, else the people in Atlas's family list."""
    if s.occupants:
        return s.occupants, "setting"
    if not reg.is_enabled("atlas"):
        return None, None
    from rvcc.modules.atlas.models import FamilyMember

    n = await db.scalar(select(func.count()).select_from(FamilyMember).where(FamilyMember.role.in_(("adult", "child"))))
    return (n, "family") if n else (None, None)


@router.get("/analytics")
async def get_analytics(request: Request, days: int = Query(30, ge=7, le=365), with_fills: bool = False,
                        _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """When and for what water is used, comparisons and averages. Without tank fills unless asked for."""
    reg = request.app.state.registry
    s, row, now = settings_from(reg), await db.get(WaterState, 1), ha_cache.now()
    if row is None:
        return {"tracking_since": None}
    people, source = await _people(db, reg, s)
    out = await analytics.analytics(db, now, await local_zone(db, reg, s, row.timezone), row.tracking_since, days, with_fills, people,
                                    engine.pending(engine.State.load(row.data), now))
    return {**out, "tracking_since": row.tracking_since, "people_from": source, "display": s.display()}


@router.get("/export/{what}.csv")
async def export(what: Literal["sessions", "days"], request: Request, start: date | None = None, end: date | None = None,
                 _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> Response:
    """Everything recorded, or the days from start to end (both included)."""
    reg = request.app.state.registry
    row = await db.get(WaterState, 1)
    tz = await local_zone(db, reg, settings_from(reg), row.timezone if row else None)
    today = ha_cache.now().astimezone(tz).date()
    first, last = start or (row.tracking_since.astimezone(tz).date() if row else today), min(end or today, today)
    if what == "sessions":
        rows = await analytics.session_rows(db, analytics.midnight(first, tz), analytics.midnight(last + timedelta(days=1), tz), tz)
    else:
        rows = await analytics.day_rows(db, first, last, tz)
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="water-{what}-{first}-to-{last}.csv"'})


@router.post("/refresh")
async def refresh(request: Request, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Read the entities from Home Assistant now. The meter itself reports when it wants to: nothing is sent to it."""
    reg = request.app.state.registry
    try:
        await refresh_watched(db, {**reg.settings_for(HA), **await reg.full_settings(db, HA)}, reg)
    except AdapterError as exc:
        raise HTTPException(502, detail={"code": "homeassistant_error", "message": str(exc)}) from exc
    await process(db, reg)
    return await snapshot(db, reg)


@router.get("/diagnostics")
async def diagnostics(request: Request, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Every mapped entity with what Home Assistant reports and how it is read, and what happened to the counter."""
    s = settings_from(request.app.state.registry)
    vals = await _values(db, s)
    entities = []
    for m, eid in s.entities().items():
        v = vals[m]
        entities.append({"measure": m, "label": WaterSettings.model_fields[f"{m}_entity"].title, "entity_id": eid,
                         "state": v.state if v else None, "unit": v.unit if v else None, "problem": _problem(m, eid, v),
                         "value": report.r1(_convert(m, v), 3), "reported_at": v.reported_at if v else None})
    events = (await db.execute(select(WaterEvent).order_by(WaterEvent.at.desc(), WaterEvent.id.desc()).limit(20))).scalars()
    row = await db.get(WaterState, 1)
    return {"entities": entities, "accounting": await report.accounting(db, row, engine.pending(engine.State.load(row.data), ha_cache.now())) if row else None,
            "last_contact": _reported(vals), "battery": _convert("battery", vals["battery"]), "counter": (row.data or {}).get("counter") if row else None,
            "events": [{"at": e.at, "kind": e.kind, "detail": e.detail} for e in events]}


manifest = ModuleManifest(
    id=MODULE, name="Water meter", version="0.46.0",
    description="Water entering the RV, from a flow meter in Home Assistant: live flow, sessions, daily totals and "
                "history. Monitoring only.",
    depends_on=("control_center", HA), settings_model=WaterSettings,
    nav=[NavEntry(id="water.page", label="Water usage", path="/water", icon="drop")],
    cards=[CardSpec(id="water.card", title="Water usage", default_order=22)],
    router=router, alert_conditions=alert_conditions,
    jobs=[JobSpec(name="tick", interval_seconds=30, run=tick_job)],
)
