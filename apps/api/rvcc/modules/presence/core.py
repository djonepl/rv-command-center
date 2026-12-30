"""The household's state: looking, deciding, overriding, and keeping the speakers quiet while nobody can hear them."""

import logging
import uuid
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core.events import Event
from rvcc.core.models import ModuleState, User
from rvcc.core.realtime import hub
from rvcc.modules import announcements as ann
from rvcc.modules.homeassistant import cache as ha_cache

from . import detect, sources
from .detect import AWAY, HOME, UNKNOWN, UNSET
from .models import PresenceDevice, PresenceEvent, PresencePerson, PresenceState
from .settings import PresenceSettings, settings_from

log = logging.getLogger("rvcc.presence")

MODULE = "presence"
STALE = timedelta(minutes=5)  # an older evaluation says nothing about now
LABEL = {HOME: "Someone is home", AWAY: "Everyone is away", UNKNOWN: "Not sure who is home", UNSET: "Not set up"}


def parse(v) -> datetime | None:
    return datetime.fromisoformat(v) if v else None


async def changed() -> None:
    try:
        await hub.broadcast(Event(id=uuid.uuid4(), type="presence.updated", payload={}, created_at=ha_cache.now()))
    except Exception:  # noqa: BLE001
        log.debug("broadcast failed", exc_info=True)


async def locked(session: AsyncSession) -> PresenceState:
    await session.execute(insert(PresenceState).values(id=1, state=UNSET, data={}).on_conflict_do_nothing())
    return (await session.execute(select(PresenceState).where(PresenceState.id == 1).with_for_update()
                                  .execution_options(populate_existing=True))).scalar_one()


async def household(session: AsyncSession) -> tuple[list[PresencePerson], dict[uuid.UUID, list[PresenceDevice]]]:
    fresh = {"populate_existing": True}
    people = list((await session.execute(select(PresencePerson).order_by(PresencePerson.position, PresencePerson.created_at)
                                         .execution_options(**fresh))).scalars())
    by: dict = {p.id: [] for p in people}
    for d in (await session.execute(select(PresenceDevice).order_by(PresenceDevice.position, PresenceDevice.name)
                                    .execution_options(**fresh))).scalars():
        by[d.person_id].append(d)
    return people, by


def note(session: AsyncSession, kind: str, text: str, now: datetime, person: uuid.UUID | None = None, **detail) -> None:
    session.add(PresenceEvent(at=now, kind=kind, text=text, person_id=person, detail=detail))


def override_of(data: dict, now: datetime) -> dict | None:
    o = data.get("override")
    return o if o and (o.get("until") is None or parse(o["until"]) > now) else None


def last_seen(devices: list[PresenceDevice]) -> datetime | None:
    return max((d.last_seen_at for d in devices if d.last_seen_at), default=None)


async def evaluate(session: AsyncSession, registry, now: datetime | None = None) -> PresenceState:
    """One look at everything. Commits."""
    now = now or ha_cache.now()
    s = settings_from(registry)
    n = await sources.read(session, registry, now)
    row = await locked(session)
    data = dict(row.data)
    gap = row.evaluated_at is None or now - row.evaluated_at > max(timedelta(minutes=3), timedelta(seconds=4 * s.evaluate_seconds))
    h = detect.Health({k: parse(v) for k, v in (data.get("ok") or {}).items()}, {k: parse(v) for k, v in (data.get("bad") or {}).items()})
    h.update(n.working(), now, gap)
    data["ok"], data["bad"] = {k: v.isoformat() for k, v in h.ok.items()}, {k: v.isoformat() for k, v in h.bad.items()}
    timing = detect.Timing(timedelta(minutes=s.grace_minutes), timedelta(minutes=s.router_grace_minutes), timedelta(seconds=s.arrival_seconds))

    people, by = await household(session)
    followed = [d for p in people if p.mode != "off" for d in by[p.id] if d.counts]
    fresh = sources.new_addresses(n, followed, now)
    states: dict = {}
    for p in people:
        was = detect.person_state(by[p.id])
        for d in by[p.id]:
            if p.mode == "off":
                continue
            mac = fresh.get(d.id)
            if mac and d.new_mac != mac:
                d.new_mac = mac
            elif d.new_mac in d.macs:
                d.new_mac = None
            name = next((x for m in d.macs for x in n.names(m) if sources.telling(x)), None)
            if name and d.hostname != name[:80]:
                d.hostname = name[:80]
            detect.step(d, n.everything([*d.macs, *([mac] if mac else [])], d.tracker, now), h, timing, now)
        states[p.id] = here = detect.person_state(by[p.id])
        if p.mode != "off" and here != was and row.evaluated_at is not None:
            if here == HOME and any(d.departed_at for d in by[p.id]):
                note(session, "arrived", f"{p.name} came home.", now, p.id)
            elif here == AWAY:
                note(session, "left", f"{p.name} left.", now, p.id, at=last_seen(by[p.id]).isoformat())
    raw = detect.household([(p.mode, states[p.id]) for p in people])
    data["raw"] = raw

    if data.get("override") and not override_of(data, now):
        data.pop("override")
        note(session, "override", "The manual choice ended.", now)
    o = override_of(data, now)
    state = o["state"] if o else raw
    if not o and raw in (HOME, AWAY):
        _settle(session, s, data, raw, people, by, states, now)
    if raw == UNSET:
        for k in ("settled", "left_at", "assess", "welcome"):
            data.pop(k, None)
    moved = row.state != state
    if moved:
        if row.evaluated_at is not None and not (o or state == UNSET):
            note(session, state, LABEL[state] + ".", now)
        row.state, row.since = state, now
    row.data, row.evaluated_at = data, now
    await session.commit()
    if moved or session.info.pop("presence_moved", False):
        await changed()
    return row


def _settle(session, s: PresenceSettings, data: dict, raw: str, people, by, states, now: datetime) -> None:
    """Sure of Home or Away. A change since the last time we were sure is a departure or an arrival, whatever was unclear between."""
    before = data.get("settled")
    data["settled"] = raw
    if before is None or before == raw:
        return
    session.info["presence_moved"] = True
    if raw == AWAY:
        gone = max((x for p in people if p.mode != "off" for x in [last_seen([d for d in by[p.id] if d.counts])] if x), default=now)
        data["left_at"], data["assess"] = gone.isoformat(), now.isoformat()
        data.pop("welcome", None)
    else:
        left = parse(data.pop("left_at", None))
        data.pop("assess", None)
        came = min((d.arrived_at for p in people if p.mode != "off" and states[p.id] == HOME for d in by[p.id] if d.counts and d.state == HOME
                    and d.arrived_at), default=now)
        if left and s.welcome and came - left >= timedelta(minutes=s.welcome_min_minutes):
            data["welcome"] = {"at": (now + timedelta(seconds=s.welcome_wait_seconds)).isoformat(), "left": left.isoformat(), "back": came.isoformat()}


async def set_override(session: AsyncSession, registry, state: str | None, minutes: int | None, user: User, now: datetime | None = None) -> None:
    """Say how it is until later; None goes back to what the phones say. Commits."""
    now = now or ha_cache.now()
    s = settings_from(registry)
    row = await locked(session)
    data = dict(row.data)
    if state is None:
        if data.pop("override", None):
            note(session, "override", f"{user.display_name} went back to automatic.", now)
        new = data.get("raw", UNSET)
    else:
        until = now + (timedelta(minutes=minutes) if minutes else timedelta(hours=s.override_hours))
        data["override"] = {"state": state, "until": until.isoformat(), "by": user.display_name, "at": now.isoformat()}
        note(session, "override", f"{user.display_name} set {'Home' if state == HOME else 'Away'} by hand.", now, until=until.isoformat())
        new = state
    if row.state != new:
        row.state, row.since = new, now
    row.data = data
    await session.commit()
    await changed()


# ---- the speakers ----------------------------------------------------------------------------------------------------
async def current(session: AsyncSession, now: datetime) -> tuple[str, PresenceSettings] | None:
    """The state that counts right now, straight from the database, or None when presence has no say."""
    m = await session.get(ModuleState, MODULE)
    if m is None or not m.enabled:
        return None
    row = await session.get(PresenceState, 1, populate_existing=True)
    if row is None:
        return None
    s = PresenceSettings.model_validate(m.settings or {})
    o = override_of(row.data, now)
    if o:
        return o["state"], s
    raw = row.data.get("raw", UNSET)
    if raw != UNSET and (row.evaluated_at is None or now - row.evaluated_at > STALE):
        raw = UNKNOWN
    return raw, s


async def gate(session: AsyncSession, severity: str, event_id: str | None, now: datetime) -> ann.Held | None:
    """Announcements ask this about everything except critical alerts and what a person asked for."""
    got = await current(session, now)
    if got is None or not got[1].routing or got[0] in (HOME, UNSET):
        return None
    why = "Nobody is home." if got[0] == AWAY else "It is not certain that somebody is home."
    return ann.Held(f"{why} Only critical alerts are spoken.", tell_phones=got[1].away_info)


# ---- what screens show -----------------------------------------------------------------------------------------------
def sees(p: PresencePerson, user: User) -> bool:
    """Private means private on every screen, also on a wall display that an admin signed in. Settings > Presence shows admins the phones."""
    return not p.private or p.user_id == user.id


def person_out(p: PresencePerson, devices: list[PresenceDevice], user: User) -> dict:
    if not sees(p, user):
        return {"id": str(p.id), "name": p.name, "mode": p.mode, "private": True, "hidden": True}
    count = [d for d in devices if d.counts]
    state = detect.person_state(devices)
    best = max((d for d in count if d.last_seen_at), key=lambda d: d.last_seen_at, default=None)
    here = [d for d in count if d.state == HOME]
    return {"id": str(p.id), "name": p.name, "mode": p.mode, "private": p.private, "hidden": False, "mine": p.user_id == user.id, "state": state,
            "arrived_at": max((d.arrived_at for d in (here or count) if d.arrived_at), default=None),
            "departed_at": max((d.departed_at for d in count if d.departed_at), default=None),
            "last_seen_at": best.last_seen_at if best else None, "source": detect.SOURCES.get(best.last_source or "") if best else None}


def health_out(row: PresenceState | None, n: sources.Network) -> dict:
    working = n.working()
    ok = any(working.values())
    if ok:
        text = "Working" if working["unifi"] else "Only the router can tell"
    else:
        text = "Neither the access points nor the router report right now"
    return {"ok": ok, "text": text, "sources": [
        {"id": "unifi", "name": "Wi-Fi access points", "working": working["unifi"], "at": n.unifi_at},
        {"id": "router", "name": "Router", "working": working["router"], "at": n.router_at},
        {"id": "ha", "name": "Home Assistant", "working": n.ha, "at": None}]}


async def snapshot(session: AsyncSession, registry, user: User, now: datetime | None = None) -> dict:
    now = now or ha_cache.now()
    s = settings_from(registry)
    row = await session.get(PresenceState, 1, populate_existing=True)
    people, by = await household(session)
    got = await current(session, now)
    state = got[0] if got else UNSET
    o = override_of(row.data, now) if row else None
    return {
        "at": now, "state": state, "label": LABEL[state], "since": row.since if row else None, "evaluated_at": row.evaluated_at if row else None,
        "override": o, "override_hours": s.override_hours, "left_at": row.data.get("left_at") if row else None,
        "people": [person_out(p, by[p.id], user) for p in people if p.mode != "off" and by[p.id]],
        "announcements": "both" if not s.routing or state in (HOME, UNSET) else "phones", "routing": s.routing,
        "health": health_out(row, await sources.read(session, registry, now)),
    }


async def prune(session: AsyncSession, s: PresenceSettings, now: datetime) -> None:
    await session.execute(delete(PresenceEvent).where(PresenceEvent.at < now - timedelta(days=s.history_days)))
    await session.commit()
