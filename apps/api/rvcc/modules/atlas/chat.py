"""Talking to Atlas: recordings in, answers out, for the person who is signed in.

A question goes through four steps, and a person can stop after each one:
1. /chat/transcribe turns a recording into text (our own offline service). The recording is never stored.
2. /chat/ask works out the topics (providers.py) and answers from live readings (answers.py), plus a short remark.
3. /chat/turns/{id}/audio is that answer in Atlas's voice, for the device that asked.
4. /chat/turns/{id}/say sends it to a speaker instead, through the Announcements queue like any typed message.

Reading only, with one exception: the stair lights (stairs.py). A request to operate anything else is declined.

Privacy: questions, answers and recordings are never logged. A conversation lives in memory for half an hour. It is
written to the database only when an admin sets how many days to keep it, and only its owner can read or delete it.
"""

import asyncio
import logging
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

import rvcc.modules.atlas as own
from rvcc.adapters import stt
from rvcc.core import audit
from rvcc.core.deps import current_user, require_role
from rvcc.core.models import Role, User, role_at_least
from rvcc.db import get_db
from rvcc.modules import announcements as ann
from rvcc.modules.announcements import voices
from rvcc.modules.homeassistant import cache as ha_cache

from . import answers, engine, providers, speech
from . import templates as tpl
from .intents import Intent
from .models import ChatTurn, FamilyMember

log = logging.getLogger("rvcc.atlas.chat")

MAX_SECONDS = 30
MAX_QUESTION = 300
UPLOAD_SECONDS = 40.0
IDLE = timedelta(minutes=30)
MAX_TURNS = 40
MAX_CONVERSATIONS = 200
SMALL_TALK = {"hello": "answer.hello", "thanks": "answer.thanks", "who": "answer.who", "help": "answer.help", "control": "answer.control"}


# ---- conversations --------------------------------------------------------------------------------------------------
@dataclass
class Turn:
    id: uuid.UUID
    at: datetime
    question: str
    answer: str
    facts: list[dict]
    source: str  # voice or typed

    def out(self) -> dict:
        return {"id": str(self.id), "at": self.at, "question": self.question, "answer": self.answer, "facts": self.facts, "source": self.source}


@dataclass
class Conversation:
    id: uuid.UUID
    user_id: uuid.UUID
    touched: datetime
    turns: list[Turn] = field(default_factory=list)
    last: list[Intent] = field(default_factory=list)
    room: tuple[str, float] | None = None
    remarked: bool = False  # the last answer ended with a remark
    used: list[uuid.UUID] = field(default_factory=list)  # templates, newest first


_conversations: dict[uuid.UUID, Conversation] = {}


def _tidy(now: datetime) -> None:
    for k in [k for k, c in _conversations.items() if now - c.touched > IDLE]:
        del _conversations[k]
    while len(_conversations) >= MAX_CONVERSATIONS:
        del _conversations[min(_conversations, key=lambda k: _conversations[k].touched)]


def _conversation(user: User, wanted: uuid.UUID | None, now: datetime) -> Conversation:
    """The person's own running conversation, or a new one."""
    _tidy(now)
    c = _conversations.get(wanted) if wanted else None
    if c is None or c.user_id != user.id:
        c = Conversation(uuid.uuid4(), user.id, now)
        _conversations[c.id] = c
    c.touched = now
    return c


# ---- limits ---------------------------------------------------------------------------------------------------------
_calls: dict[tuple[uuid.UUID, str], deque[float]] = {}
_recording: set[uuid.UUID] = set()  # people whose recording is being transcribed right now


def _limit(user: User, what: str, per_minute: int) -> None:
    now = time.monotonic()
    if len(_calls) > 500:
        for k in [k for k, q in _calls.items() if not q or now - q[-1] > 60]:
            del _calls[k]
    q = _calls.setdefault((user.id, what), deque())
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= per_minute:
        wait = max(1, round(60 - (now - q[0])))
        raise HTTPException(429, detail={"code": "too_many", "message": f"That was a lot of questions. Try again in {wait} seconds."},
                            headers={"Retry-After": str(wait)})
    q.append(now)


# ---- who may do what ------------------------------------------------------------------------------------------------
Admin = Depends(require_role(Role.admin))
router = APIRouter(prefix="/chat")


def _bad(code: str, message: str, status: int = 400) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})


def _allowed(s, user: User) -> bool:
    return s.chat_enabled and role_at_least(user.role, Role(s.chat_role))


async def talker(request: Request, user: User = Depends(current_user)) -> User:
    s = own.settings_from(own._reg(request))
    if not s.chat_enabled:
        raise _bad("chat_off", "Talking to Atlas is turned off.", 403)
    if not role_at_least(user.role, Role(s.chat_role)):
        raise HTTPException(403, detail={"code": "forbidden", "required_role": s.chat_role})
    return user


Talker = Depends(talker)


# ---- speech recognition ---------------------------------------------------------------------------------------------
_health: dict = {"at": float("-inf"), "value": None}
_health_lock = asyncio.Lock()
HEALTH_SECONDS = 10.0


async def health(fresh: bool = False) -> dict:
    """The service's own report, or {"ready": False, "reason": ...}. Asked at most every few seconds."""
    async with _health_lock:
        if fresh or time.monotonic() - _health["at"] > HEALTH_SECONDS:
            if not stt.configured():
                value = {"ready": False, "reason": "not_configured"}
            else:
                try:
                    value = await stt.STTClient().health()
                    if not value["ready"]:
                        value["reason"] = "not_ready"
                except stt.STTError as exc:
                    value = {"ready": False, "reason": exc.reason}
            _health.update(at=time.monotonic(), value=value)
        return _health["value"]


async def _read(request: Request) -> bytes:
    """The recording, at most MAX_AUDIO_BYTES and within UPLOAD_SECONDS."""
    too_big = _bad("too_long", stt.REASONS["too_long"], 413)
    try:
        if int(request.headers.get("content-length") or 0) > stt.MAX_AUDIO_BYTES:
            raise too_big
    except ValueError:
        raise _bad("bad_request", "That request can't be read.") from None
    body = bytearray()
    try:
        async with asyncio.timeout(UPLOAD_SECONDS):
            async for chunk in request.stream():
                body += chunk
                if len(body) > stt.MAX_AUDIO_BYTES:
                    raise too_big
    except TimeoutError:
        raise _bad("upload_timeout", "Sending the recording took too long. The connection is slow.", 408) from None
    return bytes(body)


_STATUS = {"not_configured": 503, "offline": 503, "not_ready": 503, "unauthorized": 503, "busy": 429, "timeout": 504, "too_long": 413,
           "bad_audio": 422, "invalid_response": 502, "server_error": 502}


@router.post("/transcribe")
async def transcribe(request: Request, language: Literal["auto", "en", "pl"] | None = Query(None), user: User = Talker,
                     db: AsyncSession = Depends(get_db)) -> dict:
    """Text for one recording (the request's body, audio/*). It answers nothing and keeps nothing."""
    s = own.settings_from(own._reg(request))
    if not s.stt_enabled:
        raise _bad("stt_off", "Speech recognition is turned off. You can type your question.", 403)
    kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if not kind.startswith(("audio/", "video/")):  # some browsers call a sound-only WebM or MP4 "video"
        raise _bad("unsupported_format", "Send a sound recording.", 415)
    if user.id in _recording:
        raise _bad("busy", "Your last recording is still being recognized.", 429)
    _limit(user, "transcribe", s.chat_per_minute)
    await db.commit()  # give the database connection back while the recording is uploaded and recognized
    _recording.add(user.id)
    try:
        audio = await _read(request)
        if not audio:
            raise _bad("bad_audio", stt.REASONS["bad_audio"], 422)
        t = await stt.STTClient().transcribe(audio, language or s.stt_language)
    except stt.STTError as exc:
        _health["at"] = float("-inf")
        log.warning("speech recognition failed: %s", exc.reason)
        raise _bad(exc.reason, str(exc), _STATUS[exc.reason]) from None
    finally:
        _recording.discard(user.id)
    return {"text": t.text, "language": t.language, "duration_seconds": round(t.duration_seconds, 2),
            "processing_seconds": round(t.processing_seconds, 2)}


# ---- asking ---------------------------------------------------------------------------------------------------------
async def _profile(session: AsyncSession, user: User) -> FamilyMember | None:
    """The family profile of the person who is signed in: linked by an admin, or with the same name."""
    rows = (await session.execute(select(FamilyMember).where(FamilyMember.role != "pet"))).scalars().all()
    linked = next((m for m in rows if m.user_id == user.id), None)
    same = [m for m in rows if m.user_id is None and user.display_name.strip().casefold() in (m.name.casefold(), m.said.casefold())]
    return linked or (same[0] if len(same) == 1 else None)


async def _line(session: AsyncSession, c: Conversation, style: tpl.Style, event_id: str, *, optional: bool) -> str | None:
    """A line from the library that fits the settings. optional: nothing when only plain ones are allowed."""
    top = tpl.cap(style, answers_severity(event_id), 0, False)
    if optional and top <= tpl.PLAIN:
        return None
    rows = [t for t in await engine.candidates(session, event_id) if tpl.usable(t, style, top, {}, set())]
    recent = [t.answer for t in c.turns[-4:]]
    t = engine.choose(rows, c.used[:3], style, top, recent)
    if t is None:
        return None
    c.used = [t.id, *c.used][:12]
    return tpl.fill(t.text, {})


def answers_severity(event_id: str) -> str:
    return own.EVENTS[event_id].severity


async def reply(session: AsyncSession, registry, user: User, c: Conversation, question: str, now: datetime) -> tuple[str, list[dict]]:
    """The answer and its facts for the screen. Remembers in c what a follow-up needs."""
    s = own.settings_from(registry)
    style = s.style() if s.personality else tpl.Style(0, "off", "off", "off", s.humans)
    await engine.ensure_library(session)
    q = providers.Question(question, c.last, await answers.equipment_names(session, registry))
    topics = await providers.PROVIDERS["local"].understand(q)
    live = [i for i in topics if i.kind in answers.ANSWERS]
    if not live:
        event = SMALL_TALK.get(topics[0].kind if topics else "", "answer.unknown")
        c.remarked = False
        text = await _line(session, c, style, event, optional=False)
        return text or "I can't answer that.", []
    ask = answers.Ask(session, registry, user, now, await ann.local_tz(session, registry), c.room)
    parts = [await answers.answer(ask, i) for i in live]
    remark = None
    events = [p.event for p in parts if p.event]
    event = next((e for e in events if answers_severity(e) == "warning"), None)
    if event is None and all(p.known for p in parts):
        event = next((e for e in events if e != "answer.good"), None) or (events[0] if events and not c.remarked else None)
    if event:
        remark = await _line(session, c, style, event, optional=True)
    c.remarked, c.last = remark is not None, live
    c.room = next((p.room for p in parts if p.room), None)
    said = [p.text for p in parts] + ([remark] if remark else [])
    if not c.turns and s.family_names == "contextual" and s.personality:
        m = await _profile(session, user)
        if m is not None and (m.preferences or {}).get("address_by_name", True):
            said.insert(0, f"{m.said}.")
    return " ".join(said), [f for p in parts for f in p.facts]


class AskIn(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_QUESTION)
    conversation: uuid.UUID | None = None
    source: Literal["voice", "typed"] = "typed"

    @field_validator("text")
    @classmethod
    def _clean(cls, v: str) -> str:
        v = " ".join("".join(ch if ch.isprintable() else " " for ch in v).split())
        if not v:
            raise ValueError("Ask something.")
        return v


@router.post("/ask")
async def ask(body: AskIn, request: Request, user: User = Talker, db: AsyncSession = Depends(get_db)) -> dict:
    reg = own._reg(request)
    s = own.settings_from(reg)
    _limit(user, "ask", s.chat_per_minute)
    now = ha_cache.now()
    c = _conversation(user, body.conversation, now)
    user_id = user.id
    text, facts = await reply(db, reg, user, c, body.text, now)
    t = Turn(uuid.uuid4(), now, body.text, text, facts, body.source)
    c.turns = [*c.turns, t][-MAX_TURNS:]
    if s.chat_history_days > 0:
        db.add(ChatTurn(id=t.id, user_id=user_id, conversation_id=c.id, at=now, question=t.question, answer=t.answer, facts=facts,
                        source=t.source))
        await db.commit()
    return {"conversation": str(c.id), "turn": t.out()}


# ---- hearing --------------------------------------------------------------------------------------------------------
async def _answer_of(db: AsyncSession, user: User, turn_id: uuid.UUID) -> str:
    """The text of the person's own answer. Somebody else's does not exist for them."""
    for c in _conversations.values():
        if c.user_id == user.id and (t := next((t for t in c.turns if t.id == turn_id), None)):
            return t.answer
    row = await db.get(ChatTurn, turn_id)
    if row is None or row.user_id != user.id:
        raise _bad("not_found", "That answer is no longer here. Please ask again.", 404)
    return row.answer


async def _pieces(db: AsyncSession, text: str) -> list[str]:
    return [await engine.pronounce(db, p) or p for p in speech.split(text)]


def _sound(wav: bytes) -> Response:
    return Response(wav, media_type="audio/wav", headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.get("/turns/{turn_id}/audio")
async def audio(turn_id: uuid.UUID, user: User = Talker, db: AsyncSession = Depends(get_db)) -> Response:
    """The answer in Atlas's voice, as sound. Never an address of another server."""
    _limit(user, "audio", 30)
    pieces = await _pieces(db, await _answer_of(db, user, turn_id))
    await db.commit()
    try:
        return _sound(await speech.say(pieces))
    except speech.SpeechError as exc:
        raise _bad("no_voice", str(exc), 503) from None


def _speakers(reg, user: User) -> list[ann.Destination]:
    """The speakers this person may use, by the rules of the Announcements module."""
    if not reg.is_enabled(ann.MODULE):
        return []
    a = ann.settings_from(reg)
    return [d for d in a.destinations if d.enabled] if role_at_least(user.role, Role(a.manual_role)) else []


class SayIn(BaseModel):
    destination: str = Field(max_length=32)


@router.post("/turns/{turn_id}/say", status_code=202)
async def say(turn_id: uuid.UUID, body: SayIn, request: Request, user: User = Talker, db: AsyncSession = Depends(get_db)) -> dict:
    """The answer on a speaker. It waits in the same queue as every announcement, so critical alerts go first."""
    reg = own._reg(request)
    dest = next((d for d in _speakers(reg, user) if d.key == body.destination), None)
    if dest is None:
        raise _bad("no_destination", "You can't use that speaker.", 403)
    _limit(user, "say", 10)
    text = await _answer_of(db, user, turn_id)
    a, now, out = ann.settings_from(reg), ha_cache.now(), []
    for i, piece in enumerate(speech.split(text)):
        d = ann._new("manual", dest, "info", piece, now + timedelta(milliseconds=i), by=user.id)
        if dest.voice == voices.ATLAS:
            d.speech_text = await engine.pronounce(db, piece)
        out.append(await ann.enqueue(db, a, d, now))
    audit.record(db, "atlas.answer_on_speaker", actor_id=user.id, target=f"{ann.MODULE}:{dest.key}")
    done = await ann._queue_now(db, reg, out)
    failed = next((d for d in done if d["status"] in ("failed", "skipped", "expired")), None)
    if failed:
        raise _bad("speaker", failed["detail"] or f"{dest.name} could not play it.", 502)
    return {"destination": dest.name}


# ---- the button and the history ---------------------------------------------------------------------------------------
@router.get("/config")
async def config(request: Request, user: User = Depends(current_user)) -> dict:
    """What the button and the conversation screen need. Asked by every signed-in browser, so it is never refused."""
    reg = own._reg(request)
    s = own.settings_from(reg)
    if not _allowed(s, user):
        return {"allowed": False}
    h = await health() if s.stt_enabled else {"ready": False, "reason": None}
    listening = "Speech recognition is turned off." if not s.stt_enabled else None if h["ready"] else stt.REASONS[h["reason"]]
    return {"allowed": True, "button": s.chat_button, "on_wall": s.chat_on_wall, "listening": listening is None, "listening_problem": listening,
            "voice": voices.PROVIDERS[voices.ATLAS].available(), "playback": s.chat_playback, "silence": s.silence_sensitivity,
            "max_seconds": MAX_SECONDS, "keeps_days": s.chat_history_days,
            "speakers": [{"key": d.key, "name": d.name} for d in _speakers(reg, user)]}


@router.get("/history")
async def history(request: Request, user: User = Talker, db: AsyncSession = Depends(get_db)) -> dict:
    """The person's own questions, newest last."""
    now = ha_cache.now()
    _tidy(now)
    mine = {t.id: t for c in _conversations.values() if c.user_id == user.id for t in c.turns}
    if own.settings_from(own._reg(request)).chat_history_days > 0:
        for r in (await db.execute(select(ChatTurn).where(ChatTurn.user_id == user.id).order_by(ChatTurn.at.desc()).limit(MAX_TURNS))).scalars():
            mine.setdefault(r.id, Turn(r.id, r.at, r.question, r.answer, r.facts, r.source))
    return {"items": [t.out() for t in sorted(mine.values(), key=lambda t: t.at)[-MAX_TURNS:]]}


@router.delete("/history", status_code=204)
async def forget(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> None:
    """Forget everything this person asked, everywhere."""
    for k in [k for k, c in _conversations.items() if c.user_id == user.id]:
        del _conversations[k]
    await db.execute(delete(ChatTurn).where(ChatTurn.user_id == user.id))
    await db.commit()


async def prune(session: AsyncSession, days: int, now: datetime) -> None:
    """Every minute: forget idle conversations, and stored ones past their time (0 days = all of them). Commits."""
    _tidy(now)
    await session.execute(delete(ChatTurn).where(ChatTurn.at < now - timedelta(days=days)))
    await session.commit()


# ---- for admins -------------------------------------------------------------------------------------------------------
@router.get("/status")
async def status(request: Request, _: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    """Speech recognition, voice and understanding, for the settings page."""
    reg = own._reg(request)
    s = await own._full_settings(db, reg)
    h = dict(await health(fresh=True))
    reason = h.pop("reason", None)
    rows = []
    for p in providers.PROVIDERS.values():
        usable, detail = await p.status(db, s, datetime.now(UTC))
        rows.append({"id": p.id, "label": p.label, "usable": usable, "detail": detail})
    voice = voices.PROVIDERS[voices.ATLAS].available()
    a = ann.settings_from(reg)
    return {"stt": {**h, "problem": stt.REASONS[reason] if reason else None},
            "voice": {"available": voice, "problem": None if voice else "Atlas's voice is turned off on the server (RVCC_ATLAS_ENABLED)."},
            "providers": rows, "speakers": [{"key": d.key, "name": d.name} for d in a.destinations if d.enabled] if reg.is_enabled(ann.MODULE) else []}


VOICE_TEST = "Hello. I am Atlas. If you hear this, the voice works on this device. Good, good, good!"


@router.get("/voice-test")
async def voice_test(user: User = Admin, db: AsyncSession = Depends(get_db)) -> Response:
    _limit(user, "audio", 30)
    await db.commit()
    try:
        return _sound(await speech.say([VOICE_TEST]))
    except speech.SpeechError as exc:
        raise _bad("no_voice", str(exc), 503) from None


def _reset() -> None:
    """Tests: forget everything in memory."""
    global _health_lock
    _health_lock = asyncio.Lock()
    _conversations.clear()
    _calls.clear()
    _recording.clear()
    _health.update(at=float("-inf"), value=None)
    speech._reset()
