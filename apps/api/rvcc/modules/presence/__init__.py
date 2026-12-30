"""Household presence: is anybody in the RV, and what follows from that for Atlas.

Whether a phone is here comes from what other modules already read: the access points' client list (UniFi), the router's
client list and neighbor table (Network), and a Home Assistant tracker if an admin chose one. No extra polling, no new
service, and only phones that an admin entered for somebody count (detect.py has the rules).

From it follow:
- While nobody is home, or nobody can tell, the speakers only say critical alerts. Phones, screens and the history go on
  as usual (core.gate, asked by the Announcements module).
- After everybody left: one look around the RV, and one message if something needs attention (away.py).
- When somebody is back: a short welcome with what happened, if wanted (away.py).

Pet Mode (pets.py) lives here because it is about leaving somebody behind, but it never depends on presence.

Presence never operates anything. There is deliberately no event and no automation trigger for it: equipment must not move or
switch because a phone lost its Wi-Fi.
"""

import logging
import re
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core import audit
from rvcc.core.contract import CardSpec, JobContext, JobSpec, ModuleManifest, NavEntry
from rvcc.core.deps import current_user, require_role
from rvcc.core.models import Role, User, role_at_least
from rvcc.db import db as database
from rvcc.db import get_db
from rvcc.modules import announcements as ann
from rvcc.modules.homeassistant import cache as ha_cache
from rvcc.modules.network.tracking.parse import clean_mac

from . import away, core, pets, sources
from .models import PresenceDevice, PresenceEvent, PresencePerson, PresenceState
from .settings import Mode, PresenceSettings, settings_from

log = logging.getLogger("rvcc.presence")
MODULE = core.MODULE

ann.register_gate(core.gate)


# ---- jobs --------------------------------------------------------------------------------------------------------------
async def evaluate_job(c: JobContext) -> None:
    async with database.session() as session:
        await core.evaluate(session, c.registry)
        await away.pending(session, c.registry)


async def pets_job(c: JobContext) -> None:
    async with database.session() as session:
        await pets.check(session, c.registry)


async def housekeeping_job(c: JobContext) -> None:
    async with database.session() as session:
        await core.prune(session, settings_from(c.registry), ha_cache.now())


# ---- API ---------------------------------------------------------------------------------------------------------------
router = APIRouter(prefix="/api/presence", tags=["presence"])
Admin = Depends(require_role(Role.admin))
Adult = Depends(require_role(Role.adult))
TRACKER = re.compile(r"device_tracker\.[a-z0-9_]+")


def _bad(code: str, text: str, status: int = 400) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": text})


class DeviceIn(BaseModel):
    id: uuid.UUID | None = None
    name: str = Field(min_length=1, max_length=80)
    macs: list[str] = Field(default_factory=list, max_length=10)
    tracker: str | None = Field(None, max_length=255)
    counts: bool = True

    @field_validator("macs")
    @classmethod
    def _macs(cls, v: list[str]) -> list[str]:
        out = []
        for m in v:
            mac = clean_mac(m)
            if mac is None:
                raise ValueError(f"{m!r} is not a Wi-Fi address (12 hex digits, like a4:83:e7:12:34:56).")
            out.append(mac)
        return list(dict.fromkeys(out))

    @field_validator("tracker")
    @classmethod
    def _tracker(cls, v: str | None) -> str | None:
        v = (v or "").strip() or None
        if v and not TRACKER.fullmatch(v):
            raise ValueError("Choose a device_tracker entity.")
        return v


class PersonIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    user_id: uuid.UUID | None = None
    mode: Mode = "enabled"
    private: bool = False
    devices: list[DeviceIn] = Field(default_factory=list, max_length=10)


class OverrideIn(BaseModel):
    state: Literal["home", "away"]
    minutes: int | None = Field(None, ge=5, le=7 * 24 * 60)


class SwitchIn(BaseModel):
    on: bool


@router.get("")
async def now(request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    reg = request.app.state.registry
    out = await core.snapshot(db, reg, user)
    out["pet"] = await pets.out(db, reg, await db.get(PresenceState, 1))
    out["can_change"] = role_at_least(user.role, Role.adult)
    return out


@router.get("/history")
async def history(limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0), user: User = Depends(current_user),
                  db: AsyncSession = Depends(get_db)) -> dict:
    """Newest first. What a private person does is only in there for them."""
    people = {p.id: p for p in (await db.execute(select(PresencePerson))).scalars()}
    hidden = [i for i, p in people.items() if not core.sees(p, user)]
    q = select(PresenceEvent).order_by(PresenceEvent.at.desc(), PresenceEvent.id.desc())
    if hidden:
        q = q.where(or_(PresenceEvent.person_id.is_(None), PresenceEvent.person_id.not_in(hidden)))
    rows = (await db.execute(q.offset(offset).limit(limit + 1))).scalars().all()
    return {"items": [{"id": e.id, "at": e.at, "kind": e.kind, "text": e.text, "detail": e.detail} for e in rows[:limit]], "more": len(rows) > limit}


@router.post("/override")
async def override(body: OverrideIn, request: Request, user: User = Adult, db: AsyncSession = Depends(get_db)) -> dict:
    await core.set_override(db, request.app.state.registry, body.state, body.minutes, user)
    return await now(request, user, db)


@router.delete("/override")
async def automatic(request: Request, user: User = Adult, db: AsyncSession = Depends(get_db)) -> dict:
    await core.set_override(db, request.app.state.registry, None, None, user)
    return await now(request, user, db)


@router.post("/pet")
async def pet_mode(body: SwitchIn, request: Request, user: User = Adult, db: AsyncSession = Depends(get_db)) -> dict:
    await pets.switch(db, request.app.state.registry, body.on, user)
    return await now(request, user, db)


@router.post("/check")
async def check(request: Request, _: User = Adult, db: AsyncSession = Depends(get_db)) -> dict:
    """Look around the RV now. Shows the result and tells nobody."""
    return (await away.look(db, request.app.state.registry)).out()


@router.put("/privacy")
async def privacy(body: SwitchIn, request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Everybody decides for themselves whether the others see when they come and go."""
    p = (await db.execute(select(PresencePerson).where(PresencePerson.user_id == user.id))).scalar_one_or_none()
    if p is None:
        raise _bad("not_found", "You are not in the list of people.", 404)
    p.private = body.on
    await db.commit()
    await core.changed()
    return await now(request, user, db)


# ---- people and phones (admins) ---------------------------------------------------------------------------------------------
def _problem(p: PresencePerson, d: PresenceDevice) -> str | None:
    if p.mode == "off" or not d.counts:
        return None
    if not d.macs and not d.tracker:
        return "Choose its Wi-Fi address, otherwise it can't be recognised."
    if d.last_seen_at is None:
        return "Not seen yet. Until then nobody counts as away." if p.mode == "enabled" else "Not seen yet."
    return None


@router.get("/people")
async def people(request: Request, _: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    at = ha_cache.now()
    n = await sources.read(db, request.app.state.registry, at)
    rows, by = await core.household(db)
    taken = {m for ds in by.values() for d in ds for m in d.macs}
    return {
        "people": [{"id": str(p.id), "name": p.name, "user_id": str(p.user_id) if p.user_id else None, "mode": p.mode, "private": p.private, "devices": [
            {"id": str(d.id), "name": d.name, "macs": d.macs, "tracker": d.tracker, "counts": d.counts, "state": d.state, "last_seen_at": d.last_seen_at,
             "source": sources_name(d), "new_mac": d.new_mac, "problem": _problem(p, d)} for d in by[p.id]]} for p in rows],
        "candidates": sources.candidates(n, taken, at)}


def sources_name(d: PresenceDevice) -> str | None:
    from .detect import SOURCES

    return SOURCES.get(d.last_source or "")


async def _store(db: AsyncSession, p: PresencePerson, body: PersonIn) -> None:
    if body.user_id is not None:
        if await db.get(User, body.user_id) is None:
            raise _bad("unknown_user", "That user no longer exists.")
        if await db.scalar(select(PresencePerson.id).where(PresencePerson.user_id == body.user_id, PresencePerson.id != p.id)):
            raise _bad("taken", "That user is already in the list.")
    macs = [m for d in body.devices for m in d.macs]
    others = {m: d.name for d in (await db.execute(select(PresenceDevice).where(PresenceDevice.person_id != p.id))).scalars() for m in d.macs}
    if len(macs) != len(set(macs)):
        raise _bad("twice", "The same Wi-Fi address is entered twice.")
    if clash := next((m for m in macs if m in others), None):
        raise _bad("taken", f"{clash} already belongs to {others[clash]}.")
    p.name, p.user_id, p.mode, p.private = body.name.strip(), body.user_id, body.mode, body.private
    db.add(p)
    await db.flush()
    old = {d.id: d for d in (await db.execute(select(PresenceDevice).where(PresenceDevice.person_id == p.id))).scalars()}
    for i, x in enumerate(body.devices):
        d = old.pop(x.id, None) if x.id else None
        if d is None:
            d = PresenceDevice(id=uuid.uuid4(), person_id=p.id, state="unknown")
            db.add(d)
        elif not set(d.macs) & set(x.macs) and d.tracker != x.tracker:  # another phone altogether
            d.state, d.last_seen_at, d.link, d.seen_since, d.arrived_at, d.departed_at, d.hostname = "unknown", None, None, None, None, None, None
        d.name, d.macs, d.tracker, d.counts, d.position = x.name.strip(), x.macs, x.tracker, x.counts, i
        if d.new_mac in x.macs:
            d.new_mac = None
    for d in old.values():
        await db.delete(d)


@router.post("/people", status_code=201)
async def add_person(body: PersonIn, request: Request, user: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    p = PresencePerson(id=uuid.uuid4(), created_at=ha_cache.now(), position=len((await core.household(db))[0]))
    return await _saved(p, body, request, user, db)


@router.put("/people/{person_id}")
async def change_person(person_id: uuid.UUID, body: PersonIn, request: Request, user: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    return await _saved(await _person(db, person_id), body, request, user, db)


async def _person(db: AsyncSession, person_id: uuid.UUID) -> PresencePerson:
    p = await db.get(PresencePerson, person_id)
    if p is None:
        raise _bad("not_found", "That person is no longer in the list.", 404)
    return p


async def _saved(p: PresencePerson, body: PersonIn, request: Request, user: User, db: AsyncSession) -> dict:
    await _store(db, p, body)
    audit.record(db, "presence.person_saved", actor_id=user.id, target=MODULE, detail={"name": p.name, "mode": p.mode, "phones": len(body.devices)})
    await _baseline(db)
    await core.evaluate(db, request.app.state.registry)
    await core.changed()
    return await people(request, user, db)


async def _baseline(db: AsyncSession) -> None:
    """Changing the list is no departure and no arrival. Commits."""
    row = await core.locked(db)
    row.data = {k: v for k, v in row.data.items() if k not in ("settled", "left_at", "assess", "welcome")}
    await db.commit()


@router.delete("/people/{person_id}")
async def remove_person(person_id: uuid.UUID, request: Request, user: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    p = await _person(db, person_id)
    audit.record(db, "presence.person_removed", actor_id=user.id, target=MODULE, detail={"name": p.name})
    await db.delete(p)
    await db.commit()
    await _baseline(db)
    await core.evaluate(db, request.app.state.registry)
    await core.changed()
    return await people(request, user, db)


manifest = ModuleManifest(
    id=MODULE, name="Household presence", version="0.1.0",
    description="Knows from the Wi-Fi whether somebody is in the RV. Keeps the speakers quiet while everyone is away, looks around after you leave, "
                "welcomes you back, and watches the temperature in Pet Mode. It never operates equipment.",
    settings_model=PresenceSettings, router=router,
    nav=[NavEntry(id="presence.page", label="Presence", path="/presence", icon="home")],
    cards=[CardSpec(id="presence.card", title="Household presence", default_order=9)],
    jobs=[JobSpec(name="evaluate", interval_seconds=30, run=evaluate_job, interval_setting="evaluate_seconds"),
          JobSpec(name="pets", interval_seconds=60, run=pets_job), JobSpec(name="housekeeping", interval_seconds=6 * 3600, run=housekeeping_job)],
)

