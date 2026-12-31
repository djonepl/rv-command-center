"""Awnings: where the two awnings are, how sure that is, and a warning before the weather gets to them. Monitoring only.

The motors' states come from the Home Assistant module's cache (Compass Connect through ha_onecontrol). Whoever moves an awning,
the factory switch, Compass or a remote, it is seen here. Nothing in this module can move one: see control.py.

engine.py works out the position, risk.py judges the weather, protect.py decides what to say. This file connects them to the
database, the settings and the API.

Every single change of a motor's state is taken from Home Assistant's event stream (cache.on_transition), so a short push of the
switch is not lost between two readings. Whatever was still missed, by a restart for example, is fetched from Home Assistant's
history. When that has no answer either, the position becomes uncertain instead of staying wrong.
"""

import asyncio
import logging
import uuid
from bisect import bisect_right
from collections import deque
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters import AdapterError
from rvcc.adapters.homeassistant import parse_time
from rvcc.core import audit
from rvcc.core.contract import AlertCondition, CardSpec, JobContext, JobSpec, ModuleManifest, NavEntry
from rvcc.core.deps import current_user, require_role
from rvcc.core.events import Event
from rvcc.core.models import Role, User
from rvcc.core.realtime import hub
from rvcc.db import db as database
from rvcc.db import get_db
from rvcc.modules.checklist import service as checklist
from rvcc.modules.homeassistant import MODULE as HA
from rvcc.modules.homeassistant import NotSetUp, connection_info, history_points
from rvcc.modules.homeassistant import cache as ha_cache

from . import accuracy, control, control_api, engine, load, protect, speed
from .models import AwningCycle, AwningEvent, AwningLoad, AwningMovement, AwningProfile, AwningState

log = logging.getLogger("rvcc.awnings")

MODULE = "awnings"
KEYS = ("front", "rear")
DIRECTIONS = {engine.OPENING: "extend", engine.CLOSING: "retract"}
RECORDER = timedelta(days=9)  # Home Assistant keeps ten days
SAVE_EVERY = timedelta(seconds=60)  # how often "still in contact" is written down
LOOK_BACK = timedelta(seconds=2)


class Place(BaseModel):
    """Where an awning is on the floor plan, in percent of the plan's width and height. y is the line at the wall."""

    x: float = Field(ge=-10, le=110, title="From (% across)")
    y: float = Field(ge=-20, le=120, title="At the wall (% down)")
    width: float = Field(ge=2, le=100, title="Width (%)")
    reach: float = Field(30, ge=5, le=100, title="How far it extends (% of the plan's height)")
    side: Literal["down", "up"] = Field("down", title="Extends towards")


class AwningConfig(BaseModel):
    name: str = Field(min_length=1, max_length=40, title="Name")
    entity_id: str | None = Field(None, max_length=255, title="Home Assistant entity (motor status)")
    swap_directions: bool = Field(False, title="Opening and closing are reported the wrong way round")
    width_text: str = Field("", max_length=20, title="Size, for the screen")
    place: Place

    @field_validator("entity_id")
    @classmethod
    def _entity(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        if v and v.split(".", 1)[0] not in ("sensor", "cover"):
            raise ValueError("Choose the sensor (or cover) that reports the awning motor's status.")
        return v or None


class AwningSettings(BaseModel):
    front: AwningConfig = Field(default_factory=lambda: AwningConfig(
        name="Front Awning", entity_id="sensor.gd_compass_front_awning", width_text="14' 5\"", place=Place(x=56.4, y=78.8, width=32.7)))
    rear: AwningConfig = Field(default_factory=lambda: AwningConfig(
        name="Rear Awning", entity_id="sensor.gd_compass_rear_awning", width_text="7'", place=Place(x=38.5, y=97, width=16.4)))
    grace_seconds: float = Field(5, ge=0, le=120, title="Ignore interruptions shorter than (seconds)",
                                 description="After a longer one the position counts as uncertain, because a movement could have been missed.")
    max_moves: int = Field(12, ge=1, le=200, title="Ask for a look after (estimated movements)")
    contact_alert_minutes: float = Field(15, ge=1, le=1440, title="Alert when the motor status is missing for (minutes)")
    contact_alert: bool = Field(True, title="Alert when the motor status is missing")
    # Weather protection. The numbers are starting points, not the manufacturer's.
    protection: bool = Field(True, title="Warn about wind and storms while an awning may be out")
    wind_advisory_mph: float = Field(15, ge=5, le=100, title="Wind advisory: sustained wind (mph)")
    gust_advisory_mph: float = Field(20, ge=5, le=120, title="Gust advisory (mph)")
    high_wind_mph: float = Field(25, ge=5, le=120, title="High wind warning: wind or gusts (mph)")
    severe_wind_mph: float = Field(35, ge=5, le=150, title="Severe wind warning: wind or gusts (mph)")
    rise_mph: float = Field(12, ge=3, le=60, title="Weather turns quickly: gusts rise within 90 minutes by (mph)")
    heavy_rain_in: float = Field(0.3, ge=0.05, le=5, title="Heavy rain (inches per hour)")
    lookahead_hours: float = Field(6, ge=1, le=24, title="Look ahead (hours)")
    watch_storms: bool = Field(True, title="Thunderstorms in the forecast")
    watch_alerts: bool = Field(True, title="Official wind and storm alerts (National Weather Service, US)")
    weather_max_age_minutes: int = Field(45, ge=10, le=360, title="Weather is out of date after (minutes)")
    calm_minutes: int = Field(30, ge=0, le=360, title="Say it is over after calm weather for (minutes)")
    repeat_minutes: int = Field(120, ge=15, le=1440, title="Remind again after (minutes): advisories and forecasts")
    repeat_urgent_minutes: int = Field(30, ge=5, le=720, title="Remind again after (minutes): high wind")
    repeat_critical_minutes: int = Field(10, ge=2, le=240, title="Remind again after (minutes): severe wind")
    seen_minutes: int = Field(240, ge=0, le=1440, title="After somebody marked a reminder as seen, wait (minutes)",
                              description="Worse weather still comes through, and severe wind always does.")
    address_name: str = Field("", max_length=40, title="Atlas may address (name, empty = nobody)")
    checklist_gate: bool = Field(True, title="Travel readiness needs somebody to confirm both awnings retracted",
                                 description="The checklist stage before travel cannot be completed without it.")
    show_on_plan: bool = Field(True, title="Show the awnings on the floor plan")
    timezone: str = Field("", max_length=64, title="Time zone (IANA name)", description="Empty: the RV's own, from the Location module.")
    keep_days: int = Field(730, ge=30, le=3650, title="Keep the history for (days)")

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
    def _sane(self):
        if self.front.entity_id and self.front.entity_id == self.rear.entity_id:
            raise ValueError("Each awning needs its own entity.")
        if not max(self.wind_advisory_mph, self.gust_advisory_mph) <= self.high_wind_mph <= self.severe_wind_mph:
            raise ValueError("The limits must rise: advisory, then high wind, then severe wind.")
        return self

    def awning(self, key: str) -> AwningConfig:
        return getattr(self, key)

    def entities(self) -> dict[str, str]:
        return {self.awning(k).entity_id: k for k in KEYS if self.awning(k).entity_id}


def settings_from(registry) -> AwningSettings:
    global _registry
    _registry = registry or _registry
    return AwningSettings.model_validate(registry.settings_for(MODULE) if registry is not None else {})


def _zone(name: str | None) -> ZoneInfo | None:
    try:
        return ZoneInfo(name) if name else None
    except (ZoneInfoNotFoundError, ValueError):
        return None


async def local_zone(session: AsyncSession, registry, s: AwningSettings) -> ZoneInfo:
    from rvcc.modules.network.tracking.timeline import gps_zone

    fallback = registry.settings_for("location").get("timezone") if registry is not None else None
    return _zone(s.timezone) or _zone(await gps_zone(session)) or _zone(fallback) or ZoneInfo("America/Chicago")


ha_cache.watch(MODULE, lambda registry: list(settings_from(registry).entities()))


# ---- reading a motor -----------------------------------------------------------------------------------------------
_RAW = {"0xC2": engine.OPENING, "0xC3": engine.CLOSING, "0xC0": engine.STOPPED, "0x00": engine.STOPPED}
_WORDS = {"opening": engine.OPENING, "closing": engine.CLOSING, "stopped": engine.STOPPED,
          "open": engine.STOPPED, "closed": engine.STOPPED}  # a cover's "closed" is no more proof than "stopped"


def motor_of(state: str | None, attributes: dict | None, swap: bool = False) -> str:
    """The motor's state. The integration calls every code it does not know "stopped": those are not taken as stopped here."""
    word = (state or "").strip().lower()
    if word in ha_cache.UNAVAILABLE:
        return engine.UNAVAILABLE
    motor = _WORDS.get(word, engine.UNVERIFIED)
    raw = str((attributes or {}).get("raw_status") or "")
    if motor == engine.STOPPED and raw and _RAW.get("0x" + raw[2:].upper()) != engine.STOPPED:
        return engine.UNVERIFIED
    if swap and motor in engine.MOVING:
        return engine.CLOSING if motor == engine.OPENING else engine.OPENING
    return motor


def hardware_position(attributes: dict | None) -> float | None:
    """A position the hardware itself reports, should it ever do so. Never mixed with the estimate."""
    for name in ("position", "current_position"):
        v = (attributes or {}).get(name)
        if isinstance(v, int | float) and not isinstance(v, bool) and 0 <= v <= 100:
            return float(v)
    return None


# Changes as they arrive, before the cache is written: entity id -> (state before began, state, attributes, began).
_live: dict[str, deque] = {}


def _on_transition(registry, entity_id: str, old: dict | None, new: dict | None) -> None:
    if not entity_id.startswith(("sensor.", "cover.")) or entity_id not in settings_from(registry).entities():
        return
    began = parse_time((new or {}).get("last_changed"))
    if new is None or began is None:
        return
    _live.setdefault(entity_id, deque(maxlen=200)).append(
        (parse_time((old or {}).get("last_changed")), new.get("state"), dict(new.get("attributes") or {}), began))


ha_cache.on_transition(MODULE, _on_transition)


def _chain(entity_id: str, since: datetime | None, swap: bool) -> tuple[list[tuple[datetime, str]], bool]:
    """What the stream delivered after `since`, and whether that is everything (each change follows the one before)."""
    out, complete, last = [], since is not None, since
    for before, state, attrs, began in list(_live.get(entity_id, ())):
        if last is not None and began < last:
            continue
        motor = motor_of(state, attrs, swap)
        if last is not None and began == last:  # the same state with other attributes
            if out and out[-1][0] == began and out[-1][1] != motor:
                out[-1] = (began, motor)
            continue
        if before != last:
            complete = False
        out.append((began, motor))
        last = began
    return out, complete


async def _history(session: AsyncSession, registry, entity_id: str, since: datetime, now: datetime, swap: bool) -> list[tuple[datetime, str]] | None:
    """The changes Home Assistant recorded. None when it cannot tell. The first point is the state at `since`."""
    if now - since > RECORDER:
        return None
    try:
        points = (await history_points(session, registry, [entity_id], since, now)).get(entity_id)
    except (NotSetUp, AdapterError) as exc:
        log.info("awning history not available: %s", exc)
        return None
    if not points or points[0][0] > since + LOOK_BACK:
        return None
    out: list[tuple[datetime, str]] = []
    for at, state in points:
        motor = motor_of(state, None, swap)
        if not out or out[-1][1] != motor:
            out.append((at, motor))
    return out


# ---- following the motors ------------------------------------------------------------------------------------------
_lock = asyncio.Lock()
_saved: dict[str, datetime] = {}
_loads_seen: dict[str, datetime] = {}  # the latest run whose load is written down


async def profiles(session: AsyncSession) -> dict[tuple[str, str], AwningProfile]:
    rows = (await session.execute(select(AwningProfile).where(AwningProfile.active.is_(True)))).scalars()
    return {(p.awning, p.direction): p for p in rows}


Cycles = dict[tuple[str, str], list[AwningCycle]]


async def cycles_of(session: AsyncSession, key: str | None = None) -> Cycles:
    """Every measured travel by awning and direction, newest first, from all sessions."""
    q = select(AwningCycle).order_by(AwningCycle.at.desc(), AwningCycle.id)
    out: Cycles = {}
    for c in (await session.execute(q.where(AwningCycle.awning == key) if key else q)).scalars():
        out.setdefault((c.awning, c.direction), []).append(c)
    await _add_rests(session, out)
    return out


async def _add_rests(session: AsyncSession, all_runs: Cycles) -> None:
    """How long the motor had rested before each uninterrupted cycle, from the movements RVCC saw. Works for old cycles too."""
    for (awning, direction), cycles in all_runs.items():
        m = AwningMovement
        rows = (await session.execute(select(m.direction, m.started_at, m.ended_at, m.seconds).where(
            m.awning == awning, m.direction == direction, m.ended_at <= max(c.at for c in cycles)).order_by(m.ended_at))).all()
        moves = [speed.Move(*r) for r in rows]
        rested, ends = speed.rests(moves), [x.ended_at for x in moves]
        for c in cycles:
            i = bisect_right(ends, c.at) - 1  # the cycle was saved right after its movement
            same = i >= 0 and c.parts <= 1 and moves[i].seconds is not None and abs(moves[i].seconds - c.seconds) < 0.5
            c.rest = rested[i] if same else None


def combined(cycles: list[AwningCycle], p: AwningProfile | None = None) -> engine.Combined:
    """p: the travel time in use. It knows since when measurements count."""
    since = _since(p)
    return engine.combine([engine.Sample(str(c.id), c.seconds, c.parts, c.choice, since is not None and c.at < since, speed.is_first(c.rest))
                           for c in cycles])


def _since(p: AwningProfile | None) -> datetime | None:
    """A calibration may take the place of the earlier ones, after a repair or in the cold. Those stay, but stop counting."""
    text = p.detail.get("since") if p is not None and p.detail else None
    return datetime.fromisoformat(text) if text else None


def differs(c: engine.Combined, p: AwningProfile | None) -> bool:
    """Whether the measurements say something else than the travel time in use."""
    if c.seconds is None:
        return False
    return p is None or abs(c.seconds - p.seconds) >= 0.05 or (p.quality != "manual" and (c.samples, c.quality) != (p.samples, p.quality))


def _combined_out(c: engine.Combined, cycles: list[AwningCycle]) -> dict:
    return {"seconds": c.seconds, "samples": c.samples, "spread_pct": round(c.spread * 100, 1), "quality": c.quality, "consistency": c.consistency,
            "method": c.method, "sessions": len({x.session_id for x in cycles if str(x.id) in c.used}),
            "first_pct": None if c.first is None else round(c.first * 100, 1),
            "review": sum(1 for x in cycles if x.choice == "auto" and {"outlier", "disagree"} & set(c.flags[str(x.id)]))}


def _share(p: AwningProfile | None) -> float:
    """How much of a distance the travel time may be wrong by."""
    first = abs(p.detail.get("first") or 0.0) if p is not None and p.detail else 0.0  # the next run may be the first after a rest
    return max(engine.SHARE_FEW if p is None or p.samples < 3 else max(engine.SHARE, p.spread), first)


RUNS = 60  # how many movements to look through for the latest ones over the whole travel


async def speed_of(session: AsyncSession, s: AwningSettings, key: str, prof: dict) -> speed.Speed:
    """The latest runs over the whole travel against the travel times in use, whoever moved the awning."""
    mine = {d: p for d in DIRECTIONS if (p := prof.get((key, d)))}
    if not mine:
        return speed.Speed()
    since = min(p.created_at for p in mine.values())
    moves = (await session.execute(select(AwningMovement).where(AwningMovement.awning == key, AwningMovement.started_at >= since)
                                   .order_by(AwningMovement.started_at.desc()).limit(RUNS + 1))).scalars().all()[::-1]
    if not moves:
        return speed.Speed()
    looks = (await session.execute(select(AwningEvent.at, AwningEvent.data).where(
        AwningEvent.awning == key, AwningEvent.kind.in_(("confirmed", "marked_unknown")),
        AwningEvent.at >= (moves[0].ended_at if len(moves) > RUNS else since - timedelta(days=1))).order_by(AwningEvent.at))).all()
    earlier = await session.scalar(select(func.max(AwningMovement.ended_at)).where(AwningMovement.awning == key, AwningMovement.started_at < since))
    return speed.judge(speed.full_runs(
        [speed.Move(m.direction, m.started_at, m.ended_at, m.seconds, m.from_position) for m in moves[len(moves) > RUNS:]],
        [(at, d.get("position")) for at, d in looks if earlier is None or at >= earlier],
        config_for(s, key, prof), {d: p.created_at for d, p in mine.items()},
        {d: f for d, p in mine.items() if (f := (p.detail or {}).get("first"))}))


def _speed_out(v: speed.Speed) -> dict:
    most = max(v.shares.values(), default=0.0)
    return {"change_pct": None if v.change is None else round(v.change * 100, 1), "count": v.count,
            "widened_pct": round(most * 100, 1) if most else None}


def config_for(s: AwningSettings, key: str, prof: dict, v: speed.Speed | None = None) -> engine.Config:
    a, b, more = prof.get((key, engine.OPENING)), prof.get((key, engine.CLOSING)), v.shares if v else {}
    return engine.Config(a.seconds if a else None, b.seconds if b else None, not any(p and p.quality == "inconsistent" for p in (a, b)),
                         s.grace_seconds, s.max_moves,
                         max(_share(a), more.get(engine.OPENING, 0)), max(_share(b), more.get(engine.CLOSING, 0)), v is not None and v.slower)


async def _observe(session: AsyncSession, registry, s: AwningSettings, key: str, st: engine.State, cfg: engine.Config,
                   row, now: datetime) -> list:
    """Bring one awning up to date. row: its entity in the cache."""
    c = s.awning(key)
    if st.source != c.entity_id:  # another sensor: what the old one said does not carry over
        fresh = engine.State(source=c.entity_id)
        for f in ("position", "confidence", "reason", "confirmed_position", "confirmed_kind", "confirmed_at", "confirmed_by"):
            setattr(fresh, f, getattr(st, f))
        if fresh.confidence in (engine.VISUAL, engine.ESTIMATED) and st.source is not None:
            fresh.confidence, fresh.reason = engine.UNCERTAIN, "contact_lost"
        st.__dict__.update(fresh.__dict__)
    found = row is not None and row.present and c.entity_id is not None
    motor = motor_of(row.state, row.attributes, c.swap_directions) if found else engine.UNAVAILABLE
    changed = (row.last_changed if found else None) or st.motor_since or now
    live, complete = _chain(c.entity_id or "", st.motor_since, c.swap_directions)
    if live and live[-1][0] >= changed:  # the stream is ahead of the cache
        changed, motor = live[-1]
    out: list = []
    news = st.motor_since is None or changed > st.motor_since or motor != st.motor
    missed, inside = False, cfg
    if news and st.motor_since is not None:
        steps = live if complete and live and live[-1][0] == changed else None
        if steps is None:
            known = max(st.motor_since, st.seen_at or st.motor_since)
            steps = await _history(session, registry, c.entity_id, known - LOOK_BACK, now, c.swap_directions) if found else None
            if steps is not None:
                # Home Assistant itself was away (a restart) when the recorder shows the sensor as unavailable, however briefly.
                inside = replace(cfg, grace_seconds=0)
                steps = [(at, m) for at, m in steps if at > st.motor_since and not (at <= known and m == st.motor)]
                missed = motor == engine.UNAVAILABLE  # silent for longer than its own time stamp says
            else:
                missed = not (motor != st.motor and st.seen_at and now - st.seen_at <= timedelta(seconds=cfg.grace_seconds + 5))
        for at, m in steps or []:
            if at < changed:
                out += engine.step(st, engine.Obs(at, m, at), inside)
    out += engine.step(st, engine.Obs(now, motor, max(changed, st.motor_since or changed) if motor == st.motor else changed, missed), inside)
    if live:
        done = _live.get(c.entity_id)
        while done and done[0][3] <= (st.motor_since or now):
            done.popleft()
    return out


def _store(session: AsyncSession, key: str, effects: list) -> None:
    for e in effects:
        if isinstance(e, engine.Moved):
            session.add(AwningMovement(id=uuid.uuid4(), awning=key, direction=e.direction, started_at=e.started_at, ended_at=e.ended_at,
                                       seconds=e.seconds, from_position=_r(e.from_position), to_position=_r(e.to_position),
                                       confidence=e.confidence, start_known=e.start_known, end_known=e.end_known))
        else:
            session.add(AwningEvent(id=uuid.uuid4(), at=e.at, awning=key, kind=e.kind, data={
                k: _r(v) if isinstance(v, float) else v for k, v in e.data.items()}))


def _r(v: float | None) -> float | None:
    return None if v is None else round(v, 1)


async def _row(session: AsyncSession, key: str) -> AwningState:
    row = await session.get(AwningState, key, with_for_update=True)
    if row is None:
        row = AwningState(key=key, data={})
        session.add(row)
    return row


async def _keep_loads(session: AsyncSession, key: str, attributes: dict | None, swap: bool) -> bool:
    """Write down the finished runs the sensor carries, each once. True when there was a new one."""
    found = {r.at: r for r in load.read(attributes)}
    if not found or max(found) == _loads_seen.get(key):
        return False
    known = set((await session.execute(select(AwningLoad.started_at).where(AwningLoad.awning == key, AwningLoad.started_at.in_(found)))).scalars())
    new = [r for at, r in found.items() if at not in known]
    session.add_all(AwningLoad(id=uuid.uuid4(), awning=key, direction=r.direction(swap), started_at=r.at, seconds=r.seconds, data=r.data()) for r in new)
    _loads_seen[key] = max(found)
    return bool(new)


async def process(session: AsyncSession, registry, now: datetime | None = None) -> bool:
    """Take the motors' states into account. True when something happened. While Home Assistant is not reachable nothing is
    assumed: what happened meanwhile comes from its history afterwards."""
    async with _lock:
        now = now or ha_cache.now()
        if registry is None or not registry.is_enabled(HA) or (await connection_info(session, registry))["state"] != "connected":
            return False
        s = settings_from(registry)
        prof = await profiles(session)
        cached = await ha_cache.get_states(session, list(s.entities()))
        any_news = False
        for key in KEYS:
            row = await _row(session, key)
            st, cfg = engine.State.load(row.data), config_for(s, key, prof, await speed_of(session, s, key, prof))
            before = (st.motor, st.motor_since, st.confidence, st.source)
            effects = await _observe(session, registry, s, key, st, cfg, cached.get(s.awning(key).entity_id or ""), now)
            wiz = engine.Wizard.load(row.wizard)
            if wiz is not None:
                if wiz.expired(now):
                    row.wizard = None
                else:
                    wiz.follow(st, effects, now)
                    if wiz.dump() != row.wizard:
                        row.wizard = wiz.dump()
            news = bool(effects) or before != (st.motor, st.motor_since, st.confidence, st.source)
            _store(session, key, effects)
            if news or now - _saved.get(key, now - SAVE_EVERY) >= SAVE_EVERY:
                row.data, _saved[key] = st.dump(), now
            e = cached.get(s.awning(key).entity_id or "")
            loads = e is not None and e.present and await _keep_loads(session, key, e.attributes, s.awning(key).swap_directions)
            any_news = any_news or news or loads
        await session.commit()
        return any_news


async def _broadcast() -> None:
    await hub.broadcast(Event(id=uuid.uuid4(), type="telemetry.updated", payload={"module": MODULE}, created_at=ha_cache.now()))


async def _on_ha_update(session: AsyncSession, changed: set[str], registry) -> None:
    if changed and not changed & set(settings_from(registry).entities()):
        return
    if await process(session, registry) or changed:
        await _broadcast()
    if changed:
        await weather_check(session, registry)


ha_cache.on_update(MODULE, _on_ha_update)


async def tick_job(ctx: JobContext) -> None:
    """Notices silence, which by itself changes nothing in Home Assistant."""
    async with database.session() as session:
        if await process(session, ctx.registry):
            await _broadcast()


async def weather_job(ctx: JobContext) -> None:
    async with database.session() as session:
        await weather_check(session, ctx.registry)


async def housekeeping_job(ctx: JobContext) -> None:
    s = settings_from(ctx.registry)
    old = ha_cache.now() - timedelta(days=s.keep_days)
    async with database.session() as session:
        await session.execute(delete(AwningMovement).where(AwningMovement.started_at < old))
        await session.execute(delete(AwningEvent).where(AwningEvent.at < old))
        await session.commit()


# ---- the current picture -------------------------------------------------------------------------------------------
REASONS = {
    "never_confirmed": "Nobody has confirmed its position yet.", "confirmed": "Confirmed by looking at it.",
    "travel_time": "Estimated from the motor's running time.", "marked_unknown": "Marked as unknown.",
    "lost_while_moving": "Contact was lost while it was moving.", "contact_lost": "It could have moved while the motor status was missing.",
    "missed": "A movement may have been missed.", "start_not_seen": "It was already moving when RVCC started watching.",
    "start_unknown": "It moved from a position that was not known.", "not_calibrated": "Calibrate it to estimate its position.",
    "ran_past_end": "The motor ran longer than the calibration allows.", "calibration_varies": "The calibration cycles differed too much.",
    "error_grown": "The possible error has grown too large since somebody last looked.",
    "many_moves": "Many movements since somebody last looked.", "unverified_code": "The motor reports a code RVCC does not know.",
}


class Picture:
    """Both awnings at one moment, for the screen, the weather, Atlas and the checklist."""

    def __init__(self, s, prof, speeds: dict[str, speed.Speed], cycles: Cycles, rows, cached, conn: str, now: datetime):
        self.speeds, self.s, self.prof, self.cycles, self.now, self.conn = speeds, s, prof, cycles, now, conn
        self.states, self.views, self.cfgs, self.wizards, self.rows = {}, {}, {}, {}, cached
        for key in KEYS:
            row, c = rows.get(key), s.awning(key)
            st = engine.State.load(row.data if row else None)
            e = cached.get(c.entity_id or "")
            contact = conn == "connected" and e is not None and e.present and motor_of(e.state, e.attributes) != engine.UNAVAILABLE
            cfg = config_for(s, key, prof, speeds[key])
            self.states[key], self.cfgs[key] = st, cfg
            self.views[key] = engine.view(st, now, cfg, contact=contact)
            w = engine.Wizard.load(row.wizard if row else None)
            self.wizards[key] = w if w is not None and not w.expired(now) else None

    def exposed(self) -> list[protect.Exposed]:
        out = []
        for k in KEYS:
            if self.s.awning(k).entity_id is None or self.states[k].seen_at is None:
                continue  # an RV without these awnings needs no warning about them
            v = self.views[k]
            out.append(protect.Exposed(k, _said(self.s.awning(k).name), v.exposure, v.status, v.confidence, v.position))
        return out


def _said(name: str) -> str:
    from rvcc.modules.atlas import words

    return words.spoken_name(name)


async def picture(session: AsyncSession, registry, now: datetime | None = None) -> Picture:
    s = settings_from(registry)
    rows = {r.key: r for r in (await session.execute(select(AwningState).where(AwningState.key.in_(KEYS)))).scalars()}
    conn = (await connection_info(session, registry))["state"]
    prof = await profiles(session)
    return Picture(s, prof, {k: await speed_of(session, s, k, prof) for k in KEYS}, await cycles_of(session), rows, await ha_cache.get_states(session, list(s.entities())), conn, now or ha_cache.now())


async def weather_check(session: AsyncSession, registry, now: datetime | None = None) -> protect.Decision | None:
    p = await picture(session, registry, now)
    items = p.exposed()
    if not items:
        return None
    async with _lock:
        return await protect.run(session, registry, p.s, items, await local_zone(session, registry, p.s), p.now)


def _profile_out(p: AwningProfile | None) -> dict | None:
    return None if p is None else {"seconds": p.seconds, "samples": p.samples, "spread_pct": round(p.spread * 100, 1), "quality": p.quality,
                                   "consistency": engine.consistency(p.samples, p.spread), "at": p.created_at, "method": p.detail.get("method"),
                                   "sessions": p.detail.get("sessions")}


def awning_out(p: Picture, key: str) -> dict:
    s, st, v, w = p.s.awning(key), p.states[key], p.views[key], p.wizards[key]
    e = p.rows.get(s.entity_id or "")
    attrs = (e.attributes if e is not None and e.present else None) or {}
    connection = ("not_set" if s.entity_id is None else "ha_down" if p.conn != "connected" else "not_found" if e is None or not e.present
                  else "unavailable" if not v.contact else "connected")
    a, b = p.prof.get((key, engine.OPENING)), p.prof.get((key, engine.CLOSING))
    all_runs = {d: p.cycles.get((key, d), []) for d in DIRECTIONS}
    found = {d: combined(x, p.prof.get((key, d))) for d, x in all_runs.items()}
    calibration = "none" if not (a or b) else "partial" if not (a and b) else (
        "inconsistent" if "inconsistent" in (a.quality, b.quality) else "calibrated")
    moving = v.motor in engine.MOVING
    full = p.cfgs[key].full(v.motor) if moving else None
    return {
        "key": key, "name": s.name, "size": s.width_text, "status": v.status, "position": v.position, "confidence": v.confidence,
        # Points either way. may_be_in: fully retracted is within that range, which still is no confirmation.
        "error": v.error, "may_be_in": v.status == "partial" and v.error is not None and v.confidence == engine.ESTIMATED and v.position <= v.error,
        # past_end: the motor still runs although the estimate has reached the end. doubtful: it may be out although the estimate says in.
        "past_end": v.past_end, "doubtful": v.doubtful,
        "reason": v.reason, "reason_text": REASONS.get(v.reason, ""), "exposure": v.exposure,
        # The last estimate, for a position that is uncertain. It must not be shown as the position.
        "last_estimate": _r(st.position) if v.confidence == engine.UNCERTAIN else None,
        "motor": v.motor, "moving_since": st.move_started if moving else None,
        "start_position": _r(st.position) if moving and v.position is not None else None, "full_seconds": full,
        "connection": connection, "connected": connection == "connected",
        "silent_since": st.gap_since or (st.seen_at if connection != "connected" else None),
        "last_moved_at": st.last_move_at, "last_direction": st.last_direction, "last_retracted_at": st.last_retracted_at,
        "confirmed": {"position": st.confirmed_position, "kind": st.confirmed_kind, "at": st.confirmed_at, "by": st.confirmed_by,
                      "holds": st.intact and v.confidence == engine.VISUAL} if st.confirmed_at else None,
        "calibration": {"status": calibration, "extend": _profile_out(a), "retract": _profile_out(b),
                        "speed": _speed_out(p.speeds[key]), "measured": sum(len(x) for x in all_runs.values()),
                        "review": sum(_combined_out(found[d], x)["review"] for d, x in all_runs.items()),
                        # Times entered by hand stay until somebody replaces them.
                        "update": any(differs(found[d], q) and not (q and q.quality == "manual") for d, q in ((engine.OPENING, a), (engine.CLOSING, b)))},
        "hardware_position": hardware_position(attrs), "raw_status": attrs.get("raw_status"), "control_disabled": attrs.get("control_disabled"),
        "entity_id": s.entity_id, "place": s.place.model_dump(), "wizard": _wizard_out(w, {DIRECTIONS[d]: _combined_out(found[d], x) for d, x in all_runs.items()},
                                                                                                 {DIRECTIONS[d]: (x, p.prof.get((key, d))) for d, x in all_runs.items()}),
    }


def _alone(w: engine.Wizard, cycles: list[AwningCycle]) -> speed.Session:
    mine = [c for c in cycles if c.session_id == w.id]
    return speed.session([c.seconds for c in mine], [c.parts for c in mine], [speed.is_first(c.rest) for c in mine])


def _wizard_out(w: engine.Wizard | None, found: dict[str, dict], known: dict[str, tuple[list[AwningCycle], AwningProfile | None]]) -> dict | None:
    """result: what will be saved, from this calibration together with the earlier ones. alone: this calibration on its own, and how
    far it is from the time in use. replace: it may take the place of the earlier ones."""
    if w is None:
        return None
    runs = {k: found[k] if v else None for k, v in (("extend", w.extend), ("retract", w.retract))}
    measured = [k for k, v in runs.items() if v]
    alone = {}
    for k in runs:
        cycles, p = known[k]
        x = _alone(w, cycles)
        alone[k] = None if x.seconds is None else {
            "seconds": x.seconds, "samples": x.samples, "valid": x.valid, "change_pct": round((x.seconds / p.seconds - 1) * 100, 1) if p else None,
            "differs": p is not None and abs(x.seconds / p.seconds - 1) >= speed.SIGNIFICANT}
    return {"id": w.id, "step": w.step, "by": w.by, "started_at": w.started_at, "seconds": w.seconds, "parts": w.parts,
            "running_since": w.running_since, "problem": w.problem, "cycles": {"extend": w.extend, "retract": w.retract}, "result": runs, "alone": alone,
            "replace": bool(measured) and all(alone[k]["valid"] for k in measured)
            and any(c.session_id != w.id and (_since(p) is None or c.at >= _since(p)) for k in measured for c, p in ((c, known[k][1]) for c in known[k][0]))}


async def snapshot(session: AsyncSession, registry, now: datetime | None = None) -> dict:
    p = await picture(session, registry, now)
    row = await session.get(AwningState, protect.ROW)
    data = (row.data if row else None) or {}
    r = await protect.look(session, registry, p.s, p.now, {"samples": data.get("samples", []), "level": data.get("level")})
    items = p.exposed()
    hit = protect.exposed_at(items, r.level) if r.level else []
    tz = await local_zone(session, registry, p.s)
    warn = None
    if p.s.protection and hit and r.known:
        m = protect.build(r, hit, len(items), p.now, tz, "")
        warn = {"severity": m.severity, "title": m.title, "text": m.text, "awnings": [x.key for x in hit], "when": "now" if r.main.at is None else "forecast"}
    return {
        "at": p.now, "connection": p.conn, "timezone": tz.key, "show_on_plan": p.s.show_on_plan, "awnings": [awning_out(p, k) for k in KEYS if p.s.awning(k).entity_id],
        "weather": {"on": p.s.protection, "known": r.known, "problem": r.problem, "level": r.level, "wind_mph": _r(r.wind_mph), "gust_mph": _r(r.gust_mph),
                    "next_gust_mph": _r(r.next_gust_mph), "next_gust_at": r.next_gust_at, "observed_at": r.observed_at, "warning": warn,
                    "reasons": [x.out() | {"text": protect._weather(x, p.now, tz)} for x in r.reasons], "lookahead_hours": p.s.lookahead_hours,
                    "limits": {k: getattr(p.s, f"{k}_mph") for k in ("wind_advisory", "gust_advisory", "high_wind", "severe_wind")}},
        "controls": control.describe(),
    }


# ---- alerts --------------------------------------------------------------------------------------------------------
async def alert_conditions(session: AsyncSession, registry) -> list[AlertCondition]:
    p = await picture(session, registry)
    if p.conn != "connected":  # that has an alert of its own. What was up stays up: nobody knows
        from rvcc.modules.control_center.models import Alert

        held = (await session.execute(select(Alert).where(Alert.cleared_at.is_(None), Alert.key == "awnings:contact"))).scalars().all()
        out = [AlertCondition(a.key, a.severity, a.title, a.detail, a.module, a.entity_id) for a in held]
    else:
        gone = []
        for k in KEYS:
            c, st = p.s.awning(k), p.states[k]
            if c.entity_id and not p.views[k].contact and st.gap_since and p.now - st.gap_since >= timedelta(minutes=p.s.contact_alert_minutes):
                gone.append(c)
        out = [AlertCondition("awnings:contact", "warning", f"{' and '.join(c.name for c in gone)}: motor status missing",
                              "RVCC cannot see whether it moves. Look at it before windy weather or travel.", MODULE, gone[0].entity_id)] if gone and p.s.contact_alert else []
    row = await session.get(AwningState, protect.ROW)
    data = (row.data if row else None) or {}
    items = p.exposed()
    r = await protect.look(session, registry, p.s, p.now, data)
    return out + protect.conditions(p.s, r, items, data.get("up") or {}, p.now, await local_zone(session, registry, p.s))


def _own_messages() -> None:
    from rvcc.modules import notifications

    notifications.own_alerts(protect.ALERT)  # protect.py sends these itself, with reminders and the all-clear


_own_messages()


# ---- travel readiness ----------------------------------------------------------------------------------------------
def readiness(p: Picture, since: datetime | None) -> dict:
    """May the RV leave as far as the awnings are concerned? Only when a person looked at both, since the departure began, and
    nothing moved or went unseen afterwards. An estimated 0% never counts."""
    items = []
    for k in KEYS:
        c, st, v = p.s.awning(k), p.states[k], p.views[k]
        if c.entity_id is None:
            continue
        looked = st.confirmed_kind == "retracted" and st.confirmed_at is not None and (since is None or st.confirmed_at >= since)
        ok = looked and st.intact and st.motor not in engine.MOVING and (v.status == "confirmed_retracted" or not v.contact)
        # Without contact the confirmation is all there is. It holds for a while, then somebody should look again.
        if ok and not v.contact and p.now - st.confirmed_at > timedelta(minutes=30):
            ok = False
        if ok:
            text, why = "Confirmed retracted", None
        elif v.status == "moving":
            text, why = "Moving", "Wait until it has stopped."
        elif v.exposure == "out" and v.position is not None:
            text, why = f"About {v.position:.0f}% extended", "Retract it with the factory controls, then confirm it by looking."
        elif not v.contact:
            text, why = "Motor status missing", "Look at the awning and confirm that it is fully retracted."
        elif v.status == "confirmed_retracted":
            text, why = "Confirmed retracted before this departure", "Look once more and confirm it for this trip."
        elif v.status == "estimated_retracted":
            text, why = "Probably retracted (estimate)", "An estimate is not enough for travel. Look at it and confirm."
        else:
            text, why = "Position not certain", "Look at the awning and confirm that it is fully retracted."
        items.append({"key": k, "name": c.name, "ok": ok, "text": text, "why": why, "status": v.status, "confidence": v.confidence,
                      "connected": v.contact, "confirmed_at": st.confirmed_at if looked else None, "confirmed_by": st.confirmed_by if looked else None})
        items[-1]["watched"] = st.seen_at is not None  # Home Assistant has reported it at least once
    # An RV without these sensors must not be kept from travelling by them.
    return {"ready": bool(items) and all(i["ok"] for i in items), "items": items, "since": since,
            "required": p.s.checklist_gate and any(i["watched"] for i in items)}


async def departure(session: AsyncSession, registry, now: datetime | None = None) -> dict:
    from rvcc.modules.checklist.models import Cycle

    since = await session.scalar(select(Cycle.started_at).where(Cycle.status == "active")) if registry.is_enabled("checklist") else None
    return readiness(await picture(session, registry, now), since)


async def _gate(session: AsyncSession, cycle, stage, following) -> str | None:
    """Asked by the checklist when the stage before travel is to be completed."""
    if _registry is None or not _registry.is_enabled(MODULE):
        return None
    p = await picture(session, _registry)
    left = [i["name"] for i in readiness(p, cycle.started_at)["items"] if i["watched"] and not i["ok"]] if p.s.checklist_gate else []
    return f"Look at the awnings first and confirm that they are fully retracted: {', '.join(left)}." if left else None


_registry = None  # the checklist's rules know nothing of modules, so this one remembers its own


checklist.before_travel(_gate)


# ---- API -----------------------------------------------------------------------------------------------------------
router = APIRouter(prefix="/api/awnings", tags=["awnings"])
router.include_router(control_api.router)  # practice only, see control.py
Key = Literal["front", "rear"]
Adult = Depends(require_role(Role.adult))  # these answers decide about warnings and travel readiness


async def _changed(db: AsyncSession, reg) -> dict:
    await db.commit()
    await _broadcast()
    await weather_check(db, reg)
    return await snapshot(db, reg)


def _refuse(code: str, message: str, status: int = 409) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})


@router.get("/current")
async def current(request: Request, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    return await snapshot(db, request.app.state.registry)


@router.get("/readiness")
async def travel_readiness(request: Request, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Both awnings for the departure checklist. Nothing here ticks a task."""
    return await departure(db, request.app.state.registry)


@router.get("/history")
async def history(awning: Key | None = None, limit: int = Query(50, ge=1, le=200), before: datetime | None = None,
                  _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Movements and events, newest first."""
    m = select(AwningMovement).order_by(AwningMovement.ended_at.desc()).limit(limit + 1)
    e = select(AwningEvent, User.display_name).outerjoin(User, User.id == AwningEvent.user_id).order_by(AwningEvent.at.desc()).limit(limit + 1)
    # What a movement or a confirmation did to the confidence is plain from the movement or confirmation itself.
    e = e.where((AwningEvent.kind != "confidence") | AwningEvent.data["reason"].as_string().not_in(("confirmed", "travel_time", "marked_unknown")))
    if awning:
        m, e = m.where(AwningMovement.awning == awning), e.where((AwningEvent.awning == awning) | AwningEvent.awning.is_(None))
    if before:
        m, e = m.where(AwningMovement.ended_at < before), e.where(AwningEvent.at < before)
    items = [{"id": str(x.id), "at": x.ended_at, "type": "movement", "awning": x.awning, "direction": DIRECTIONS[x.direction], "started_at": x.started_at,
              "seconds": x.seconds, "from": x.from_position, "to": x.to_position, "confidence": x.confidence,
              "complete": x.start_known and x.end_known} for x in (await db.execute(m)).scalars()]
    items += [{"id": str(x.id), "at": x.at, "type": x.kind, "awning": x.awning, "by": who,
               **({"text": REASONS.get(x.data.get("reason"), "")} if x.kind == "confidence" else {}), **x.data} for x, who in (await db.execute(e)).all()]
    items.sort(key=lambda x: x["at"], reverse=True)
    return {"items": items[:limit], "more": len(items) > limit}


class Confirm(BaseModel):
    kind: Literal["retracted", "extended", "custom", "unknown"]
    position: float | None = Field(None, ge=0, le=100)

    @model_validator(mode="after")
    def _p(self):
        if self.kind == "custom" and self.position is None:
            raise ValueError("Enter how far it is extended, in percent.")
        return self


async def _confirm(db: AsyncSession, key: str, row: AwningState, st: engine.State, kind: str, position: float | None, user: User, now: datetime) -> None:
    said = {"estimate": st.position} if kind != "unknown" and st.confidence == engine.ESTIMATED and st.position is not None else {}
    _store(db, key, engine.confirm(st, now, kind, position, user.display_name))
    db.add(AwningEvent(id=uuid.uuid4(), at=now, awning=key, kind="confirmed" if kind != "unknown" else "marked_unknown",
                       data={"position": st.position, "as": kind, **said}, user_id=user.id))
    await db.flush()
    st.error_scale = (await _accuracy(db, key)).scale
    row.data, _saved[key] = st.dump(), now
    audit.record(db, "awnings.confirmed", actor_id=user.id, target=f"awning:{key}", detail={"as": kind, "position": st.position})


async def _still(db: AsyncSession, reg, key: str) -> tuple[AwningState, engine.State, datetime]:
    """The awning's row, up to date and locked. Not while its motor runs: the position would be wrong at once."""
    await process(db, reg)
    p = await picture(db, reg)
    if p.s.awning(key).entity_id is None:
        raise _refuse("not_set", "This awning has no sensor yet.")
    if p.views[key].motor in engine.MOVING:
        raise _refuse("moving", "The awning is moving. Wait until it has stopped.")
    row = await _row(db, key)
    return row, engine.State.load(row.data), ha_cache.now()


@router.post("/{key}/confirm")
async def confirm(key: Key, body: Confirm, request: Request, user: User = Adult, db: AsyncSession = Depends(get_db)) -> dict:
    """Somebody looked at the awning. This only records what they saw."""
    reg = request.app.state.registry
    row, st, now = await _still(db, reg, key)
    async with _lock:
        if row.wizard:
            raise _refuse("calibrating", "A calibration is running. Finish or cancel it first.")
        await _confirm(db, key, row, st, body.kind, body.position, user, now)
        await db.commit()
    return await _changed(db, reg)


# ---- calibration
class WizardStep(BaseModel):
    """start; reached: the awning is where the step wants it; again: measure this step once more; cycle: another round; finish; cancel."""

    action: Literal["start", "reached", "again", "cycle", "finish", "cancel"]
    replace: bool = False  # finish: count only this calibration from now on. The earlier ones stay


@router.post("/{key}/calibration")
async def calibration(key: Key, body: WizardStep, request: Request, user: User = Adult, db: AsyncSession = Depends(get_db)) -> dict:
    """The guided calibration. RVCC only watches and measures: the person moves the awning with the factory switch."""
    reg = request.app.state.registry
    if body.action == "cancel":
        row = await _row(db, key)
        row.wizard = None
        return await _changed(db, reg)
    row, st, now = await _still(db, reg, key)
    async with _lock:
        w = engine.Wizard.load(row.wizard)
        if w is not None and w.expired(now):
            w = None
        if body.action == "start":
            if st.gap_since is not None or st.motor != engine.STOPPED or (await connection_info(db, reg))["state"] != "connected":
                raise _refuse("no_contact", "The motor status is not available right now, so nothing could be measured.")
            w = engine.Wizard(str(uuid.uuid4()), user.display_name, now, now)
        elif w is None:
            raise _refuse("no_calibration", "No calibration is running.")
        elif body.action == "again":
            _again(w, now)
        elif body.action == "reached":
            await _reached(db, key, row, st, w, user, now)
        elif body.action == "cycle":
            if w.step != "review":
                raise _refuse("wrong_step", "Finish this cycle first.")
            w.reset("extend" if st.confidence == engine.VISUAL and st.confirmed_kind == "retracted" and st.intact else "confirm_retracted", now)
        elif body.action == "finish":
            await _finish(db, key, w, user, now, body.replace)
            w = None
        row.wizard = w.dump() if w else None
        await db.commit()
    return await _changed(db, reg)


def _again(w: engine.Wizard, now: datetime) -> None:
    """A measurement went wrong. Extending is measured from a confirmed retracted awning, retracting from an extended one."""
    if w.step == "extend":
        w.reset("confirm_retracted", now)
    elif w.step == "retract":
        w.reset("confirm_extended", now)


async def _reached(db: AsyncSession, key: str, row: AwningState, st: engine.State, w: engine.Wizard, user: User, now: datetime) -> None:
    if w.step in ("confirm_retracted", "confirm_extended"):
        kind = w.step.removeprefix("confirm_")
        await _confirm(db, key, row, st, kind, None, user, now)
        w.reset("extend" if kind == "retracted" else "retract", now)
        return
    if w.wanted is None:
        raise _refuse("wrong_step", "Nothing is being measured.")
    if w.problem:
        raise _refuse(w.problem, "This measurement cannot be used. Start this step again.")
    if w.seconds < engine.MIN_TRAVEL:
        raise _refuse("too_short", "RVCC has not seen the awning travel all the way yet.")
    (w.extend if w.step == "extend" else w.retract).append(w.seconds)
    db.add(AwningCycle(id=uuid.uuid4(), awning=key, session_id=w.id, direction=w.wanted, seconds=w.seconds, parts=w.parts, at=now, user_id=user.id))
    await _confirm(db, key, row, st, "extended" if w.step == "extend" else "retracted", None, user, now)
    w.reset("retract" if w.step == "extend" else "review", now)


async def _use(db: AsyncSession, key: str, direction: str, seconds: float, samples: int, spread: float, quality: str, user: User, now: datetime,
               detail: dict | None = None, since: datetime | None = None) -> None:
    """since: only measurements from then on count. Once set it stays, also for a time entered by hand."""
    since = since or _since((await profiles(db)).get((key, direction)))
    await db.execute(update(AwningProfile).where(AwningProfile.awning == key, AwningProfile.direction == direction, AwningProfile.active.is_(True))
                     .values(active=False))
    db.add(AwningProfile(id=uuid.uuid4(), awning=key, direction=direction, seconds=seconds, samples=samples, spread=spread, quality=quality,
                         active=True, detail={**(detail or {}), **({"since": since.isoformat()} if since else {})}, created_at=now, user_id=user.id))


async def _use_combined(db: AsyncSession, key: str, found: dict[str, tuple[engine.Combined, list[AwningCycle]]], user: User, now: datetime,
                        since: datetime | None = None) -> None:
    done = {}
    for direction, (c, cycles) in found.items():
        o = _combined_out(c, cycles)
        await _use(db, key, direction, c.seconds, c.samples, c.spread, c.quality, user, now,
                   {"cycles": c.used, "method": c.method, "sessions": o["sessions"], "first": c.first}, since)
        done[DIRECTIONS[direction]] = {k: o[k] for k in ("seconds", "samples", "sessions", "quality", "method")}
    if since:
        done["replaced"] = True
    db.add(AwningEvent(id=uuid.uuid4(), at=now, awning=key, kind="calibrated", data=done, user_id=user.id))
    audit.record(db, "awnings.calibrated", actor_id=user.id, target=f"awning:{key}", detail=done)


async def _finish(db: AsyncSession, key: str, w: engine.Wizard, user: User, now: datetime, replace_all: bool = False) -> None:
    """The directions measured now, together with every earlier session. replace_all: without them, from now on."""
    all_runs, prof = await cycles_of(db, key), await profiles(db)
    if replace_all:
        for d, runs in ((engine.OPENING, w.extend), (engine.CLOSING, w.retract)):
            if runs and not _alone(w, all_runs.get((key, d), [])).valid:
                raise _refuse("not_validated", "Only a calibration with two alike, uninterrupted runs in each direction can replace the earlier ones.")
        all_runs = {k: [c for c in x if c.session_id == w.id] for k, x in all_runs.items()}
    found = {d: (combined(all_runs.get((key, d), []), None if replace_all else prof.get((key, d))), all_runs.get((key, d), []))
             for d, runs in ((engine.OPENING, w.extend), (engine.CLOSING, w.retract)) if runs}
    found = {d: x for d, x in found.items() if x[0].seconds is not None}
    if not found:
        raise _refuse("nothing_measured", "Nothing has been measured yet.")
    await _use_combined(db, key, found, user, now, w.started_at if replace_all else None)


class Times(BaseModel):
    extend_seconds: float | None = Field(None, ge=engine.MIN_TRAVEL, le=600)
    retract_seconds: float | None = Field(None, ge=engine.MIN_TRAVEL, le=600)


@router.put("/{key}/times")
async def set_times(key: Key, body: Times, request: Request, user: User = Adult, db: AsyncSession = Depends(get_db)) -> dict:
    """Correct the travel times by hand, for example with a stopwatch."""
    reg, now, done = request.app.state.registry, ha_cache.now(), {}
    async with _lock:
        for direction, v in ((engine.OPENING, body.extend_seconds), (engine.CLOSING, body.retract_seconds)):
            if v is not None:
                await _use(db, key, direction, v, 0, 0.0, "manual", user, now)
                done[DIRECTIONS[direction]] = {"seconds": v, "samples": 0, "quality": "manual"}
        if not done:
            raise _refuse("nothing", "Enter at least one time.", 422)
        db.add(AwningEvent(id=uuid.uuid4(), at=now, awning=key, kind="calibrated", data=done, user_id=user.id))
        audit.record(db, "awnings.times_set", actor_id=user.id, target=f"awning:{key}", detail=done)
        await db.commit()
    return await _changed(db, reg)


async def _calibrations(db: AsyncSession, key: str) -> dict:
    who = {i: name for i, name in await db.execute(select(User.id, User.display_name))}
    prof, runs = await profiles(db), await cycles_of(db, key)
    p = (await db.execute(select(AwningProfile).where(AwningProfile.awning == key).order_by(AwningProfile.created_at.desc()).limit(50))).scalars().all()
    v = await speed_of(db, settings_from(_registry), key, prof)
    before = {x.id: next((y for y in p[i + 1:] if y.direction == x.direction), None) for i, x in enumerate(p)}
    result, cycles = {}, []
    for d, name in DIRECTIONS.items():
        mine, active = runs.get((key, d), []), prof.get((key, d))
        c = combined(mine, active)
        result[name] = {**_combined_out(c, mine), "in_use": _profile_out(active), "differs": differs(c, active)}
        in_profile = (active.detail.get("cycles") if active else None) or []
        cycles += [{"id": str(x.id), "session": x.session_id, "direction": name, "seconds": x.seconds, "parts": x.parts, "continuous": x.parts <= 1,
                    "choice": x.choice, "used": str(x.id) in c.used, "in_use": str(x.id) in in_profile, "flags": c.flags[str(x.id)],
                    "first": speed.is_first(x.rest), "rest_minutes": None if x.rest is None else round(x.rest.total_seconds() / 60, 1),
                    "diff_pct": round((x.seconds / c.seconds - 1) * 100, 1) if c.seconds else None, "at": x.at, "by": who.get(x.user_id)} for x in mine]
    cycles.sort(key=lambda x: x["at"], reverse=True)
    return {"cycles": cycles, "combined": result,
            "profiles": [{"id": str(x.id), "direction": DIRECTIONS[x.direction], "active": x.active, "by": who.get(x.user_id), **_profile_out(x),
                          "change_pct": round((x.seconds / y.seconds - 1) * 100, 1) if (y := before[x.id]) else None, "replaced": _replaced(x, y)} for x in p],
            "speed": {**_speed_out(v), "runs": [{"at": r.at, "direction": DIRECTIONS[r.direction], "seconds": r.seconds, "confirmed": r.confirmed,
                                                 "change_pct": round(r.change * 100, 1)} for r in v.runs[:12]]}}


def _replaced(p: AwningProfile, before: AwningProfile | None) -> bool:
    """Whether the earlier measurements stopped counting with this travel time."""
    return _since(p) is not None and _since(p) != _since(before)


@router.get("/{key}/calibrations")
async def calibrations(key: Key, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Every measured cycle, what they say together, and every travel time that was ever in use."""
    return await _calibrations(db, key)


async def _looks(db: AsyncSession, key: str) -> tuple[list[accuracy.Look], int]:
    """Every look at the awning with the movements since the one before, oldest first, from the whole history."""
    e = select(AwningEvent, User.display_name).outerjoin(User, User.id == AwningEvent.user_id)
    e = e.where(AwningEvent.awning == key, AwningEvent.kind.in_(("confirmed", "marked_unknown", "confidence", "resumed"))).order_by(AwningEvent.at)
    events = (await db.execute(e)).all()
    moves = list((await db.execute(select(AwningMovement).where(AwningMovement.awning == key).order_by(AwningMovement.ended_at))).scalars())
    cycles = {x for x in (await db.execute(select(AwningCycle.at).where(AwningCycle.awning == key))).scalars()}
    grace = settings_from(_registry).grace_seconds
    out, before, broken, not_seen, n = [], None, False, 0, 0
    for ev, who in events:
        if ev.kind == "confidence":  # something went unseen. What only follows from the estimate itself does not matter here
            broken = broken or ev.data.get("reason") in UNSEEN
            continue
        if ev.kind == "resumed":
            broken = broken or (ev.data.get("seconds") or 0) > grace
            continue
        since = []
        while n < len(moves) and moves[n].ended_at <= ev.at:
            since.append(moves[n])
            n += 1
        seen = ev.data.get("position") if ev.kind == "confirmed" else None
        if before is not None and seen is not None and since:
            if broken or any(m.seconds is None for m in since):
                not_seen += 1
            else:
                last = since[-1]
                said = ev.data.get("estimate", last.to_position if last.confidence == engine.ESTIMATED else None)
                out.append(accuracy.Look(ev.at, before, seen, [accuracy.Leg(m.direction, m.seconds) for m in since],
                                         ev.data.get("as") != "custom", ev.at in cycles, said, who))
        before, broken = seen, False
    return out, not_seen


UNSEEN = ("lost_while_moving", "contact_lost", "missed", "start_not_seen", "unverified_code")


async def _accuracy(db: AsyncSession, key: str) -> accuracy.Report:
    looks, not_seen = await _looks(db, key)
    s, prof = settings_from(_registry), await profiles(db)
    return accuracy.report(looks, config_for(s, key, prof, await speed_of(db, s, key, prof)), not_seen)


def _figures_out(f: accuracy.Figures) -> dict:
    return {"count": f.count, "bias": _r(f.bias), "typical": _r(f.typical), "worst": _r(f.worst), "within": f.within}


@router.get("/{key}/accuracy")
async def accuracy_report(key: Key, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """The estimate against what people saw. A report only: nothing is corrected by it."""
    r = await _accuracy(db, key)
    items = [{"at": c.look.at, "by": c.look.by, "seen": _r(c.look.seen), "exact": c.look.exact, "said": _r(c.look.said), "estimate": _r(c.estimate),
              "error": _r(c.error), "margin": _r(c.margin * r.scale), "movements": len(c.look.legs),
              "seconds": {name: round(sum(x.seconds for x in c.look.legs if x.direction == d), 2) for d, name in DIRECTIONS.items()},
              "note": "calibration" if c.look.calibration else "at_end" if c.at_end else None} for c in reversed(r.compared)]
    return {"items": items[:100], "all": _figures_out(r.all), "extend": _figures_out(r.extend), "retract": _figures_out(r.retract), "both": _figures_out(r.both),
            "not_seen": r.not_seen, "scale": round(r.scale, 2),
            "travel": {DIRECTIONS[d]: {"points": c.points, "needed": c.needed, "result": c.result, "bulge": _r(c.bulge)} for d, c in r.curves.items()}}


LOADS = 60  # runs that go to the page


@router.get("/{key}/loads")
async def loads(key: Key, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """The motor load of the latest runs. For looking at only: no position, confidence or travel time follows from it."""
    rows = (await db.execute(select(AwningLoad).where(AwningLoad.awning == key).order_by(AwningLoad.started_at.desc()).limit(LOADS))).scalars().all()[::-1]
    runs = [load.Run(x.direction, x.started_at, x.seconds, load.analyze(x.seconds, x.data)) for x in rows]
    pauses = [load.went_on(r, runs[i + 1] if i + 1 < len(runs) else None) for i, r in enumerate(runs)]
    items = [{"id": str(x.id), "at": x.started_at, "direction": DIRECTIONS[x.direction], "seconds": x.seconds, "ended_by": x.data.get("ended_by"),
              "rested_s": x.data.get("rested_s"), "gap_s": x.data.get("gap_s"), "silence_s": x.data.get("silence_s"), "faults": x.data.get("faults") or [],
              "amps": x.data.get("amps") or [], "volts": x.data.get("volts") or [], "usual": r.load.usual, "peak": r.load.peak, "end": r.load.end,
              "end_before_s": r.load.end_before, "rise": r.load.rise, "volts_range": r.load.volts, "went_on_after_s": pause}
             for x, r, pause in zip(rows, runs, pauses, strict=True)][::-1]
    return {"items": items, "summary": {name: vars(load.summarize(runs, d)) for d, name in DIRECTIONS.items()}, "rise_factor": load.RISE}


class Choice(BaseModel):
    """exclude: never count it. use: count it even though it was interrupted or is an outlier. auto: let RVCC decide."""

    ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
    choice: Literal["auto", "use", "exclude"]


@router.put("/{key}/calibrations/choice")
async def choose_cycles(key: Key, body: Choice, user: User = Adult, db: AsyncSession = Depends(get_db)) -> dict:
    """Which measurements count. The measurements stay, and so does the travel time in use until somebody applies the new one."""
    ids = set(body.ids)
    async with _lock:
        found = (await db.execute(select(AwningCycle).where(AwningCycle.awning == key, AwningCycle.id.in_(ids)))).scalars().all()
        if len(found) != len(ids):
            raise _refuse("not_found", "This measurement does not belong to this awning.", 404)
        for c in found:
            c.choice = body.choice
        audit.record(db, "awnings.cycles_chosen", actor_id=user.id, target=f"awning:{key}", detail={"choice": body.choice, "cycles": sorted(map(str, ids))})
        await db.commit()
    await _broadcast()
    return await _calibrations(db, key)


class Apply(BaseModel):
    """The times the person saw. When the measurements changed meanwhile, nothing is saved."""

    extend_seconds: float | None = None
    retract_seconds: float | None = None


@router.post("/{key}/calibrations/apply")
async def apply_cycles(key: Key, body: Apply, request: Request, user: User = Adult, db: AsyncSession = Depends(get_db)) -> dict:
    """Use what the measurements of all sessions say together. For estimating the position only."""
    reg = request.app.state.registry
    _, _, now = await _still(db, reg, key)
    async with _lock:
        runs, prof, found = await cycles_of(db, key), await profiles(db), {}
        for d, seen in ((engine.OPENING, body.extend_seconds), (engine.CLOSING, body.retract_seconds)):
            if seen is None:
                continue
            mine = runs.get((key, d), [])
            c = combined(mine, prof.get((key, d)))
            if c.seconds is None or abs(c.seconds - seen) > 0.005:
                raise _refuse("changed", "The measurements have changed. Look at them again.")
            found[d] = (c, mine)
        if not found:
            raise _refuse("nothing", "Choose at least one direction.", 422)
        await _use_combined(db, key, found, user, now)
        await db.commit()
    return await _changed(db, reg)


class Places(BaseModel):
    front: Place | None = None
    rear: Place | None = None


@router.put("/places")
async def set_places(body: Places, request: Request, user: User = Depends(require_role(Role.admin)), db: AsyncSession = Depends(get_db)) -> dict:
    """Where the awnings are drawn on the floor plan."""
    reg = request.app.state.registry
    s = settings_from(reg)
    new = {k: s.awning(k).model_copy(update={"place": getattr(body, k)}).model_dump() for k in KEYS if getattr(body, k) is not None}
    await reg.update_settings(db, MODULE, new, user.id)
    await _broadcast()
    return await snapshot(db, reg)


manifest = ModuleManifest(
    id=MODULE, name="Awnings", version="0.1.0",
    description="Where the front and rear awning are, estimated from their motors, with a guided calibration, wind and storm warnings, "
                "and a visual check before travel. Monitoring only: RVCC cannot move them.",
    depends_on=("control_center", HA), settings_model=AwningSettings, router=router,
    nav=[NavEntry(id="awnings.page", label="Awnings", path="/awnings", icon="awning")],
    cards=[CardSpec(id="awnings.card", title="Awnings", default_order=12)],
    alert_conditions=alert_conditions,
    jobs=[JobSpec(name="tick", interval_seconds=5, run=tick_job), JobSpec(name="weather", interval_seconds=60, run=weather_job),
          JobSpec(name="housekeeping", interval_seconds=6 * 3600, run=housekeeping_job)],
)
