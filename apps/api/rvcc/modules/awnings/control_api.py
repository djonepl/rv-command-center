"""Supervised awning controls: who may, what is written down, and the watch over a press. Practice only.

Every request says whether it is practice. Practice moves simulated awnings that exist only in this process: the real awnings'
position, history, warnings and Atlas know nothing of it. A request for a real awning is refused and written down (control.py).
"""

import asyncio
import logging
import time
import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core.deps import current_user
from rvcc.core.models import Role, User
from rvcc.db import db as database
from rvcc.db import get_db

from . import control, supervise
from .models import AwningCommand

log = logging.getLogger("rvcc.awnings.control")
router = APIRouter(prefix="/control")
KEYS = ("front", "rear")
WATCH = 0.1  # seconds between two looks at a running press
RUNNING = "running"

END_TEXT = {
    "released": "Button released", "stop": "STOP pressed", "expired": "The app went silent, stopped by the server",
    "limit": "Held too long, stopped by the server", "contact_lost": "Contact to the motor lost", "wrong_direction": "The motor ran the wrong way",
    "motor_stopped": "The motor stopped by itself or by another switch", "no_response": "The motor did not react",
    "command_failed": "The command could not be sent", "already_moving": "The motor was already running", "restart": "RVCC was restarted meanwhile",
}

clock = time.monotonic
motors = supervise.SimulatedMotors(lambda: clock(), KEYS)
supervisor = supervise.Supervisor(motors, lambda: clock())
_watch: asyncio.Task | None = None


async def _press_changed(p: supervise.Press) -> None:
    async with database.session() as s:
        row = await s.get(AwningCommand, uuid.UUID(p.id))
        if row is None:
            return
        row.outcome = p.end or RUNNING
        row.detail = {**row.detail, "seconds": round((p.ended or p.started) - p.started, 2), "renewals": p.seq,
                      "stop_confirmed": True if p.stop_seen is not None else False if p.phase == supervise.FAULT else None}
        await s.commit()


supervisor.on_change = _press_changed


async def watch() -> None:
    while supervisor.active:
        try:
            await supervisor.tick()
        except Exception:  # the watch must outlive anything
            log.exception("watching a press")
        await asyncio.sleep(WATCH)


def _start_watch() -> None:
    global _watch
    if _watch is None or _watch.done():
        _watch = asyncio.create_task(watch())


async def _note(db: AsyncSession, user: User, awning: str, action: str, outcome: str, practice: bool, row_id: uuid.UUID | None = None, **detail) -> None:
    db.add(AwningCommand(id=row_id or uuid.uuid4(), at=datetime.now(UTC), awning=awning, action=action, outcome=outcome, user_id=user.id,
                         detail={"practice": practice, **detail}))
    await db.commit()


async def _refuse(db: AsyncSession, user: User, awning: str, action: str, practice: bool, code: str, message: str, status: int = 409) -> HTTPException:
    await _note(db, user, awning, action, "refused", practice, why=code)
    return HTTPException(status, detail={"code": code, "message": message})


async def _may(db: AsyncSession, user: User, awning: str, action: str, practice: bool) -> None:
    if user.role != Role.admin:
        raise await _refuse(db, user, awning, action, practice, "not_allowed", "Only an administrator may use the awning controls.", 403)
    if not practice:
        # Also when control.allowed() should ever say yes: this version has no motors but the simulated ones.
        raise await _refuse(db, user, awning, action, practice, "disabled", control.describe()["text"], 403)


def _admin(user: User = Depends(current_user)) -> User:
    if user.role != Role.admin:
        raise HTTPException(403, detail={"code": "not_allowed", "message": "Only an administrator may use the awning controls."})
    return user


async def _state(user: User) -> dict:
    p, a = supervisor.press, supervisor.armed
    out = []
    for k in KEYS:
        out.append({"key": k, "position": round(motors.position(k), 1), "motor": await motors.status(k), "armed": supervisor.is_armed(k, str(user.id))})
    return {
        "real_enabled": control.allowed(), "gates": [{"id": i, "text": t, "ok": ok} for i, t, ok in control.GATES],
        "practice": True, "awnings": out, "phase": supervisor.phase, "armed_seconds": round(max(0.0, a.until - clock())) if a else 0,
        "press": None if p is None else {"id": p.id, "awning": p.awning, "mine": p.user == str(user.id), "seconds": round((p.ended or clock()) - p.started, 1),
                                         "end": p.end, "end_text": END_TEXT.get(p.end or "")},
        "scenario": motors.scenario, "scenarios": [{"id": i, "text": t} for i, t in supervise.SCENARIOS.items()],
        "lease_seconds": supervise.LEASE, "limit_seconds": supervise.LIMIT,
    }


class Target(BaseModel):
    awning: Literal["front", "rear"]
    practice: bool = False  # left out means a real awning, which is refused


class Arm(Target):
    watching: Literal[True]  # "I can see the awning, and nobody is near it"


class Hold(Target):
    press: uuid.UUID
    direction: Literal["retract"]


class Renew(BaseModel):
    press: uuid.UUID
    seq: int = Field(ge=1)


class Release(BaseModel):
    press: uuid.UUID


@router.get("")
async def state(user: User = Depends(_admin)) -> dict:
    return await _state(user)


@router.post("/arm")
async def arm(body: Arm, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    await _may(db, user, body.awning, "arm", body.practice)
    try:
        supervisor.arm(body.awning, str(user.id))
    except supervise.Refused as e:
        raise await _refuse(db, user, body.awning, "arm", True, e.code, e.message) from None
    await _note(db, user, body.awning, "arm", "ok", True)
    return await _state(user)


@router.post("/hold")
async def hold(body: Hold, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """The finger is on the button. It has to say so again (renew) at least every LEASE seconds."""
    await _may(db, user, body.awning, body.direction, body.practice)
    try:
        if await db.get(AwningCommand, body.press) is not None:  # also known after a restart
            raise supervise.Refused("ended", "This press has already ended. Release the button and press it again.")
        p = supervisor.claim(str(body.press), body.awning, str(user.id))
    except supervise.Refused as e:
        raise await _refuse(db, user, body.awning, body.direction, True, e.code, e.message) from None
    _start_watch()
    try:  # written down before anything moves
        await _note(db, user, body.awning, body.direction, RUNNING, True, row_id=body.press, scenario=motors.scenario)
    except Exception:
        await supervisor.release(p.id)
        raise
    try:
        await supervisor.go(p)
    except supervise.Refused as e:
        await _press_changed(p)
        raise HTTPException(409, detail={"code": e.code, "message": e.message}) from None
    if p.end is not None:
        await _press_changed(p)
    return await _state(user)


@router.post("/renew")
async def renew(body: Renew, user: User = Depends(_admin)) -> dict:
    try:
        supervisor.renew(str(body.press), str(user.id), body.seq)
    except supervise.Refused as e:
        raise HTTPException(409, detail={"code": e.code, "message": e.message}) from None
    return await _state(user)


@router.post("/release")
async def release(body: Release, user: User = Depends(_admin)) -> dict:
    await supervisor.release(str(body.press))
    return await _state(user)


@router.post("/stop")
async def stop(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """STOP. Anyone who is signed in, without arming, and before anything is written down."""
    running = supervisor.press.awning if supervisor.press else "both"
    await supervisor.stop(KEYS)
    await _note(db, user, running, "stop", "ok", True)
    return {"phase": supervisor.phase}


class Scenario(BaseModel):
    scenario: Literal["normal", "no_response", "contact_lost", "stop_ignored"]


@router.post("/scenario")
async def scenario(body: Scenario, user: User = Depends(_admin)) -> dict:
    """What goes wrong in the practice. Puts both simulated awnings back out, also when one would not stop."""
    if supervisor.phase in (supervise.STARTING, supervise.MOVING):
        raise HTTPException(409, detail={"code": "busy", "message": "Release the button first."})
    motors.reset(body.scenario)
    supervisor.armed = None
    return await _state(user)


@router.get("/log")
async def command_log(limit: int = Query(50, ge=1, le=500), user: User = Depends(_admin), db: AsyncSession = Depends(get_db)) -> dict:
    """Every command, allowed or refused, newest first."""
    now = supervisor.press.id if supervisor.press else None
    for r in (await db.execute(select(AwningCommand).where(AwningCommand.outcome == RUNNING))).scalars():
        if str(r.id) != now:  # its process is gone
            r.outcome = "restart"
    await db.commit()
    rows = await db.execute(select(AwningCommand, User.display_name).outerjoin(User, User.id == AwningCommand.user_id)
                            .order_by(AwningCommand.at.desc()).limit(limit + 1))
    items = [{"id": str(c.id), "at": c.at, "awning": c.awning, "action": c.action, "outcome": c.outcome, "by": who,
              "outcome_text": END_TEXT.get(c.outcome), **{k: c.detail.get(k) for k in ("practice", "seconds", "stop_confirmed", "why")}} for c, who in rows]
    return {"items": items[:limit], "more": len(items) > limit}
