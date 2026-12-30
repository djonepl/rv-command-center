"""Notifications: one place that tells the household something, on phones, on the screens and on the speakers.

Two ways in:
- Every alert, from any module, through the Alerts module's events. Nothing to do for the module that raises it.
- notify() and resolve() (service.py) for what is not an alert, or needs more than one: progress, countdowns,
  warnings that repeat until something is over.

What this module decides: who is told, on which device, when (quiet hours, cool-downs, repeats, expiry), and how often
it is tried. What it never decides: whether something is a problem. The facts and the urgency come from the caller.

Atlas's words come from the Atlas module's library, the same one his announcements use, and an alert has the same
words on a phone and on a speaker. Urgent and critical notices always keep their plain words, so they need neither Atlas
nor anything else. No language model is ever asked here.

Everything runs in the server: no browser has to be open. Phones are reached through Home Assistant's companion app.
"""

import logging
import re
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core import audit
from rvcc.core.contract import JobContext, JobSpec, ModuleManifest, NavEntry
from rvcc.core.deps import current_user, require_role
from rvcc.core.models import Role, User
from rvcc.db import db as database
from rvcc.db import get_db
from rvcc.modules import announcements as ann
from rvcc.modules import homeassistant as ha
from rvcc.modules.announcements.models import Delivery as Spoken
from rvcc.modules.homeassistant import cache as ha_cache

from . import delivery, logic, service
from .models import Delivery, Item, Recipient
from .service import Notice, notify, own_alerts, resolve  # noqa: F401  (what other modules use)

log = logging.getLogger("rvcc.notifications")

MODULE = service.MODULE
Level = Literal["info", "warning", "urgent", "critical", "off"]


def _hidden(default, title: str, **kw):
    return Field(default, title=title, json_schema_extra={"ui_hidden": True}, **kw)  # shown on Settings > Notifications


class NotificationSettings(BaseModel):
    active: bool = _hidden(True, "Atlas notifications")
    push: bool = _hidden(True, "On phones")
    in_app: bool = _hidden(True, "In RVCC")
    speech: bool = _hidden(True, "On the speakers")
    speech_level: Level = _hidden("info", "Lowest priority that is spoken")
    speech_destinations: list[str] = _hidden([], "Speakers (empty = all)", max_length=20)
    personality: bool = _hidden(True, "In Atlas's words")
    categories: dict[str, Level] = _hidden({}, "Lowest priority per category")
    push_recovery: bool = _hidden(False, "Also when an alert is over")
    local_fallback: bool = _hidden(True, "Say it in the RV when a phone can't be reached")
    critical_alerts: bool = _hidden(True, "iOS critical alerts")
    critical_volume: int = _hidden(100, "Volume of critical alerts (%)", ge=10, le=100)
    cooldown_minutes: int = _hidden(10, "Not the same again within (minutes)", ge=0, le=1440)
    repeat_seconds: int = _hidden(60, "Repeat urgent warnings every (seconds)", ge=30, le=3600)
    alert_repeat_minutes: int = _hidden(0, "Repeat critical alerts until seen, every (minutes)", ge=0, le=240)
    max_attempts: int = _hidden(6, "Attempts per phone", ge=1, le=20)
    public_url: str = _hidden("", "Address that a tap on a notification opens", max_length=200)
    history_days: int = _hidden(90, "Keep the history (days)", ge=7, le=730)

    @field_validator("categories")
    @classmethod
    def _known(cls, v: dict) -> dict:
        return {k: x for k, x in v.items() if k in logic.CATEGORIES}

    @field_validator("public_url")
    @classmethod
    def _url(cls, v: str) -> str:
        v = v.strip().rstrip("/")
        if v and not re.fullmatch(r"https?://[^\s/?#]+(/[^\s?#]*)?", v):
            raise ValueError("Enter an address such as https://rv.example.com.")
        return v

    def level(self, category: str) -> str:
        return self.categories.get(category) or logic.CATEGORIES[category][1]


def settings_from(registry) -> NotificationSettings:
    return NotificationSettings.model_validate(registry.settings_for(MODULE) if registry is not None else {})


async def repeat_seconds(session: AsyncSession) -> int:
    """The household's repeat interval, for modules without one of their own."""
    s = await service.settings_db(session)
    return (s or NotificationSettings()).repeat_seconds


# ---- jobs ---------------------------------------------------------------------------------------------------------------
async def worker_job(c: JobContext) -> None:
    async with database.session() as session:
        await delivery.process(session, c.registry)
        await delivery.housekeeping(session, settings_from(c.registry), ha_cache.now())


async def phones_job(c: JobContext) -> None:
    async with database.session() as session:
        await delivery.refresh_phones(session, c.registry)


def _isolated(fn):
    """In a session of its own, and without ever failing: alerts must reach the browsers whatever happens here."""
    async def handler(evt, _session) -> None:
        try:
            async with database.session() as session:
                await fn(session, evt)
        except Exception:  # noqa: BLE001
            log.exception("notifications: handling %s failed (ignored)", evt.type)
    return handler


# ---- API ----------------------------------------------------------------------------------------------------------------
router = APIRouter(prefix="/api/notifications", tags=["notifications"])
Admin = Depends(require_role(Role.admin))


class Device(BaseModel):
    service: str = Field(min_length=12, max_length=220)
    name: str = Field(min_length=1, max_length=80)
    platform: Literal["ios", "android"] = "ios"
    enabled: bool = True
    critical_alerts: bool = False

    @field_validator("service")
    @classmethod
    def _service(cls, v: str) -> str:
        v = v.strip().removeprefix("notify.")
        if not ha.PHONE.fullmatch(v):
            raise ValueError("A phone's service looks like notify.mobile_app_name.")
        return v


class Preferences(BaseModel):
    """What everybody can set for themselves."""

    enabled: bool = True
    push: bool = True
    in_app: bool = True
    categories: dict[str, Level] = Field(default_factory=dict)
    quiet_hours: bool = False
    quiet_start: str = Field("22:00", pattern=ann.HHMM)
    quiet_end: str = Field("07:00", pattern=ann.HHMM)
    quiet_allow: Literal["urgent", "critical", "none"] = "urgent"

    @field_validator("categories")
    @classmethod
    def _known(cls, v: dict) -> dict:
        return {k: x for k, x in v.items() if k in logic.CATEGORIES}


class RecipientIn(Preferences):
    name: str = Field(min_length=1, max_length=80)
    user_id: uuid.UUID | None = None
    devices: list[Device] = Field(default_factory=list, max_length=10)

    @field_validator("devices")
    @classmethod
    def _once(cls, v: list[Device]) -> list[Device]:
        if len({d.service for d in v}) != len(v):
            raise ValueError("A phone is listed twice.")
        return v


def _bad(code: str, message: str, status: int = 400) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})


def recipient_out(r: Recipient) -> dict:
    known = delivery.phones["services"]
    return {"id": str(r.id), "user_id": str(r.user_id) if r.user_id else None, "name": r.name,
            "devices": [{**d, "available": None if known is None else d["service"] in known} for d in r.devices],
            **{k: getattr(r, k) for k in Preferences.model_fields}}


def delivery_out(d: Delivery) -> dict:
    return {"id": str(d.id), "channel": d.channel, "round": d.round, "recipient": d.recipient_name, "device": d.device.get("name"), "status": d.status,
            "detail": d.detail, "attempts": d.attempts, "created_at": d.created_at, "next_attempt_at": d.next_attempt_at,
            "finished_at": d.finished_at, "opened_at": d.opened_at, "fallback": d.fallback}


def item_out(i: Item, deliveries: list[Delivery] | None = None, names: dict | None = None) -> dict:
    out = {"id": str(i.id), "source": i.source, "module": i.module, "category": i.category, "severity": i.severity, "title": i.title,
           "message": i.message or i.text, "text": i.text, "url": i.url, "state": i.state, "created_at": i.created_at, "last_at": i.last_at,
           "rounds": i.rounds, "suppressed": i.suppressed, "repeating": i.state == "active" and i.next_at is not None and bool(i.repeat_seconds),
           "ack_stops": i.ack_stops, "ended_at": i.ended_at, "end_reason": i.end_reason, "acknowledged_at": i.acknowledged_at,
           "acknowledged_by": (names or {}).get(i.acknowledged_by)}
    if deliveries is not None:
        out["deliveries"] = [delivery_out(d) for d in deliveries]
    return out


async def _with_deliveries(db: AsyncSession, items: list[Item]) -> list[dict]:
    by: dict = {i.id: [] for i in items}
    spoken: dict[str, str] = {}
    rows = (await db.execute(select(Delivery).where(Delivery.item_id.in_(by), Delivery.kind == "message")
                             .order_by(Delivery.created_at, Delivery.channel))).scalars().all() if by else []
    ids = [uuid.UUID(x) for d in rows for x in d.spoken_ids]
    if ids:
        for a in (await db.execute(select(Spoken).where(Spoken.id.in_(ids)))).scalars():
            spoken[str(a.id)] = f"{a.destination_name}: " + {"accepted": "sent to the speaker", "queued": "waiting", "sending": "being sent"}.get(a.status, a.detail or a.status)
    for d in rows:
        by[d.item_id].append(d)
    names = {u.id: u.display_name for u in (await db.execute(select(User))).scalars()}
    out = [item_out(i, by[i.id], names) for i in items]
    for i in out:
        for d, row in zip(i["deliveries"], by[uuid.UUID(i["id"])], strict=True):
            if row.spoken_ids:
                d["speakers"] = [spoken[x] for x in row.spoken_ids if x in spoken]
    return out


@router.get("/status")
async def status(request: Request, _: User = Depends(require_role(Role.adult)), db: AsyncSession = Depends(get_db)) -> dict:
    """Is everything in place, and how did the last ones go?"""
    reg = request.app.state.registry
    s = settings_from(reg)
    people = await delivery.recipients(db)
    ok, bad = await delivery.last(db, "accepted"), await delivery.last(db, "failed")
    known = delivery.phones["services"]
    state = (await ha.connection_info(db, reg))["state"]
    devices = [d for r in people if r.enabled and r.push for d in r.devices if d.get("enabled", True)]
    problem = None
    if not s.active:
        problem = "Atlas notifications are turned off."
    elif s.push:
        if state != "connected":
            problem = "RVCC has no connection to Home Assistant right now, so phones can't be reached."
        elif delivery.phones["error"]:
            problem = f"Home Assistant did not list its phones. {delivery.phones['error']}"
        elif not devices:
            problem = "No phone is set up yet."
        elif known is not None and (gone := [d["name"] for d in devices if d["service"] not in known]):
            problem = f"Home Assistant doesn't know {', '.join(gone)}. Open the Home Assistant app on that phone and check that it is signed in."
        elif await delivery.no_internet(db):
            problem = "The RV has no internet connection, so phones may not get anything. Atlas says warnings in the RV instead."
    speakers = [d.name for d in ann.settings_from(reg).destinations if d.enabled and (not s.speech_destinations or d.key in s.speech_destinations)]
    return {"active": s.active, "problem": problem, "homeassistant": state, "phones": known, "phones_checked_at": delivery.phones["at"],
            "speech": {"on": s.speech and reg.is_enabled(ann.MODULE), "module": reg.is_enabled(ann.MODULE), "speakers": speakers},
            "last_success": {"at": ok.finished_at, "to": ok.device.get("name"), "opened_at": ok.opened_at} if ok else None,
            "last_failure": {"at": bad.finished_at, "to": bad.device.get("name"), "detail": bad.detail} if bad else None}


@router.get("/catalog")
async def catalog(_: User = Depends(current_user)) -> dict:
    return {"categories": [{"id": k, "label": v[0], "default": v[1], "future": k in logic.FUTURE} for k, v in logic.CATEGORIES.items()],
            "levels": list(logic.RANK)}


@router.post("/phones/refresh")
async def refresh_phones(request: Request, _: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    await delivery.refresh_phones(db, request.app.state.registry, force=True)
    return {"phones": delivery.phones["services"], "error": delivery.phones["error"]}


@router.get("/items")
async def items(limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0), category: str = "", severity: str = "",
                _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """The history, newest first."""
    q = select(Item)
    if category:
        q = q.where(Item.category == category)
    if severity:
        q = q.where(Item.severity == severity)
    rows = (await db.execute(q.order_by(Item.created_at.desc()).offset(offset).limit(limit + 1))).scalars().all()
    return {"items": await _with_deliveries(db, rows[:limit]), "more": len(rows) > limit}


@router.get("/inbox")
async def inbox(request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """What a screen shows on top right now: current notices nobody has seen, if this person wants them.
    Alerts are not in here, RVCC shows those itself."""
    s = settings_from(request.app.state.registry)
    if not s.active or not s.in_app:
        return {"items": []}
    me = (await db.execute(select(Recipient).where(Recipient.user_id == user.id))).scalars().first()
    if me is not None and not (me.enabled and me.in_app):
        return {"items": []}
    rows = (await db.execute(select(Item).where(Item.state == "active", Item.source == "module", Item.rounds > 0)
                             .order_by(Item.created_at.desc()).limit(20))).scalars().all()
    levels = (me.categories if me else None) or {}
    rows = [i for i in rows if (i.acknowledged_at is None or not i.ack_stops and i.repeat_seconds)
            and logic.passes(levels.get(i.category) or s.level(i.category), i.severity)]
    return {"items": [item_out(i) for i in sorted(rows, key=lambda i: -logic.RANK[i.severity])]}


async def _item(db: AsyncSession, item_id: uuid.UUID) -> Item:
    i = await db.get(Item, item_id)
    if i is None:
        raise _bad("not_found", "That notification is no longer in the history.", 404)
    return i


@router.post("/items/{item_id}/ack")
async def acknowledge(item_id: uuid.UUID, user: User = Depends(require_role(Role.member)), db: AsyncSession = Depends(get_db)) -> dict:
    """Seen. Reminders that wait for something to be over, such as water that still runs, go on."""
    i = await _item(db, item_id)
    await service.acknowledge(db, i, user.id, ha_cache.now())
    await db.commit()
    await delivery.changed()
    return item_out(i)


@router.post("/opened/{delivery_id}")
async def opened(delivery_id: uuid.UUID, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Somebody tapped the notification: the only proof that a phone got it."""
    d = await db.get(Delivery, delivery_id)
    if d is None:
        raise _bad("not_found", "That notification is no longer in the history.", 404)
    if d.opened_at is None:
        d.opened_at = ha_cache.now()
        await db.commit()
        await delivery.changed()
    return (await _with_deliveries(db, [await _item(db, d.item_id)]))[0]


# ---- people and phones ------------------------------------------------------------------------------------------------------
@router.get("/recipients")
async def list_recipients(_: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    return {"items": [recipient_out(r) for r in await delivery.recipients(db)]}


async def _save(db: AsyncSession, r: Recipient, body: RecipientIn) -> None:
    if body.user_id is not None:
        if await db.get(User, body.user_id) is None:
            raise _bad("not_found", "There is no such user.", 404)
        if await db.scalar(select(Recipient.id).where(Recipient.user_id == body.user_id, Recipient.id != r.id)):
            raise _bad("taken", "That user is on the list already.", 409)
    for k, v in body.model_dump().items():
        setattr(r, k, v)


@router.post("/recipients", status_code=201)
async def add_recipient(body: RecipientIn, user: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    r = Recipient(id=uuid.uuid4(), created_at=ha_cache.now())
    await _save(db, r, body)
    db.add(r)
    audit.record(db, "notifications.recipient_added", actor_id=user.id, target=f"{MODULE}:{r.id}", detail={"name": r.name})
    await db.commit()
    return recipient_out(r)


async def _recipient(db: AsyncSession, recipient_id: uuid.UUID) -> Recipient:
    r = await db.get(Recipient, recipient_id)
    if r is None:
        raise _bad("not_found", "That person is no longer on the list.", 404)
    return r


@router.put("/recipients/{recipient_id}")
async def change_recipient(recipient_id: uuid.UUID, body: RecipientIn, user: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    r = await _recipient(db, recipient_id)
    await _save(db, r, body)
    audit.record(db, "notifications.recipient_changed", actor_id=user.id, target=f"{MODULE}:{r.id}", detail={"name": r.name})
    await db.commit()
    return recipient_out(r)


@router.delete("/recipients/{recipient_id}", status_code=204)
async def remove_recipient(recipient_id: uuid.UUID, user: User = Admin, db: AsyncSession = Depends(get_db)) -> None:
    r = await _recipient(db, recipient_id)
    audit.record(db, "notifications.recipient_removed", actor_id=user.id, target=f"{MODULE}:{r.id}", detail={"name": r.name})
    await db.delete(r)
    await db.commit()


@router.get("/me")
async def me(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """This person's own preferences. Phones are added by an admin."""
    r = (await db.execute(select(Recipient).where(Recipient.user_id == user.id))).scalars().first()
    return recipient_out(r) if r else {"id": None, "name": user.display_name, "user_id": str(user.id), "devices": [], **Preferences().model_dump()}


@router.put("/me")
async def change_me(body: Preferences, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    r = (await db.execute(select(Recipient).where(Recipient.user_id == user.id))).scalars().first()
    if r is None:
        r = Recipient(id=uuid.uuid4(), user_id=user.id, name=user.display_name[:80], devices=[], created_at=ha_cache.now())
        db.add(r)
    for k, v in body.model_dump().items():
        setattr(r, k, v)
    await db.commit()
    return recipient_out(r)


# ---- tests --------------------------------------------------------------------------------------------------------------------
class TestIn(BaseModel):
    recipient_id: uuid.UUID
    service: str | None = Field(None, max_length=220)  # one phone; empty = all of this person's
    critical: bool = False


TEST = "This is test, human. Words left the RV and landed on glowing rectangle. If you read this, it works. Amaze!"
TEST_PLAIN = "This is a test notification from RV Command Center."
TEST_CRITICAL = "This is a test of a critical alert. There is no problem. Nothing needs to be done."


async def _atlas_speaks(db: AsyncSession, reg, s: NotificationSettings) -> bool:
    from rvcc.modules import atlas

    return s.personality and reg.is_enabled(atlas.MODULE) and atlas.settings_from(reg).personality


@router.post("/test")
async def test(body: TestIn, request: Request, user: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    """Send a test now, whatever the quiet hours and preferences say. The answer tells how it went."""
    reg = request.app.state.registry
    s = settings_from(reg)
    r = await _recipient(db, body.recipient_id)
    devices = [d for d in r.devices if body.service in (None, d["service"])]
    if not devices:
        raise _bad("no_phone", "No phone is set up for this person.")
    now = ha_cache.now()
    text = TEST_CRITICAL if body.critical else TEST if await _atlas_speaks(db, reg, s) else TEST_PLAIN
    i = service.new_item(source="test", module=MODULE, key=f"test:{uuid.uuid4()}", severity="critical" if body.critical else "info",
                         title="Test of a critical alert" if body.critical else "Test", text=text, category="other", now=now)
    i.state, i.next_at, i.rounds, i.last_at, i.message, i.ended_at, i.url = "resolved", None, 1, now, text, now, "/notifications"
    db.add(i)
    await db.flush()
    rows = [delivery._new(i, "push", now, who=r, device=d) for d in devices]
    for d in rows:
        d.status = "sending"  # this request sends it, not the worker
        delivery._running[d.id] = None
        db.add(d)
    audit.record(db, "notifications.test", actor_id=user.id, target=f"{MODULE}:{r.id}", detail={"critical": body.critical})
    try:
        await db.commit()
        for d in rows:
            await delivery._run(d.id, reg)
    finally:
        for d in rows:
            delivery._running.pop(d.id, None)
    for d in rows:
        await db.refresh(d)
    return {"deliveries": [delivery_out(d) for d in rows], "critical_allowed": s.critical_alerts and all(d.get("critical_alerts") for d in devices)}


@router.post("/test-speech")
async def test_speech(request: Request, user: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    """The same way a notification is spoken: through the Announcements queue and its voices."""
    reg = request.app.state.registry
    s = settings_from(reg)
    if not reg.is_enabled(ann.MODULE):
        raise _bad("announcements_off", "The Announcements module is turned off. Turn it on under Modules.")
    dests = [d for d in ann.settings_from(reg).destinations if d.enabled and (not s.speech_destinations or d.key in s.speech_destinations)]
    if not dests:
        raise _bad("no_speaker", "No speaker is turned on under Announcements.")
    now = ha_cache.now()
    a = ann.settings_from(reg)
    out = []
    for d in dests:
        text = ("This is test of my voice, humans. If you hear this, it works. Good, good, good!"
                if ann._speaks_atlas(a, d) and await _atlas_speaks(db, reg, s) else "This is a test of spoken notifications.")
        out.append(await ann.enqueue(db, a, ann._new("test", d, "info", text, now, by=user.id), now))
    audit.record(db, "notifications.test_speech", actor_id=user.id, target=MODULE)
    return {"deliveries": await ann._queue_now(db, reg, out)}


manifest = ModuleManifest(
    id=MODULE, name="Notifications", version="0.1.0",
    description="Tells the household what matters, on phones (through Home Assistant's app), in RVCC and on the speakers: every alert, and "
                "progress and warnings from modules such as Water. People, phones, categories, priorities, quiet hours, repeats, "
                "retries and a history. Set it up under Settings › Notifications.",
    depends_on=("alerts",), settings_model=NotificationSettings,
    nav=[NavEntry(id="notifications.page", label="Notifications", path="/notifications", icon="bell")],
    router=router,
    jobs=[JobSpec(name="worker", interval_seconds=1, run=worker_job), JobSpec(name="phones", interval_seconds=60, run=phones_job)],
    event_handlers={"alert.raised": _isolated(service.alert_raised), "alert.cleared": _isolated(service.alert_cleared),
                    "alert.acknowledged": _isolated(service.alert_acknowledged)},
)


def _reset() -> None:
    """Tests: forget in-memory state."""
    delivery._running.clear()
    delivery._house["at"] = 0.0
    delivery.phones.update(services=None, at=None, error=None, tried=0.0)
