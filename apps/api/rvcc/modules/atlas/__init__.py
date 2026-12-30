"""Atlas: the RV's family assistant. His personality for announcements, and what he may learn to say.

Where it sits. The Announcements module detects nothing and decides everything about speaking: which alert, which
speaker, quiet hours, cool-downs, the queue, the voice. While it queues something for an Atlas speaker it asks this
module (register_wording) for better words. The engine picks an approved template from the local database, fills in
current readings and returns the text. If there is no answer in time, the original words are spoken.

- Critical announcements never get here. They keep their words, whichever voice says them.
- Nothing in that path uses the internet. Generating new templates with OpenAI (ai.py) is optional, runs in the
  background, is limited by a budget, and an admin has to approve the result.
- Templates are words. They can't run commands, and this module has no way to operate equipment.

Talking to Atlas is chat.py: questions in, answers from live readings out, read-only.

Later (docs/ATLAS.md): briefings, trip and campground knowledge, memories and spoken Polish build on the same
parts: context.SOURCES for knowledge, events.EVENTS for occasions, templates per language, family profiles for people.
"""

import logging
import re
import uuid
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, SecretStr, field_validator
from sqlalchemy import case, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters import openai
from rvcc.core import audit
from rvcc.core.contract import JobContext, JobSpec, ModuleManifest
from rvcc.core.deps import current_user, require_role
from rvcc.core.models import ModuleState, Role, User, role_at_least
from rvcc.db import db as database
from rvcc.db import get_db
from rvcc.modules import announcements as ann
from rvcc.modules.announcements import voices
from rvcc.modules.announcements.models import Delivery
from rvcc.modules.homeassistant import cache as ha_cache

from . import ai, engine, facts, words
from . import context as ctx
from . import templates as tpl
from .events import CATEGORIES, EVENTS, FAMILY_PLAIN, Found, spec_for
from .models import Activity, AIRequest, AtlasState, EventType, FamilyMember, Template

log = logging.getLogger("rvcc.atlas")

MODULE = "atlas"
Amount = Literal["off", "low", "moderate", "high"]
MODEL = r"^[a-z0-9][a-z0-9._-]{0,78}$"
LANGUAGES = {"en": "English", "pl": "Polish"}
SPEAKABLE_LANGUAGES = ("en",)  # Polish is prepared (profiles, templates) but Atlas's voice only speaks English


# ---- settings -----------------------------------------------------------------------------------------------------
def _hidden(default, title: str, **kw):
    return Field(default, title=title, json_schema_extra={"ui_hidden": True}, **kw)  # shown on Settings > Atlas


class Price(BaseModel):
    input: float = Field(ge=0, le=1000)  # US dollars per million tokens
    output: float = Field(ge=0, le=5000)


class AtlasSettings(BaseModel):
    personality: bool = _hidden(True, "Personality on Atlas speakers")
    intensity: int = _hidden(75, "Personality intensity (%)", ge=0, le=100)
    humor: Amount = _hidden("moderate", "Humor")
    curiosity: Amount = _hidden("high", "Curiosity")
    enthusiasm: Amount = _hidden("high", "Enthusiasm")
    family_names: Literal["contextual", "never"] = _hidden("contextual", "Use family names")
    humans: bool = _hidden(True, "Address the household as humans")
    avoid_repetition: bool = _hidden(True, "Avoid repetitive phrases")
    greetings: bool = _hidden(True, "Context-aware greetings")
    primary_language: Literal["en"] = _hidden("en", "Primary language")
    secondary_language: Literal["none", "pl"] = _hidden("pl", "Secondary language (future)")
    frame_own_messages: bool = _hidden(False, "Add a short Atlas touch to messages written in rules and automations")
    # Occasions that are not alerts. Off until somebody wants them.
    shore_power: bool = _hidden(False, "Say when shore power stops and returns")
    morning: bool = _hidden(False, "Say good morning")
    morning_time: str = _hidden("08:00", "Good morning at", pattern=ann.HHMM)
    history_days: int = _hidden(90, "Keep Atlas's activity (days)", ge=7, le=730)
    # Talking to Atlas (chat.py)
    chat_enabled: bool = _hidden(True, "Talk to Atlas")
    chat_role: Literal["viewer", "member", "adult", "admin"] = _hidden("viewer", "Who can talk to Atlas")
    chat_button: bool = _hidden(True, "Microphone button on every page")
    chat_on_wall: bool = _hidden(False, "Microphone button on wall displays")
    stt_enabled: bool = _hidden(True, "Speech recognition")
    stt_language: Literal["auto", "en", "pl"] = _hidden("auto", "Spoken language")
    chat_playback: str = _hidden("device", "Answers play on", pattern=r"^(device|text|speaker:[a-z0-9_-]{1,32})$")
    silence_sensitivity: Literal["off", "low", "medium", "high"] = _hidden("medium", "Stop when it gets quiet")
    chat_history_days: int = _hidden(0, "Keep conversations (days)", ge=0, le=365)
    chat_per_minute: int = _hidden(12, "Questions per minute and person", ge=2, le=60)
    # Intelligence
    ai_enabled: bool = _hidden(False, "Generate templates with OpenAI")
    ai_auto: bool = _hidden(True, "Generate for new event types by itself")
    openai_api_key: SecretStr | None = _hidden(None, "OpenAI API key")
    ai_model: str = _hidden(ai.DEFAULT_MODEL, "Model", pattern=MODEL)
    ai_prices: dict[str, Price] = _hidden({}, "Prices per million tokens (US dollars)", max_length=20)
    ai_monthly_budget_usd: float = _hidden(5.0, "Monthly budget (US dollars)", ge=0, le=100)
    ai_daily_requests: int = _hidden(20, "Requests per day at most", ge=0, le=500)

    @field_validator("ai_prices")
    @classmethod
    def _models(cls, v: dict) -> dict:
        for m in v:
            if not re.match(MODEL, m):
                raise ValueError(f"{m!r} is not a model name.")
        return v

    @field_validator("openai_api_key")
    @classmethod
    def _key(cls, v: SecretStr | None) -> SecretStr | None:
        raw = (v.get_secret_value() if v else "").strip()
        if not raw:
            return None
        if ai._clean_key(raw) is None:
            raise ValueError("That does not look like an API key.")
        return SecretStr(raw)

    def style(self) -> tpl.Style:
        return tpl.Style(self.intensity, self.humor, self.curiosity, self.enthusiasm, self.humans, self.avoid_repetition)


def settings_from(registry) -> AtlasSettings:
    return AtlasSettings.model_validate(registry.settings_for(MODULE) if registry is not None else {})


async def _full_settings(session: AsyncSession, registry) -> AtlasSettings:
    """With the API key. Only for ai.py."""
    return AtlasSettings.model_validate(await registry.full_settings(session, MODULE))


async def _state(session: AsyncSession) -> AtlasSettings | None:
    """Settings straight from the database, or None while the module is off."""
    row = await session.get(ModuleState, MODULE)
    return AtlasSettings.model_validate(row.settings or {}) if row is not None and row.enabled else None


# ---- the wording hook ---------------------------------------------------------------------------------------------
SAID_KEEP = timedelta(minutes=5)
_said: dict[tuple, tuple[datetime, ann.Wording]] = {}


async def reword(r: ann.WordingRequest) -> ann.Wording | None:
    """Atlas's words for an announcement, or None to keep the original ones."""
    if r.severity == "critical":  # the Announcements module never asks; this must hold on its own as well
        return None
    # An alert is spoken and sent to phones. Whoever asks second gets the same words, so Atlas says one thing.
    same = (r.kind, r.alert["key"], r.alert.get("raised_at"), r.severity) if r.alert and r.alert.get("raised_at") and not r.authored and r.kind in ("alert", "recovery") else None
    for k in [k for k, (at, _) in _said.items() if abs(r.now - at) > SAID_KEEP]:
        del _said[k]
    if same in _said:
        return _said[same][1]
    registry = ann._registry_ref.get("registry")
    async with database.session() as session:
        s = await _state(session)
        if s is None or not s.personality:
            return None
        tz = await ann.local_tz(session, registry)
        kind = "moment" if r.event_id else r.kind
        if r.authored:
            if not s.frame_own_messages:
                speech = await engine.pronounce(session, r.text)
                return ann.Wording(r.text, speech) if speech else None
            found, values, kind = Found("own.message", EVENTS["own.message"]), {"message": r.text}, "own"
        elif r.event_id:
            found, values = Found(r.event_id, EVENTS[r.event_id]), dict(r.values or {})
        elif r.alert is not None:
            info = facts.AlertInfo(**r.alert)
            found, values = await facts.find(session, registry, info, recovery=r.kind == "recovery")
            await engine.note_event_type(session, found, r.now)
        else:
            return None
        said = await engine.compose(session, registry, s.style(), found, values, kind=kind, severity=r.severity, original=r.text,
                                    now=r.now, tz=tz, greet=s.greetings, alert_key=(r.alert or {}).get("key"),
                                    written=r.written)
    out = ann.Wording(said.text, said.speech, said.activity_id, said.written) if said else None
    if same and out:
        _said[same] = (r.now, out)
    return out


async def pronounce(text: str) -> str | None:
    async with database.session() as session:
        return await engine.pronounce(session, text) if await _state(session) is not None else None


async def spoken(activity_id: uuid.UUID) -> None:
    async with database.session() as session:
        await engine.mark_spoken(session, activity_id, ha_cache.now())


ann.register_wording(reword, pronounce, spoken)


# ---- occasions that are not alerts ----------------------------------------------------------------------------------
SHORE_CONFIRM = timedelta(minutes=2)  # a flicker or one odd reading is not news
SHORE_FORGET = timedelta(minutes=15)  # after a longer gap in readings the change is old news
MORNING_WINDOW = timedelta(minutes=30)


async def _remember(session: AsyncSession, key: str, value: dict, now: datetime) -> None:
    row = await session.get(AtlasState, key)
    if row is None:
        session.add(AtlasState(key=key, value=value, at=now))
    else:
        row.value, row.at = value, now


async def _speakers(registry) -> list[str]:
    return [d.key for d in ann.settings_from(registry).destinations if d.enabled and d.voice == voices.ATLAS]


async def check_shore_power(session: AsyncSession, registry, now: datetime) -> str | None:
    """Follow the inverter's AC input. Returns the event to announce when a change has lasted SHORE_CONFIRM. Commits."""
    on = await ctx.shore_power(session, registry)
    if on is None:
        return None
    row = await session.get(AtlasState, "shore_power")
    v = dict(row.value) if row else {}
    event = None
    if "on" not in v or now - row.at > SHORE_FORGET:
        v = {"on": on}  # first look, or the readings were gone for long: just remember
    elif on == v["on"]:
        v = {"on": on}
    elif not v.get("since"):
        v["since"] = now.isoformat()
    elif now - datetime.fromisoformat(v["since"]) >= SHORE_CONFIRM:
        v = {"on": on}
        event = "power.shore_restored" if on else "power.shore_lost"
    await _remember(session, "shore_power", v, now)
    await session.commit()
    return event


async def morning_due(session: AsyncSession, registry, s: AtlasSettings, now: datetime) -> bool:
    """Once a day, within half an hour after the set time. Commits."""
    local = now.astimezone(await ann.local_tz(session, registry))
    h, m = map(int, s.morning_time.split(":"))
    due = local.replace(hour=h, minute=m, second=0, microsecond=0)
    if not due <= local < due + MORNING_WINDOW:
        return False
    row = await session.get(AtlasState, "morning")
    if row is not None and row.value.get("day") == local.date().isoformat():
        return False
    await _remember(session, "morning", {"day": local.date().isoformat()}, now)
    await session.commit()
    return True


_ORIGINAL = {"power.shore_lost": ("Shore power stopped.", "warning"), "power.shore_restored": ("Shore power is back.", "info"),
             "greeting.morning": ("Good morning.", "info")}


async def occasions(session: AsyncSession, registry, now: datetime) -> list[str]:
    s = settings_from(registry)
    if not registry.is_enabled(ann.MODULE):
        return []
    events = []
    if s.shore_power and (e := await check_shore_power(session, registry, now)):
        events.append(e)
    if s.morning and await morning_due(session, registry, s, now):
        events.append("greeting.morning")
    if events and (keys := await _speakers(registry)):
        for e in events:
            text, severity = _ORIGINAL[e]
            await ann.queue_text(session, text, keys, kind="manual", severity=severity, event_id=e, now=now)
    return events


_pruned = {"day": ""}


async def minute_job(c: JobContext) -> None:
    now = ha_cache.now()
    async with database.session() as session:
        await engine.ensure_library(session)
        await occasions(session, c.registry, now)
        await chat.prune(session, settings_from(c.registry).chat_history_days, now)
        if _pruned["day"] != ai.day_of(now):
            _pruned["day"] = ai.day_of(now)
            await session.execute(delete(Activity).where(Activity.at < now - timedelta(days=settings_from(c.registry).history_days)))
            await session.commit()


async def ai_job(c: JobContext) -> None:
    async with database.session() as session:
        s = await _full_settings(session, c.registry)
    await ai.background(s)


# ---- API -----------------------------------------------------------------------------------------------------------
router = APIRouter(prefix="/api/atlas", tags=["atlas"])
Admin = Depends(require_role(Role.admin))


def _bad(code: str, message: str, status: int = 400) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})


def _reg(request: Request):
    ann._registry_ref["registry"] = request.app.state.registry
    return request.app.state.registry


@router.get("/status")
async def status(request: Request, _: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    """The overview: is the personality really in use, and what waits for an admin."""
    reg = _reg(request)
    await engine.ensure_library(db)
    s, a = settings_from(reg), ann.settings_from(reg)
    counts = dict((await db.execute(select(Template.status, func.count()).group_by(Template.status))).all())
    speakers = [d.name for d in a.destinations if d.enabled and d.voice == voices.ATLAS]
    problem = None
    if not reg.is_enabled(ann.MODULE):
        problem = "The Announcements module is turned off, so nothing is spoken."
    elif not voices.PROVIDERS[voices.ATLAS].available():
        problem = "Atlas's voice is turned off on the server (RVCC_ATLAS_ENABLED)."
    elif not a.atlas_enabled:
        problem = "“Use Atlas” is off under Voice and playback, so Piper says the original words."
    elif not speakers:
        problem = "No speaker uses Atlas's voice yet. Choose it for a speaker under Modules › Announcements."
    elif not a.atlas_routine:
        problem = "Atlas only speaks typed messages now. Turn on “Also for info alerts, warnings and automations” under Voice and playback."
    last = (await db.execute(select(Activity).where(Activity.spoken_at.is_not(None)).order_by(Activity.at.desc()).limit(1))).scalar_one_or_none()
    return {"active": s.personality and problem is None, "problem": problem, "speakers": speakers,
            "templates": {"approved": counts.get("approved", 0), "pending": counts.get("pending", 0), "rejected": counts.get("rejected", 0)},
            "family": await db.scalar(select(func.count()).select_from(FamilyMember)),
            "last_spoken": {"at": last.spoken_at, "text": last.text} if last else None,
            "languages": LANGUAGES, "speakable_languages": SPEAKABLE_LANGUAGES}


@router.get("/context")
async def get_context(request: Request, _: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    """What Atlas knows right now, for the settings page."""
    reg = _reg(request)
    c = await ctx.gather(db, reg, ha_cache.now(), await ann.local_tz(db, reg), full=True)
    return {"at": c.at, "facts": c.facts, "conditions": [{"id": f, "label": ctx.CONDITIONS[f]} for f in ctx.CONDITIONS if f in c.flags]}


# ---- library
def template_out(t: Template) -> dict:
    spec = spec_for(t.event_id)
    return {"id": str(t.id), "event_id": t.event_id, "category": t.category, "severity": t.severity, "text": t.text,
            "placeholders": t.placeholders, "traits": t.traits, "conditions": t.conditions, "intensity": t.intensity,
            "language": t.language, "enabled": t.enabled, "status": t.status, "source": t.source, "edited": t.edited, "model": t.model,
            "usage_count": t.usage_count, "last_used_at": t.last_used_at, "created_at": t.created_at,
            "example": tpl.fill(t.text, spec.samples()) if spec else None}


@router.get("/events")
async def list_events(_: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    await engine.ensure_library(db)
    n: dict[str, dict[str, int]] = {}
    for event_id, st, on, count in (await db.execute(select(Template.event_id, Template.status, Template.enabled, func.count())
                                                     .group_by(Template.event_id, Template.status, Template.enabled))).all():
        key = "active" if st == "approved" and on else "pending" if st == "pending" else "inactive"
        c = n.setdefault(event_id, {"active": 0, "pending": 0, "inactive": 0})
        c[key] += count
    zero = {"active": 0, "pending": 0, "inactive": 0}

    def out(event_id, spec, **more):
        return {"id": event_id, "category": spec.category, "label": spec.label, "severity": spec.severity, "about": spec.about,
                "placeholders": [{"name": k, "meaning": m, "example": x, "required": k in spec.required}
                                 for k, (m, x) in spec.allowed().items()],
                "counts": n.get(event_id, zero), "builtin": True, "private": False, "seen": None, "last_seen_at": None, **more}

    items = [out(s.id, s) for s in EVENTS.values()]
    for t in (await db.execute(select(EventType).order_by(EventType.last_seen_at.desc()))).scalars():
        if (spec := EVENTS.get(t.parent)) is not None:
            items.append(out(t.id, spec, label=t.label, builtin=False, private=t.private, seen=t.seen, last_seen_at=t.last_seen_at,
                             parent=t.parent))
    return {"categories": CATEGORIES, "conditions": ctx.CONDITIONS, "traits": tpl.TRAITS, "items": items}


@router.get("/templates")
async def list_templates(event_id: str | None = None, status: Literal["approved", "pending", "rejected"] | None = None,
                         _: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    await engine.ensure_library(db)
    q = select(Template)
    if event_id:
        q = q.where(Template.event_id == event_id)
    if status:
        q = q.where(Template.status == status)
    order = case((Template.status == "pending", 0), (Template.status == "approved", 1), else_=2)
    rows = (await db.execute(q.order_by(order, Template.event_id, Template.created_at, Template.builtin_key))).scalars()
    return {"items": [template_out(t) for t in rows]}


class TemplateIn(BaseModel):
    event_id: str = Field(max_length=80)
    text: str = Field(min_length=1, max_length=600)
    intensity: int = Field(50, ge=0, le=100)
    traits: list[Literal["humor", "curiosity", "enthusiasm"]] = Field(default_factory=list, max_length=3)
    conditions: list[str] = Field(default_factory=list, max_length=5)
    enabled: bool = True

    @field_validator("conditions")
    @classmethod
    def _known(cls, v: list[str]) -> list[str]:
        if bad := [c for c in v if c not in ctx.CONDITIONS]:
            raise ValueError(f"Unknown condition {', '.join(bad)}.")
        return list(dict.fromkeys(v))


class TemplatePatch(BaseModel):
    text: str | None = Field(None, min_length=1, max_length=600)
    intensity: int | None = Field(None, ge=0, le=100)
    traits: list[Literal["humor", "curiosity", "enthusiasm"]] | None = Field(None, max_length=3)
    conditions: list[str] | None = Field(None, max_length=5)
    enabled: bool | None = None

    _known = field_validator("conditions")(lambda v: TemplateIn._known(v) if v is not None else v)


async def _spec(db: AsyncSession, event_id: str):
    et = await db.get(EventType, event_id)
    spec = spec_for(event_id, et.parent if et else None)
    if spec is None:
        raise _bad("unknown_event", "There is no such event.", 404)
    return spec


def _check(spec, text: str) -> str:
    text = " ".join(text.split())
    if bad := tpl.problems(spec, text):
        raise _bad("invalid_template", " ".join(bad), 422)
    return text


async def _template(db: AsyncSession, template_id: uuid.UUID) -> Template:
    t = await db.get(Template, template_id)
    if t is None:
        raise _bad("not_found", "That variation no longer exists.", 404)
    return t


async def _done(db: AsyncSession, user: User, what: str, t: Template) -> dict:
    audit.record(db, f"atlas.template_{what}", actor_id=user.id, target=f"atlas:{t.event_id}", detail={"id": str(t.id), "text": t.text[:120]})
    await db.commit()
    await db.refresh(t)
    return template_out(t)


@router.post("/templates", status_code=201)
async def create_template(body: TemplateIn, user: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    spec = await _spec(db, body.event_id)
    text = _check(spec, body.text)
    t = Template(id=uuid.uuid4(), category=spec.category, severity=spec.severity, placeholders=tpl.used(text), source="custom",
                 status="approved", **{**body.model_dump(), "text": text})
    db.add(t)
    return await _done(db, user, "created", t)


@router.patch("/templates/{template_id}")
async def edit_template(template_id: uuid.UUID, body: TemplatePatch, user: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    t = await _template(db, template_id)
    ch = body.model_dump(exclude_none=True)
    if "text" in ch:
        ch["text"] = _check(await _spec(db, t.event_id), ch["text"])
        t.placeholders = tpl.used(ch["text"])
    if any(k != "enabled" and getattr(t, k) != v for k, v in ch.items()):
        t.edited = True
    for k, v in ch.items():
        setattr(t, k, v)
    return await _done(db, user, "edited", t)


class ReviewIn(BaseModel):
    approve: bool


@router.post("/templates/{template_id}/review")
async def review(template_id: uuid.UUID, body: ReviewIn, user: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    t = await _template(db, template_id)
    if t.source != "ai":
        raise _bad("not_generated", "Only generated variations are approved or rejected. Turn this one off instead.", 409)
    if body.approve:
        _check(await _spec(db, t.event_id), t.text)
    t.status = "approved" if body.approve else "rejected"
    return await _done(db, user, "approved" if body.approve else "rejected", t)


@router.delete("/templates/{template_id}", status_code=204)
async def delete_template(template_id: uuid.UUID, user: User = Admin, db: AsyncSession = Depends(get_db)) -> None:
    t = await _template(db, template_id)
    if t.builtin_key is not None:
        raise _bad("builtin", "Built-in variations can be turned off, not deleted.", 409)
    audit.record(db, "atlas.template_deleted", actor_id=user.id, target=f"atlas:{t.event_id}", detail={"text": t.text[:120]})
    await db.delete(t)
    await db.commit()


class RestoreIn(BaseModel):
    template_id: uuid.UUID | None = None  # empty = every built-in variation


@router.post("/templates/restore")
async def restore(body: RestoreIn, user: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    await engine.ensure_library(db)
    n = await engine.restore(db, body.template_id)
    audit.record(db, "atlas.templates_restored", actor_id=user.id, target=MODULE, detail={"changed": n})
    await db.commit()
    return {"restored": n}


class PreviewIn(BaseModel):
    event_id: str = Field(max_length=80)
    text: str = Field(max_length=600)


@router.post("/preview")
async def preview(body: PreviewIn, _: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    """The text with example values, and what is wrong with it. Nothing is stored or spoken."""
    spec = await _spec(db, body.event_id)
    text = " ".join(body.text.split())
    return {"text": tpl.fill(text, spec.samples()), "problems": tpl.problems(spec, text)}


class ListenIn(PreviewIn):
    destination: str | None = Field(None, max_length=32)


@router.post("/listen", status_code=202)
async def listen(body: ListenIn, request: Request, user: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    """Say the text with example values on one speaker, as a test."""
    reg = _reg(request)
    spec = await _spec(db, body.event_id)
    text = tpl.fill(_check(spec, body.text), spec.samples())
    if not reg.is_enabled(ann.MODULE):
        raise _bad("announcements_off", "Turn on the Announcements module first.")
    s = ann.settings_from(reg)
    dest = s.destination(body.destination) if body.destination else next((d for d in s.destinations if d.voice == voices.ATLAS), None)
    if dest is None:
        raise _bad("no_destination", "No speaker uses Atlas's voice yet.")
    now = ha_cache.now()
    d = ann._new("test", dest, "info", text, now, by=user.id)
    d.speech_text = await engine.pronounce(db, text)
    await ann.enqueue(db, s, d, now)
    audit.record(db, "atlas.listen", actor_id=user.id, target=f"{ann.MODULE}:{dest.key}")
    return {"deliveries": await ann._queue_now(db, reg, [d]), "note": ann.ACCEPTED_NOTE}


# ---- family
class MemberIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    spoken_name: str = Field("", max_length=60)
    pronunciation: str = Field("", max_length=80)
    role: Literal["adult", "child", "pet"] = "adult"
    relationship: str = Field("", max_length=60)
    language: Literal["en", "pl"] = "en"
    address_by_name: bool = True
    user_id: uuid.UUID | None = None  # the account this person signs in with

    @field_validator("name", "spoken_name", "pronunciation", "relationship")
    @classmethod
    def _clean(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v.isprintable() or re.search(r"[{}<>]", v):
            raise ValueError("Use letters, spaces and normal punctuation only.")
        return v

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not v:
            raise ValueError("Enter a name.")
        return v


def member_out(m: FamilyMember) -> dict:
    return {"id": str(m.id), "name": m.name, "spoken_name": m.spoken_name, "pronunciation": m.pronunciation, "role": m.role,
            "relationship": m.relationship, "language": m.language, "address_by_name": bool((m.preferences or {}).get("address_by_name", True)),
            "user_id": str(m.user_id) if m.user_id else None}


async def _family(db: AsyncSession) -> list[FamilyMember]:
    return list((await db.execute(select(FamilyMember).order_by(FamilyMember.position, FamilyMember.created_at))).scalars())


async def _apply(db: AsyncSession, m: FamilyMember, body: MemberIn) -> None:
    if body.user_id is not None:
        if await db.get(User, body.user_id) is None:
            raise _bad("not_found", "That account no longer exists.", 404)
        with db.no_autoflush:  # the account moves here from any other profile
            await db.execute(update(FamilyMember).where(FamilyMember.user_id == body.user_id, FamilyMember.id != m.id).values(user_id=None))
    m.user_id = body.user_id
    for k in ("name", "spoken_name", "pronunciation", "role", "relationship", "language"):
        setattr(m, k, getattr(body, k))
    m.preferences = {**(m.preferences or {}), "address_by_name": body.address_by_name}


@router.get("/family")
async def family(_: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    return {"items": [member_out(m) for m in await _family(db)]}


async def _save_family(db: AsyncSession, user: User, what: str, name: str) -> dict:
    audit.record(db, f"atlas.family_{what}", actor_id=user.id, target=MODULE, detail={"name": name})
    await db.commit()
    return {"items": [member_out(m) for m in await _family(db)]}


@router.post("/family", status_code=201)
async def add_member(body: MemberIn, user: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    last = await db.scalar(select(func.max(FamilyMember.position)))
    m = FamilyMember(id=uuid.uuid4(), position=(last if last is not None else -1) + 1)
    await _apply(db, m, body)
    db.add(m)
    return await _save_family(db, user, "added", m.name)


async def _member(db: AsyncSession, member_id: uuid.UUID) -> FamilyMember:
    m = await db.get(FamilyMember, member_id)
    if m is None:
        raise _bad("not_found", "That profile no longer exists.", 404)
    return m


@router.put("/family/{member_id}")
async def edit_member(member_id: uuid.UUID, body: MemberIn, user: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    m = await _member(db, member_id)
    await _apply(db, m, body)
    return await _save_family(db, user, "edited", m.name)


@router.delete("/family/{member_id}")
async def remove_member(member_id: uuid.UUID, user: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    m = await _member(db, member_id)
    await db.delete(m)
    return await _save_family(db, user, "removed", m.name)


# ---- family messages ("Dinner is ready")
@router.get("/family-messages")
async def family_messages(request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    s = ann.settings_from(_reg(request))
    allowed = role_at_least(user.role, Role(s.manual_role))
    return {"can_send": allowed, "messages": [{"id": k, "label": EVENTS[k].label} for k in FAMILY_PLAIN] if allowed else [],
            "people": [{"id": str(m.id), "name": m.name, "role": m.role} for m in await _family(db)] if allowed else []}


class FamilyMessageIn(BaseModel):
    message: str = Field(max_length=80)
    people: list[uuid.UUID] = Field(default_factory=list, max_length=20)  # empty = everybody
    destinations: list[str] = Field(default_factory=list, max_length=20)


@router.post("/family-messages", status_code=202)
async def send_family_message(body: FamilyMessageIn, request: Request, user: User = Depends(current_user),
                              db: AsyncSession = Depends(get_db)) -> dict:
    """Call people in Atlas's words. Other speakers say it plainly. Asked for by a person, so quiet hours don't apply."""
    reg = _reg(request)
    if not reg.is_enabled(ann.MODULE):
        raise _bad("announcements_off", "Turn on the Announcements module first.")
    s, own = ann.settings_from(reg), settings_from(reg)
    if not role_at_least(user.role, Role(s.manual_role)):
        raise HTTPException(403, detail={"code": "forbidden", "required_role": s.manual_role})
    if body.message not in FAMILY_PLAIN:
        raise _bad("unknown_event", "There is no such message.", 404)
    dests = [d for d in s.destinations if d.enabled and (not body.destinations or d.key in body.destinations)]
    if not dests:
        raise _bad("no_destination", "No such speaker is turned on.")
    everybody = "Humans" if own.humans else "Everybody"
    people = [m for m in await _family(db) if m.id in body.people]
    by_name = [m.said for m in people if own.family_names == "contextual" and (m.preferences or {}).get("address_by_name", True)]
    names = ". ".join(by_name) if people and len(by_name) == len(people) else everybody
    plain = f"{names}. {FAMILY_PLAIN[body.message]}"
    now = ha_cache.now()
    said = None
    if own.personality and s.atlas_enabled and any(d.voice == voices.ATLAS for d in dests):
        said = await engine.compose(db, reg, own.style(), Found(body.message, EVENTS[body.message]), {"names": names}, kind="family",
                                    severity="info", original=plain, now=now, tz=await ann.local_tz(db, reg))
    speech = await engine.pronounce(db, plain)
    out = []
    for dest in dests:
        d = ann._new("manual", dest, "info", plain, now, by=user.id)
        if dest.voice == voices.ATLAS and said is not None:
            d.original_message, d.message, d.speech_text, d.wording_id = plain, said.text, said.speech, said.activity_id
        elif dest.voice == voices.ATLAS:
            d.speech_text = speech
        out.append(await ann.enqueue(db, s, d, now))
    audit.record(db, "atlas.family_message", actor_id=user.id, target=MODULE, detail={"message": body.message})
    return {"deliveries": await ann._queue_now(db, reg, out), "note": ann.ACCEPTED_NOTE}


# ---- activity
@router.get("/activity")
async def activity(limit: int = Query(100, ge=1, le=500), _: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    """What Atlas chose to say, with the variation, the original words and what happened on each speaker."""
    rows = (await db.execute(select(Activity, Template.text).outerjoin(Template, Template.id == Activity.template_id)
                             .order_by(Activity.at.desc()).limit(limit))).all()
    by: dict[uuid.UUID, list[dict]] = {}
    for d in (await db.execute(select(Delivery).where(Delivery.wording_id.in_([a.id for a, _t in rows])))).scalars():
        by.setdefault(d.wording_id, []).append({"destination": d.destination_name, "status": d.status, "voice": d.voice_used, "detail": d.detail})
    labels = {t.id: t.label for t in (await db.execute(select(EventType))).scalars()}
    return {"items": [{"id": str(a.id), "at": a.at, "event_id": a.event_id,
                       "event": EVENTS[a.event_id].label if a.event_id in EVENTS else labels.get(a.event_id, a.event_id),
                       "kind": a.kind, "severity": a.severity, "text": a.text, "original": a.original, "template": t,
                       "template_id": str(a.template_id) if a.template_id else None, "greeting": a.greeting,
                       "spoken_at": a.spoken_at, "deliveries": by.get(a.id, [])} for a, t in rows]}


# ---- intelligence
@router.get("/intelligence")
async def intelligence(request: Request, _: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    """Budget, usage and why generation is or isn't possible. Never the key."""
    s = await _full_settings(db, _reg(request))
    now = ha_cache.now()
    month = ai.month_of(now)
    spent, budget = float(await ai.spent(db, month)), s.ai_monthly_budget_usd
    why = await ai.blocked(db, s, now)
    amount = func.coalesce(AIRequest.cost_usd, AIRequest.reserved_usd)
    models = (await db.execute(select(AIRequest.model, func.count(), func.sum(amount), func.coalesce(func.sum(AIRequest.input_tokens), 0),
                                      func.coalesce(func.sum(AIRequest.output_tokens), 0), func.sum(AIRequest.templates))
                               .where(AIRequest.month == month).group_by(AIRequest.model).order_by(func.sum(amount).desc()))).all()
    requests = (await db.execute(select(AIRequest).order_by(AIRequest.at.desc()).limit(20))).scalars().all()
    price = ai.price(s, s.ai_model)
    labels = {**{t.id: t.label for t in (await db.execute(select(EventType))).scalars()}, **{e.id: e.label for e in EVENTS.values()}}
    return {
        "enabled": s.ai_enabled, "ready": why is None, "blocked": {"code": why.code, "message": str(why)} if why else None,
        "key_source": ai.api_key(s)[1], "model": s.ai_model,
        "price": {"input": float(price[0]), "output": float(price[1]), "own": s.ai_model in s.ai_prices} if price else None,
        "known_models": [{"id": m, "input": p[0], "output": p[1]} for m, p in ai.PRICES.items()], "prices_as_of": ai.PRICES_AS_OF,
        "month": month, "budget_usd": budget, "spent_usd": round(spent, 6), "remaining_usd": round(max(0.0, budget - spent), 6),
        "requests_month": sum(m[1] for m in models), "requests_today": await ai.requests_on(db, ai.day_of(now)),
        "daily_requests": s.ai_daily_requests,
        "by_model": [{"model": m, "requests": n, "cost_usd": float(c), "input_tokens": i, "output_tokens": o, "templates": t}
                     for m, n, c, i, o, t in models],
        "generated_templates": await db.scalar(select(func.count()).select_from(Template).where(Template.source == "ai")),
        "pending": await db.scalar(select(func.count()).select_from(Template).where(Template.status == "pending")),
        "last_success_at": await db.scalar(select(func.max(AIRequest.finished_at)).where(AIRequest.status == "done", AIRequest.templates > 0)),
        "requests": [{"id": str(r.id), "at": r.at, "model": r.model, "event": labels.get(r.event_id, r.event_id), "trigger": r.trigger, "status": r.status,
                      "cost_usd": float(r.cost_usd if r.cost_usd is not None else r.reserved_usd), "exact": r.cost_usd is not None,
                      "templates": r.templates, "error": r.error} for r in requests]}


@router.post("/intelligence/test")
async def test_openai(request: Request, user: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    """Check the key and the model. Generates nothing and costs nothing."""
    s = await _full_settings(db, _reg(request))
    key, _source = ai.api_key(s)
    audit.record(db, "atlas.openai_test", actor_id=user.id, target=MODULE)
    await db.commit()
    if key is None:
        return {"ok": False, "detail": "There is no OpenAI API key."}
    try:
        await openai.check(api_key=key, model=s.ai_model)
    except openai.OpenAIError as exc:
        return {"ok": False, "detail": str(exc)}
    return {"ok": True, "detail": f"OpenAI accepts the key and knows {s.ai_model}. This check costs nothing."}


class GenerateIn(BaseModel):
    event_id: str = Field(max_length=80)
    count: int = Field(ai.MAX_VARIATIONS, ge=1, le=ai.MAX_VARIATIONS)
    description: str | None = Field(None, max_length=300)


@router.post("/templates/generate")
async def generate(body: GenerateIn, request: Request, user: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    """Ask OpenAI for more variations now. They wait for approval."""
    s = await _full_settings(db, _reg(request))
    audit.record(db, "atlas.generate", actor_id=user.id, target=f"atlas:{body.event_id}", detail={"count": body.count, "model": s.ai_model})
    await db.commit()
    try:
        r = await ai.generate(s, body.event_id, body.count, description=(body.description or "").strip() or None)
    except ai.Blocked as exc:
        raise _bad(exc.code, str(exc), 409) from None
    except openai.OpenAIError as exc:
        raise _bad("openai", str(exc), 502) from None
    return {"created": [template_out(t) for t in r.created], "rejected": r.rejected}


from . import chat  # noqa: E402  (it uses the settings above)

router.include_router(chat.router)

manifest = ModuleManifest(
    id=MODULE, name="Atlas", version="0.1.0",
    description="Atlas's personality for announcements on speakers that use his voice: a library of approved phrases with current "
                "readings, a microphone button for questions about the RV, family profiles and optional phrase generation with OpenAI within a budget. Works without the internet. "
                "Critical alerts always keep their original words.",
    settings_model=AtlasSettings, router=router,
    jobs=[JobSpec(name="minute", interval_seconds=60, run=minute_job), JobSpec(name="generate", interval_seconds=300, run=ai_job)],
)
