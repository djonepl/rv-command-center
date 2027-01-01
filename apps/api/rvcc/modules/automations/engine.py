"""The automation engine: watches triggers, checks conditions, runs actions and puts things back afterwards.

* Entity triggers react within seconds: the Home Assistant module calls us back when a watched entity
  changes (its fast watch reads them every few seconds). A trigger fires on the change to "true" (the hatch
  opening), never just because something already was true when RV Central started or the rule was saved.
* Sun and time triggers are checked every few seconds by a job; one missed by more than LATE (RV Central
  was down) is skipped rather than run late.
* An automation fired by an entity trigger stays "running" until that trigger is no longer true (the hatch
  closes), or until "End after" minutes. Then it does its "Afterwards": nothing, put the lights it changed
  back the way they were, or run its own list of actions. Sun, time and alert triggers have an end only
  with "End after".
* Actions run in the background, one automation at a time, and go through the same allow-listed Home
  Assistant calls as everything else. Lights are commanded through the lighting registry, so a Compass
  light still waits for a healthy gateway and a light whose control is set to "nobody" is left alone.
* While the RV is moving (location/motion.py) nothing starts. What is running is stopped: lights and plugs it had
  switched on go off, nothing else is sent. Triggers keep learning, so nothing is caught up on afterwards.
"""

import asyncio
import contextlib
import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.db import db as database

from rvcc.modules.location import motion

from . import sun
from .models import Automation
from .schemas import Action, AutomationIn, AutomationOut, Condition, Trigger

log = logging.getLogger("rvcc.automations")

MODULE = "automations"
LATE = timedelta(minutes=15)  # a sun/time trigger missed by more than this is skipped
FLASH_MAX = timedelta(minutes=30)  # "flash until it ends" stops after this anyway
SEVERITY_RANK = {"info": 0, "warning": 1, "critical": 2}
UNAVAILABLE = ("unavailable", "unknown", "none", "")
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

_locks: dict[int, asyncio.Lock] = {}


def _lock() -> asyncio.Lock:
    """One engine lock per event loop (tests run several loops)."""
    loop = id(asyncio.get_running_loop())
    if loop not in _locks:
        _locks.clear()
        _locks[loop] = asyncio.Lock()
    return _locks[loop]


_running: dict[uuid.UUID, asyncio.Task] = {}  # an automation's actions in progress
_before: dict[uuid.UUID, dict] = {}  # how the lights were before those actions
_bg: set[asyncio.Task] = set()
_sleep = asyncio.sleep  # replaced in tests


def now_utc() -> datetime:
    return datetime.now(UTC)


# ---- conversions ---------------------------------------------------------------------------------
def parse(a: Automation) -> AutomationIn:
    return AutomationIn(name=a.name, enabled=a.enabled, triggers=a.triggers, conditions=a.conditions,
                        actions=a.actions, end=a.end, end_actions=a.end_actions, end_after_minutes=a.end_after_minutes,
                        cooldown_seconds=a.cooldown_seconds)


def to_out(a: Automation) -> AutomationOut:
    rt = a.runtime or {}
    ends = rt.get("ends_at")
    return AutomationOut(**parse(a).model_dump(), id=a.id, position=a.position, active=a.active_since is not None,
                         active_since=a.active_since, ends_at=datetime.fromisoformat(ends) if ends else None,
                         last_fired_at=a.last_fired_at, last_ended_at=a.last_ended_at, last_result=a.last_result)


def apply(a: Automation, body: AutomationIn) -> None:
    a.name, a.enabled, a.end, a.end_after_minutes, a.cooldown_seconds = (
        body.name, body.enabled, body.end, body.end_after_minutes, body.cooldown_seconds)
    a.triggers = [t.model_dump(mode="json") for t in body.triggers]
    a.conditions = [c.model_dump(mode="json") for c in body.conditions]
    a.actions = [x.model_dump(mode="json") for x in body.actions]
    a.end_actions = [x.model_dump(mode="json") for x in body.end_actions]
    rt = dict(a.runtime or {})
    rt.pop("triggers", None)  # re-arm: entity triggers learn their current state again
    a.runtime = rt
    a.last_checked_at = None


def entity_ids(body: AutomationIn) -> set[str]:
    return ({t.entity_id for t in body.triggers if t.type == "entity"}
            | {c.entity_id for c in body.conditions if c.type == "entity"})


# ---- context -------------------------------------------------------------------------------------
@dataclass
class Ctx:
    now: datetime
    lat: float | None = None
    lon: float | None = None
    tz: ZoneInfo = field(default_factory=lambda: ZoneInfo("UTC"))
    states: dict = field(default_factory=dict)  # entity id -> HAEntity

    @property
    def has_position(self) -> bool:
        return self.lat is not None and self.lon is not None

    def local(self) -> datetime:
        return self.now.astimezone(self.tz)


async def position(session: AsyncSession, registry) -> tuple[float | None, float | None, str | None]:
    """The RV's last known position and time zone (any age: a parked RV doesn't move)."""
    from rvcc.modules.control_center import telemetry

    row = (await telemetry.latest(session, ["location.fix"])).get("location.fix")
    v = row.value if row is not None else None
    lat = lon = tz = None
    if isinstance(v, dict):
        lat, lon, tz = v.get("latitude"), v.get("longitude"), v.get("timezone")
    if registry is not None and (lat is None or lon is None):
        s = registry.settings_for("location") or {}
        lat, lon = s.get("manual_latitude"), s.get("manual_longitude")
    if not tz and registry is not None:
        tz = (registry.settings_for("location") or {}).get("timezone")
    ok = isinstance(lat, (int, float)) and isinstance(lon, (int, float))
    return (float(lat) if ok else None), (float(lon) if ok else None), tz


async def context(session: AsyncSession, registry, ids: set[str], now: datetime) -> Ctx:
    from rvcc.modules.homeassistant import cache as ha_cache

    lat, lon, tzname = await position(session, registry)
    try:
        tz = ZoneInfo(tzname or "America/Chicago")
    except Exception:  # noqa: BLE001
        tz = ZoneInfo("America/Chicago")
    ha_on = registry is None or registry.is_enabled("homeassistant")
    states = await ha_cache.get_states(session, sorted(ids)) if ha_on and ids else {}
    return Ctx(now, lat, lon, tz, states)


# ---- pure checks ---------------------------------------------------------------------------------
def _num(s) -> float | None:
    try:
        v = float(str(s))
    except (TypeError, ValueError):
        return None
    return v if v == v else None


def matches(operator: str, value: str, state: str | None, found: bool = True) -> bool:
    """Does an entity state meet a condition? Unavailable states only match 'unavailable'."""
    st = (state or "").strip()
    unavailable = not found or st.lower() in UNAVAILABLE
    if operator == "unavailable":
        return unavailable
    if unavailable:
        return False
    if operator in ("above", "below"):
        v, t = _num(st), _num(value)
        if v is None or t is None:
            return False
        return v > t if operator == "above" else v < t
    same = st.lower() == value.strip().lower()
    return same if operator == "equals" else not same


def entity_hit(ctx: Ctx, entity_id: str, operator: str, value: str) -> bool | None:
    """None = not read yet (Home Assistant off or the entity never seen): nothing to judge."""
    row = ctx.states.get(entity_id)
    if row is None:
        return None
    return matches(operator, value, row.state, bool(row.present))


def _hhmm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def in_window(local: datetime, start: str, end: str, days: list[int]) -> bool:
    """Between two local times (end not included); a window that crosses midnight counts from its start day."""
    t, a, b = local.time().replace(second=0, microsecond=0), _hhmm(start), _hhmm(end)
    if a == b:
        inside, start_day = True, local.weekday()
    elif a < b:
        inside, start_day = a <= t < b, local.weekday()
    else:
        inside = t >= a or t < b
        start_day = local.weekday() if t >= a else (local.weekday() - 1) % 7
    return inside and (not days or start_day in days)


def condition_ok(c: Condition, ctx: Ctx) -> tuple[bool, str]:
    """(passes, why not)."""
    if c.type in ("dark", "light"):
        if not ctx.has_position:
            return False, "no GPS position to work out sunset and sunrise"
        dark = sun.is_dark(ctx.now, ctx.lat, ctx.lon, c.sunset_offset_minutes, c.sunrise_offset_minutes)
        if c.type == "dark":
            return dark, "it isn't dark yet" if not dark else ""
        return not dark, "it's dark" if dark else ""
    if c.type == "time":
        ok = in_window(ctx.local(), c.start, c.end, c.days)
        return ok, "" if ok else f"outside {c.start}–{c.end}"
    hit = entity_hit(ctx, c.entity_id, c.operator, c.value)
    if hit is None:
        return False, f"{c.entity_id} has not been read from Home Assistant"
    return hit, "" if hit else f"{c.entity_id} is {(ctx.states[c.entity_id].state or 'unavailable')}"


def conditions_ok(conds: list[Condition], ctx: Ctx) -> tuple[bool, str]:
    for c in conds:
        ok, why = condition_ok(c, ctx)
        if not ok:
            return False, why
    return True, ""


def scheduled(t: Trigger, ctx: Ctx) -> list[datetime]:
    """When a sun or time trigger is due, around now (UTC times)."""
    if t.type == "sun":
        if not ctx.has_position:
            return []
        evs = sun.events(ctx.now, ctx.lat, ctx.lon, t.offset_minutes, t.offset_minutes)
        out = [at for at, kind in evs if kind == t.event]
    elif t.type == "time":
        local_day = ctx.local().date()
        out = []
        for k in (-1, 0, 1):
            d: date = local_day + timedelta(days=k)
            at = datetime.combine(d, _hhmm(t.at), ctx.tz).astimezone(UTC)
            out.append(at)
    else:
        return []
    if t.days:
        out = [at for at in out if at.astimezone(ctx.tz).weekday() in t.days]
    return out


def due(t: Trigger, ctx: Ctx, since: datetime | None) -> datetime | None:
    """The time a sun/time trigger came due since the last check (not if missed by more than LATE)."""
    if since is None:
        return None
    hits = [at for at in scheduled(t, ctx) if since < at <= ctx.now and ctx.now - at <= LATE]
    return hits[-1] if hits else None


OPENING = ("door", "window", "opening", "garage_door")


def _went_back(t: Trigger, ctx: "Ctx") -> str:
    row = ctx.states.get(t.entity_id)
    name = (row.friendly_name if row is not None else None) or t.entity_id
    if row is not None and row.device_class in OPENING and t.value.lower() == "on":
        return f"{name} closed"
    if row is not None and row.device_class == "moisture" and t.value.lower() == "on":
        return f"{name} is dry"
    return f"{name} went back"


def describe_trigger(t: Trigger, ctx: "Ctx | None" = None) -> str:
    row = ctx.states.get(t.entity_id) if ctx is not None and t.type == "entity" else None
    if row is not None and t.operator == "equals" and t.value.lower() in ("on", "off"):
        name = row.friendly_name or t.entity_id
        on = t.value.lower() == "on"
        if row.device_class in OPENING:
            return f"{name} {'opens' if on else 'closes'}" + (f" for {t.for_seconds} s" if t.for_seconds else "")
        if row.device_class == "moisture":
            return f"{name} {'detects water' if on else 'is dry'}"
        return f"{name} turns {'on' if on else 'off'}" + (f" for {t.for_seconds} s" if t.for_seconds else "")
    if t.type == "entity":
        words = {"above": "goes above", "below": "goes below", "equals": "becomes", "not_equals": "is no longer",
                 "unavailable": "becomes unavailable"}[t.operator]
        rest = "" if t.operator == "unavailable" else f" {t.value}"
        name = (row.friendly_name if row is not None else None) or t.entity_id
        return f"{name} {words}{rest}" + (f" for {t.for_seconds} s" if t.for_seconds else "")
    if t.type == "sun":
        off = "" if not t.offset_minutes else f" {abs(t.offset_minutes)} min {'after' if t.offset_minutes > 0 else 'before'}"
        return f"{off.strip() + ' ' if off else ''}{t.event}".strip()
    if t.type == "time":
        return f"at {t.at}" + (f" on {', '.join(WEEKDAYS[d] for d in t.days)}" if t.days else "")
    return f"a {t.severity} or worse alert is raised" + (f" by {', '.join(t.modules)}" if t.modules else "")


# ---- engine --------------------------------------------------------------------------------------
def _spawn(coro) -> asyncio.Task:
    task = asyncio.get_running_loop().create_task(coro)
    _bg.add(task)
    task.add_done_callback(_bg.discard)
    return task


async def wait_idle() -> None:
    """Tests: wait until every background action is done."""
    while _bg:
        await asyncio.gather(*list(_bg), return_exceptions=True)


async def _enabled(session: AsyncSession) -> list[Automation]:
    return list((await session.execute(select(Automation).where(Automation.enabled.is_(True))
                                       .order_by(Automation.position, Automation.created_at))).scalars())


async def evaluate(session: AsyncSession, registry, now: datetime | None = None, changed: set[str] | None = None) -> None:
    """Check every enabled automation's triggers (only those watching `changed` entities, when given)."""
    now = now or now_utc()
    async with _lock():
        paused = await motion.hold(session, registry, now)
        if paused is not None:
            await _halt_all(session, registry, now)
        rows = await _enabled(session)
        parsed = []
        for a in rows:
            try:
                parsed.append((a, parse(a)))
            except ValueError:
                log.warning("automation %s has invalid stored settings", a.id)
        if changed is not None:
            parsed = [(a, b) for a, b in parsed if entity_ids(b) & changed]
        if not parsed:
            return
        ids: set[str] = set().union(*(entity_ids(b) for _, b in parsed))
        ctx = await context(session, registry, ids, now)
        dirty = False
        for a, body in parsed:
            dirty |= await _check(session, registry, a, body, ctx, timed=changed is None, paused=paused is not None)
        if dirty:
            await session.commit()


async def _check(session: AsyncSession, registry, a: Automation, body: AutomationIn, ctx: Ctx, *, timed: bool,
                 paused: bool = False) -> bool:
    rt = {k: (dict(v) if isinstance(v, dict) else v) for k, v in (a.runtime or {}).items()}
    states = {k: dict(v) for k, v in (rt.get("triggers") or {}).items()}
    before = (repr(rt), a.active_since, a.last_checked_at)
    fire: int | None = None
    for i, t in enumerate(body.triggers):
        k = str(i)
        if t.type == "entity":
            hit = entity_hit(ctx, t.entity_id, t.operator, t.value)
            if hit is None:
                continue
            st = states.get(k)
            if st is None:  # first look: learn the state, never fire on it
                states[k] = {"on": hit, "since": ctx.now.isoformat() if hit else None, "fired": True}
                continue
            if hit and not st["on"]:
                st.update(on=True, since=ctx.now.isoformat(), fired=False)
            elif not hit and st["on"]:
                st.update(on=False, since=None, fired=False)
                if a.active_since is not None and rt.get("fired_by") == k:
                    rt["triggers"] = states
                    a.runtime = rt
                    await end(session, registry, a, ctx.now, _went_back(t, ctx))
                    rt = {k2: (dict(v) if isinstance(v, dict) else v) for k2, v in (a.runtime or {}).items()}
            if paused and st["on"]:
                st["fired"] = True  # seen, but not acted on: not now and not after the drive
            if st["on"] and not st["fired"] and ctx.now - datetime.fromisoformat(st["since"]) >= timedelta(seconds=t.for_seconds):
                st["fired"] = True
                fire = i if fire is None else fire
        elif timed and t.type in ("sun", "time"):
            if not paused and due(t, ctx, a.last_checked_at) is not None:
                fire = i if fire is None else fire
    if timed:
        a.last_checked_at = ctx.now
    rt["triggers"] = states
    a.runtime = rt
    if timed and a.active_since is not None and rt.get("ends_at") and ctx.now >= datetime.fromisoformat(rt["ends_at"]):
        await end(session, registry, a, ctx.now, f"after {body.end_after_minutes} min")
    if fire is not None:
        await start(session, registry, a, body, ctx, str(fire), f"When {describe_trigger(body.triggers[fire], ctx)}")
    return (repr(a.runtime), a.active_since, a.last_checked_at) != before or a in session.dirty


async def on_alert(session: AsyncSession, registry, alert: dict, now: datetime | None = None) -> None:
    """An alert was raised: fire automations with a matching alert trigger."""
    now = now or now_utc()
    async with _lock():
        hits = []
        for a in await _enabled(session):
            try:
                body = parse(a)
            except ValueError:
                continue
            for i, t in enumerate(body.triggers):
                if t.type != "alert":
                    continue
                if SEVERITY_RANK.get(alert.get("severity") or "info", 0) < SEVERITY_RANK[t.severity]:
                    continue
                if t.modules and alert.get("module") not in t.modules:
                    continue
                hits.append((a, body, i))
                break
        if not hits:
            return
        if await motion.hold(session, registry, now) is not None:
            return
        ctx = await context(session, registry, set().union(*(entity_ids(b) for _, b, _ in hits)), now)
        for a, body, i in hits:
            await start(session, registry, a, body, ctx, str(i), f"Alert: {alert.get('title', '')}",
                        info={"title": alert.get("title", ""), "severity": alert.get("severity", "")})
        await session.commit()


async def start(session: AsyncSession, registry, a: Automation, body: AutomationIn, ctx: Ctx, fired_by: str,
                why: str, *, manual: bool = False, info: dict | None = None) -> str:
    """Fire one automation (conditions checked unless manual). Returns a short result."""
    from rvcc.modules import compass

    if a.active_since is not None:
        return "Already running."
    if not manual and a.last_fired_at and body.cooldown_seconds and \
            ctx.now - a.last_fired_at < timedelta(seconds=body.cooldown_seconds):
        return "Waiting for the cool-down."
    if not manual:
        ok, why_not = conditions_ok(body.conditions, ctx)
        if not ok:
            a.last_result = f"{why} at {ctx.local():%H:%M}, but {why_not}: not run."
            return a.last_result
    rt = dict(a.runtime or {})
    trig = body.triggers[int(fired_by)] if fired_by.isdigit() else None
    # Running until an end only when there is something to do at the end (or a flash that lasts until then).
    needs_end = body.end != "nothing" or any(x.type == "flash" and x.until_end for x in body.actions)
    has_end = needs_end and (body.end_after_minutes is not None
                             or (trig is not None and trig.type == "entity" and not manual)
                             or (manual and body.has_end()))
    # Remember how the lights looked before we change them (put back afterwards, or after a flash).
    lights, switches = targets(registry, body.actions)
    saved: dict = {"lights": {}, "switches": {}}
    if lights and (registry is None or registry.is_enabled("compass")):
        try:
            saved["lights"] = await compass.light_states(session, registry, sorted(lights))
        except Exception:  # noqa: BLE001
            log.exception("could not read the lights before automation %s", a.id)
    for eid in sorted(switches):
        row = ctx.states.get(eid)
        if row is None:
            from rvcc.modules.homeassistant import cache as ha_cache

            row = (await ha_cache.get_states(session, [eid])).get(eid)
        if row is not None and row.present and (row.state or "").lower() in ("on", "off"):
            saved["switches"][eid] = row.state.lower()
    a.last_fired_at = ctx.now
    a.last_result = f"{why} at {ctx.local():%H:%M}: running…" if has_end else f"{why} at {ctx.local():%H:%M}."
    if has_end:
        a.active_since = ctx.now
        rt.update(fired_by=fired_by, saved=saved, why=why)
        if body.end_after_minutes:
            rt["ends_at"] = (ctx.now + timedelta(minutes=body.end_after_minutes)).isoformat()
        else:
            rt.pop("ends_at", None)
    a.runtime = rt
    await session.commit()
    info = {"automation": a.name, "trigger": why, "asked": manual, **(info or {})}
    _before[a.id] = saved
    _running[a.id] = _spawn(_run_list(registry, a.id, body.actions, info, saved, activation=a.last_fired_at))
    return a.last_result


async def end(session: AsyncSession, registry, a: Automation, now: datetime, why: str) -> None:
    """Finish a running automation and do its 'Afterwards'."""
    if a.active_since is None:
        return
    body = parse(a)
    rt = dict(a.runtime or {})
    saved = rt.pop("saved", None) or {}
    for k in ("fired_by", "ends_at", "why"):
        rt.pop(k, None)
    a.runtime = rt
    a.active_since = None
    a.last_ended_at = now
    a.last_result = f"Ended ({why})."
    await session.commit()
    _spawn(_finish(registry, a.id, body, saved, why))


async def _halt_all(session: AsyncSession, registry, now: datetime) -> None:
    """The RV started moving: stop everything in progress. Only switches off what was switched on; no Afterwards."""
    busy = [aid for aid, task in _running.items() if not task.done()]
    rows = (await session.execute(select(Automation).where(
        or_(Automation.active_since.is_not(None), Automation.id.in_(busy))))).scalars().all()
    for a in rows:
        rt = dict(a.runtime or {})
        saved = rt.pop("saved", None) or _before.get(a.id) or {}
        for k in ("fired_by", "ends_at", "why"):
            rt.pop(k, None)
        a.runtime, a.active_since, a.last_ended_at = rt, None, now
        a.last_result = "Stopped (the RV is moving)."
        await session.commit()
        _spawn(_halt(registry, a.id, saved))


async def _cancel(aid: uuid.UUID) -> None:
    _before.pop(aid, None)
    task = _running.pop(aid, None)
    if task is not None and not task.done():
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task


async def _halt(registry, aid: uuid.UUID, saved: dict) -> None:
    await _cancel(aid)
    were_off = {"lights": {k: st for k, st in (saved.get("lights") or {}).items() if st.get("is_on") is False},
                "switches": {k: v for k, v in (saved.get("switches") or {}).items() if v == "off"}}
    if were_off["lights"] or were_off["switches"]:
        await _restore(registry, aid, were_off, "the RV is moving")


def targets(registry, actions: list[Action]) -> tuple[set[str], set[str]]:
    """Registry lights and switch entities these actions change."""
    lights: set[str] = set()
    switches: set[str] = set()
    scenes = {}
    if any(x.type == "scene" for x in actions) and registry is not None:
        from rvcc.modules import compass

        scenes = {sc.key: sc for sc in compass.settings_from(registry).scenes}
    for x in actions:
        if x.type in ("light", "flash"):
            lights.add(x.device)
        elif x.type == "scene" and x.scene in scenes:
            lights.update(sa.device for sa in scenes[x.scene].actions)
        elif x.type == "switch":
            switches.add(x.entity_id)
    return lights, switches


async def _finish(registry, aid: uuid.UUID, body: AutomationIn, saved: dict, why: str) -> None:
    await _cancel(aid)
    if body.end == "restore":
        await _restore(registry, aid, saved, why)
    elif body.end == "actions":
        await _run_list(registry, aid, body.end_actions, {"trigger": why}, saved, ending=why)


# ---- actions -------------------------------------------------------------------------------------
async def _store_result(aid: uuid.UUID, text: str, activation: datetime | None = None) -> None:
    async with database.session() as session:
        a = await session.get(Automation, aid)
        if a is None:
            return
        if activation is not None and a.last_fired_at != activation:
            return  # a newer run owns the result
        a.last_result = text[:1000]
        await session.commit()


async def _run_list(registry, aid: uuid.UUID, actions: list[Action], info: dict, saved: dict, *,
                    activation: datetime | None = None, ending: str | None = None) -> str:
    errors: list[str] = []
    done = 0
    started = now_utc()
    try:
        async with database.session() as session:
            for x in actions:
                try:
                    await run_action(session, registry, x, info, saved, started)
                    done += 1
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # one failed action must not stop the others
                    log.warning("automation %s action %s failed: %s", aid, x.type, exc)
                    errors.append(f"{label(x)}: {str(exc)[:160]}")
    except asyncio.CancelledError:
        return "Stopped."
    head = f"Ended ({ending}): " if ending else ""
    result = head + (("Failed: " + "; ".join(errors)) if errors else f"ran {done} action{'s' if done != 1 else ''}.")
    if not ending:
        result = result[0].upper() + result[1:]
        prefix = info.get("trigger")
        result = f"{prefix}: {result}" if prefix else result
    await _store_result(aid, result, activation)
    return result


def label(x: Action) -> str:
    return {"light": f"light {x.device}", "flash": f"flash {x.device}", "scene": f"scene {x.scene}",
            "switch": x.entity_id, "script": x.entity_id, "announce": "say", "delay": "wait"}[x.type]


async def _light(session: AsyncSession, registry, key: str, *, on: bool, brightness_pct: int | None = None,
                 hs_color=None, color_temp_kelvin: int | None = None) -> None:
    from rvcc.modules import compass

    cmd = compass.Command(action="on" if on else "off", brightness_pct=brightness_pct if on else None,
                          hs_color=tuple(hs_color) if (on and hs_color) else None,
                          color_temp_kelvin=color_temp_kelvin if on and not hs_color else None)
    await compass.automation_command(session, registry, key, cmd, actor="automation")


async def _put_back(session: AsyncSession, registry, key: str, st: dict) -> None:
    if st.get("is_on") is True:
        await _light(session, registry, key, on=True, brightness_pct=st.get("brightness_pct"),
                     hs_color=st.get("hs_color"), color_temp_kelvin=st.get("color_temp_kelvin"))
    elif st.get("is_on") is False:
        await _light(session, registry, key, on=False)


async def run_action(session: AsyncSession, registry, x: Action, info: dict, saved: dict, started: datetime) -> None:
    from rvcc.modules import compass
    from rvcc.modules import homeassistant as ha

    if x.type == "delay":
        await _sleep(x.delay_seconds)
    elif x.type == "light":
        await _light(session, registry, x.device, on=x.on, brightness_pct=x.brightness_pct, hs_color=x.hs_color,
                     color_temp_kelvin=x.color_temp_kelvin)
    elif x.type == "scene":
        if registry is not None and not compass.settings_from(registry).submodule_on("lighting"):
            raise RuntimeError("lighting is turned off")
        try:
            res = await compass.run_scene(session, registry, x.scene, "admin", None, actor="automation")
        except Exception as exc:  # HTTPException for an unknown scene
            detail = getattr(exc, "detail", None)
            raise RuntimeError(detail.get("message") if isinstance(detail, dict) else str(exc)) from None
        if res["errors"]:
            raise RuntimeError("; ".join(res["errors"]))
        if res["skipped"] and not res["sent"]:
            raise RuntimeError("; ".join(f"{s['name']}: {s['reason']}" for s in res["skipped"]))
    elif x.type == "switch":
        domain = x.entity_id.split(".", 1)[0]
        await ha.call_service(session, registry, domain, "turn_on" if x.on else "turn_off", {"entity_id": x.entity_id})
    elif x.type == "script":
        await ha.call_service(session, registry, "script", "turn_on", {"entity_id": x.entity_id, "variables": {
            "automation": info.get("automation", ""), "trigger": info.get("trigger", ""),
            "title": info.get("title", ""), "severity": info.get("severity", "")}})
    elif x.type == "announce":
        await _announce(session, registry, x, info)
    elif x.type == "flash":
        await _flash(session, registry, x, saved, started)


async def _flash(session: AsyncSession, registry, x: Action, saved: dict, started: datetime) -> None:
    from rvcc.modules import compass

    pre = (saved.get("lights") or {}).get(x.device)
    if pre is None:
        pre = (await compass.light_states(session, registry, [x.device])).get(x.device) or {}
    colored = x.hs_color is not None
    was_on = pre.get("is_on") is True and not colored
    try:
        n = 0
        while (x.until_end and now_utc() - started < FLASH_MAX) or (not x.until_end and n < x.times):
            n += 1
            if colored:
                await _light(session, registry, x.device, on=True, brightness_pct=x.brightness_pct or 100, hs_color=x.hs_color)
            elif was_on:
                await _light(session, registry, x.device, on=False)
            else:
                await _light(session, registry, x.device, on=True, brightness_pct=x.brightness_pct)
            await _sleep(x.seconds)
            if was_on:
                await _light(session, registry, x.device, on=True, brightness_pct=pre.get("brightness_pct"),
                             hs_color=pre.get("hs_color"), color_temp_kelvin=pre.get("color_temp_kelvin"))
            else:
                await _light(session, registry, x.device, on=False)
            await _sleep(x.seconds)
    finally:
        # Back the way it was before the flash (a colored flash on a light that was on).
        if colored and pre.get("is_on") is True:
            with contextlib.suppress(Exception):
                await _put_back(session, registry, x.device, pre)


async def _announce(session: AsyncSession, registry, x: Action, info: dict) -> None:
    from rvcc.modules import announcements as ann
    from rvcc.modules.announcements import logic as ann_logic

    if registry is not None and not registry.is_enabled("announcements"):
        raise RuntimeError("the Announcements module is turned off")
    known = {d.key for d in ann.settings_from(registry).destinations} if registry is not None else set()
    missing = [d for d in x.destinations if known and d not in known]
    if missing:
        raise RuntimeError(f"unknown speaker {', '.join(missing)}")
    text = ann_logic.render(x.message, {"title": info.get("title", ""), "detail": info.get("trigger", ""),
                                        "severity": info.get("severity", ""), "module": MODULE, "entity": ""})
    queued = await ann.queue_text(session, text, x.destinations or None, kind="manual", severity=info.get("severity") or "info",
                                  authored=True, asked=bool(info.get("asked")))
    if not queued:
        raise RuntimeError("nothing queued (no speaker turned on)")


async def _restore(registry, aid: uuid.UUID, saved: dict, why: str) -> None:
    from rvcc.modules import homeassistant as ha

    errors, n = [], 0
    async with database.session() as session:
        for key, st in (saved.get("lights") or {}).items():
            if st.get("is_on") is None:
                continue
            try:
                await _put_back(session, registry, key, st)
                n += 1
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{st.get('name') or key}: {str(exc)[:160]}")
        for eid, state in (saved.get("switches") or {}).items():
            try:
                await ha.call_service(session, registry, eid.split(".", 1)[0], "turn_on" if state == "on" else "turn_off",
                                      {"entity_id": eid})
                n += 1
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{eid}: {str(exc)[:160]}")
    text = f"Ended ({why}): " + (("put back failed: " + "; ".join(errors)) if errors
                                  else f"put {n} light{'s' if n != 1 else ''} back as they were.")
    await _store_result(aid, text)


# ---- manual run / stop ---------------------------------------------------------------------------
async def run_now(session: AsyncSession, registry, a: Automation) -> str:
    async with _lock():
        paused = await motion.hold(session, registry, now_utc())
        if paused is not None:
            return f"Not run: {paused.reason}."
        body = parse(a)
        ctx = await context(session, registry, entity_ids(body), now_utc())
        return await start(session, registry, a, body, ctx, "manual", "Run by hand", manual=True)


async def stop(session: AsyncSession, registry, a: Automation) -> None:
    async with _lock():
        await end(session, registry, a, now_utc(), "stopped by hand")
