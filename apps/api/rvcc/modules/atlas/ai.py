"""Generating announcement templates with OpenAI: optional, in the background, within a budget.

Nothing an announcement needs waits for this. OpenAI is told what kind of event it is, in RVCC's own neutral words,
which placeholders exist and the built-in texts to stay different from. It is never told readings, names, places,
positions, tokens or anything a person typed, except a description an admin writes for that purpose.

What comes back is text for a voice and nothing more: it is checked, stored as "pending" and spoken only after an
admin approves it. There is no path from it to a command or an automation.

Money: before each request its worst case is reserved in the database (under a lock, so two requests can't both
take the last cent). Afterwards the reservation becomes the real cost; if the outcome is unknown it stays counted.
"""

import asyncio
import json
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_UP, Decimal
from pathlib import Path

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters import openai
from rvcc.config import get_settings
from rvcc.db import db as database
from rvcc.modules.homeassistant import cache as ha_cache

from . import templates as tpl
from .events import EVENTS, EventSpec
from .models import AIRequest, EventType, FamilyMember, Template

log = logging.getLogger("rvcc.atlas.ai")

# US dollars per million tokens (input, output), standard tier, from OpenAI's price list on PRICES_AS_OF. An admin can
# change them or add a model. A model without a price is never used.
PRICES_AS_OF = "2026-12-26"
PRICES: dict[str, tuple[float, float]] = {"gpt-6-luna": (0.10, 0.50), "gpt-6.1-terra": (1.00, 5.00), "gpt-6.2-sol": (2.00, 10.00)}
DEFAULT_MODEL = "gpt-6-luna"

MAX_OUTPUT_TOKENS = 6000  # thinking included; bounds what one request can cost
MAX_VARIATIONS = 5
MARGIN = Decimal("1.10")  # regional processing costs 10% more on some accounts
CACHE_WRITE = Decimal("1.25")
MILLION = Decimal(1_000_000)
_BUDGET_LOCK = 0x41544C41  # advisory lock number
RETRY_AFTER_ERROR = timedelta(hours=6)
RETRY_AFTER_NOTHING_USABLE = timedelta(days=7)
STALE_RESERVATION = timedelta(minutes=10)


class Blocked(Exception):
    """Generation is not possible now. The text says why, for people."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


# ---- key and price ----------------------------------------------------------------------------------------------
def _clean_key(raw: str | None) -> str | None:
    raw = (raw or "").strip()
    return raw if re.fullmatch(r"[\x21-\x7e]{8,512}", raw) else None


def api_key(settings) -> tuple[str | None, str | None]:
    """(key, where it comes from): the server's secret file first, then the one stored by the app."""
    try:
        key = _clean_key(Path(get_settings().openai_api_key_file).read_bytes()[:2048].decode("ascii"))
    except (OSError, ValueError):
        key = None
    if key:
        return key, "file"
    key = _clean_key(settings.openai_api_key.get_secret_value()) if settings.openai_api_key else None
    return key, "app" if key else None


def price(settings, model: str) -> tuple[Decimal, Decimal] | None:
    own = settings.ai_prices.get(model)
    p = (own.input, own.output) if own else PRICES.get(model)
    return (Decimal(str(p[0])), Decimal(str(p[1]))) if p else None


def _usd(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.000001"), rounding=ROUND_UP)


def estimate(p: tuple[Decimal, Decimal], body: dict) -> Decimal:
    """The most this request can cost. A token is at least one byte, and usually about four."""
    tokens = Decimal(len(json.dumps(body, ensure_ascii=False).encode())) / 2 + 200
    return _usd((tokens * p[0] * CACHE_WRITE + MAX_OUTPUT_TOKENS * p[1]) / MILLION * MARGIN)


def cost(p: tuple[Decimal, Decimal], u: openai.Usage) -> Decimal:
    """The real cost, rounded up; the discount for cached input is not counted."""
    return _usd((u.input_tokens * p[0] + u.cache_write_tokens * p[0] * (CACHE_WRITE - 1) + u.output_tokens * p[1])
                / MILLION * MARGIN)


# ---- budget -----------------------------------------------------------------------------------------------------
def month_of(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m")


def day_of(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%d")


async def spent(session: AsyncSession, month: str) -> Decimal:
    """Real costs, plus the reservations of requests that are running or whose outcome is unknown."""
    return await session.scalar(select(func.coalesce(func.sum(func.coalesce(AIRequest.cost_usd, AIRequest.reserved_usd)), 0))
                                .where(AIRequest.month == month)) or Decimal(0)


async def requests_on(session: AsyncSession, day: str) -> int:
    return await session.scalar(select(func.count()).select_from(AIRequest).where(AIRequest.day == day)) or 0


async def reserve(session: AsyncSession, settings, *, model: str, event_id: str, trigger: str, amount: Decimal,
                  now: datetime) -> uuid.UUID:
    """Take the amount from this month's budget, or raise Blocked. One at a time across all connections. Commits."""
    await session.execute(text("SELECT pg_advisory_xact_lock(:n)"), {"n": _BUDGET_LOCK})
    try:
        if await requests_on(session, day_of(now)) >= settings.ai_daily_requests:
            raise Blocked("daily_limit", f"Today's limit of {settings.ai_daily_requests} requests is reached.")
        used, budget = await spent(session, month_of(now)), Decimal(str(settings.ai_monthly_budget_usd))
        if used + amount > budget:
            raise Blocked("budget", f"This month's budget of ${budget:.2f} doesn't cover another request "
                                    f"(${used:.4f} used, up to ${amount:.4f} needed). It starts again next month.")
        r = AIRequest(id=uuid.uuid4(), at=now, month=month_of(now), day=day_of(now), model=model, event_id=event_id,
                      trigger=trigger, reserved_usd=amount)
        session.add(r)
        await session.commit()  # also releases the lock
        return r.id
    except Blocked:
        await session.rollback()
        raise


async def settle(session: AsyncSession, request_id: uuid.UUID, *, status: str, amount: Decimal | None, now: datetime,
                 usage: openai.Usage | None = None, error: str | None = None, templates: int = 0) -> None:
    """amount None keeps the reservation counted. Commits."""
    r = await session.get(AIRequest, request_id)
    r.status, r.cost_usd, r.error, r.templates, r.finished_at = status, amount, (error or None) and error[:300], templates, now
    if usage:
        r.input_tokens, r.output_tokens = usage.input_tokens, usage.output_tokens
    await session.commit()


async def close_interrupted(session: AsyncSession, now: datetime) -> None:
    """Requests cut off by a restart: nobody knows what they cost, so their reservation stays. Commits."""
    for r in (await session.execute(select(AIRequest).where(AIRequest.status == "reserved",
                                                            AIRequest.at < now - STALE_RESERVATION))).scalars():
        r.status, r.error, r.finished_at = "unknown", "Interrupted. Counted at its highest possible cost.", now
    await session.commit()


async def blocked(session: AsyncSession, settings, now: datetime) -> Blocked | None:
    """Why nothing can be generated right now, or None. For the settings page and before each request."""
    if not settings.ai_enabled:
        return Blocked("off", "AI generation is turned off.")
    if api_key(settings)[0] is None:
        return Blocked("no_key", "There is no OpenAI API key.")
    if price(settings, settings.ai_model) is None:
        return Blocked("no_price", f"The price of {settings.ai_model} is not known. Enter it first, so the budget can be kept.")
    if await requests_on(session, day_of(now)) >= settings.ai_daily_requests:
        return Blocked("daily_limit", f"Today's limit of {settings.ai_daily_requests} requests is reached.")
    if await spent(session, month_of(now)) >= Decimal(str(settings.ai_monthly_budget_usd)):
        return Blocked("budget", "This month's budget is used up. Generating starts again next month.")
    return None


# ---- the request ------------------------------------------------------------------------------------------------
INSTRUCTIONS = """You write short spoken announcements for Atlas, the voice assistant of a family living in an RV.

Atlas is inspired by a friendly alien engineer: extremely intelligent, curious about human behavior, enthusiastic about
solving problems, protective, loyal, affectionate, proud of engineering, now and then sarcastic, and literal about human
habits. Atlas speaks in short, direct sentences with slightly unusual grammar, calls people "humans", sometimes ends a
question with "question?", and rarely says "Amaze!" or "Good, good, good!". Use at most one catchphrase per text and none
in most texts. Never mean, never frightening, always suitable for children.

Rules:
- A listener who only hears the text once must understand what happened. The facts come first or second.
- Use only the placeholders you are given, written exactly like {this}. The system fills in the values.
- Never state an amount, number, time, name, place or cause yourself. Never claim that somebody did something.
- Never promise or announce that Atlas will switch, open, close or change anything.
- Plain English words and normal punctuation only. No emoji, symbols, digits, abbreviations or technical terms.
- One to four short sentences, at most 200 characters. The texts must differ clearly from each other and from the
  existing ones.
For each text give intensity (0 = plain, 100 = full personality) and which traits it shows."""

SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["variations"],
    "properties": {"variations": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["text", "intensity", "traits"],
        "properties": {"text": {"type": "string"}, "intensity": {"type": "integer"},
                       "traits": {"type": "array", "items": {"type": "string", "enum": list(tpl.TRAITS)}}}}}},
}


def build_prompt(spec: EventSpec, about: str, count: int, existing: list[str]) -> str:
    """Everything OpenAI is told about the event. No readings, names or other data from this RV."""
    kind = {"recovery": "good news: a problem is over", "warning": "a routine warning: clear information with light humor",
            "info": "news without urgency"}[spec.severity]
    lines = [f"Write {count} announcement{'' if count == 1 else 's'} for this event.", "", f"Event: {about}",
             f"Kind: {kind}", "", "Placeholders:"]
    lines += [f"- {{{k}}}: {meaning}{' (must be used)' if k in spec.required else ''}" for k, (meaning, _) in spec.placeholders.items()]
    if not spec.placeholders:
        lines.append("- none")
    if existing:
        lines += ["", "Existing texts:", *(f"- {t}" for t in existing)]
    return "\n".join(lines)


_PRIVATE = ((re.compile(r"\S+@\S+\.\S+"), "an email address"), (re.compile(r"https?://|www\."), "a web address"),
            (re.compile(r"-?\d{1,3}\.\d{3,}"), "what looks like a position"), (re.compile(r"\d{5,}"), "a long number"),
            (re.compile(r"\b\d{1,3}(\.\d{1,3}){3}\b"), "a network address"), (re.compile(r"\b[a-z0-9_]+\.[a-z0-9]+_[a-z0-9_]+\b"), "an entity id"))


def check_description(description: str, names: tuple[str, ...]) -> str:
    """An admin's own description goes to OpenAI, so it must not hold anything private. Raises Blocked."""
    d = " ".join(description.split())
    for rx, what in _PRIVATE:
        if rx.search(d):
            raise Blocked("private", f"The description contains {what}. It would be sent to OpenAI, so please leave it out.")
    if any(re.search(rf"\b{re.escape(n)}\b", d, re.I) for n in names):
        raise Blocked("private", "The description contains a family member's name. It would be sent to OpenAI, so please leave it out.")
    return d


async def family_names(session: AsyncSession) -> tuple[str, ...]:
    rows = (await session.execute(select(FamilyMember))).scalars().all()
    return tuple({n for p in rows for n in (p.name, p.spoken_name) if n})


# ---- generating -------------------------------------------------------------------------------------------------
_one_at_a_time = asyncio.Lock()


@dataclass
class Result:
    created: list[Template]
    rejected: list[dict]  # {"text", "why"}


def _norm(t: str) -> str:
    return re.sub(r"[^a-z{}_]+", " ", t.lower()).strip()


async def generate(settings, event_id: str, count: int = MAX_VARIATIONS, *, trigger: str = "manual",
                   description: str | None = None) -> Result:
    """Ask for new variations and store the good ones as pending. Raises Blocked or openai.OpenAIError.

    No database connection is held while OpenAI is working."""
    async with _one_at_a_time:
        now = ha_cache.now()
        count = max(1, min(MAX_VARIATIONS, count))
        async with database.session() as session:
            why = await blocked(session, settings, now)
            if why:
                raise why
            et = await session.get(EventType, event_id)
            spec = EVENTS.get(event_id) or (EVENTS.get(et.parent) if et else None)
            if spec is None:
                raise Blocked("unknown_event", "There is no such event.")
            if spec.id == "own.message":
                raise Blocked("own_words", "Your own messages are only framed, not rewritten.")
            names = await family_names(session)
            if description:
                about = check_description(description, names)
            elif et is not None:
                if et.private:
                    raise Blocked("needs_description", "This event was named by a person. Describe it in neutral words first; "
                                                       "only that description is sent to OpenAI.")
                about = f"{et.label}. {spec.about}"
            else:
                about = spec.about
            rows = (await session.execute(select(Template).where(Template.event_id == event_id))).scalars().all()
            known = {_norm(t.text) for t in rows}
            # Only texts that ship with RVCC or came from OpenAI, unchanged: a person's text could hold a name.
            existing = [t.text for t in rows if not t.edited and t.source in ("builtin", "ai")][:12]
        prompt = build_prompt(spec, about, count, existing)
        req = {"model": settings.ai_model, "instructions": INSTRUCTIONS, "prompt": prompt, "schema": SCHEMA,
               "schema_name": "announcements", "max_output_tokens": MAX_OUTPUT_TOKENS}
        p = price(settings, settings.ai_model)
        async with database.session() as session:
            request_id = await reserve(session, settings, model=settings.ai_model, event_id=event_id, trigger=trigger,
                                       amount=estimate(p, openai.request_body(**req)), now=now)
        try:
            answer = await openai.generate(api_key=api_key(settings)[0] or "", **req)
        except openai.OpenAIError as exc:
            amount = Decimal(0) if exc.charged is False else cost(p, exc.usage) if exc.usage else None
            async with database.session() as session:
                await settle(session, request_id, status="unknown" if amount is None else "failed", amount=amount, usage=exc.usage,
                             error=str(exc), now=ha_cache.now())
            raise
        except BaseException:  # cancelled (shutdown) or unexpected: it may have cost money
            async with database.session() as session:
                await settle(session, request_id, status="unknown", amount=None, error="Interrupted.", now=ha_cache.now())
            raise
        out = Result([], [])
        items = answer.data.get("variations")
        async with database.session() as session:
            for item in (items if isinstance(items, list) else [])[:count]:
                t, bad = _check(spec, item, names, known)
                if bad or t is None:
                    out.rejected.append({"text": str((item or {}).get("text", ""))[:300] if isinstance(item, dict) else "",
                                         "why": bad or "Unreadable."})
                    continue
                known.add(_norm(t.text))
                t.event_id, t.model = event_id, settings.ai_model
                session.add(t)
                out.created.append(t)
            await settle(session, request_id, status="done", amount=cost(p, answer.usage), usage=answer.usage, now=ha_cache.now(),
                         templates=len(out.created))
        return out


def _check(spec: EventSpec, item: object, names: tuple[str, ...], known: set[str]) -> tuple[Template | None, str | None]:
    if not isinstance(item, dict) or not isinstance(item.get("text"), str):
        return None, "Unreadable."
    words = item["text"].strip()
    bad = tpl.problems(spec, words, generated=True, names=names)
    if bad:
        return None, " ".join(bad)
    if _norm(words) in known:
        return None, "Too similar to an existing one."
    intensity = item.get("intensity")
    intensity = max(0, min(100, intensity)) if isinstance(intensity, int) and not isinstance(intensity, bool) else 60
    traits = item.get("traits") if isinstance(item.get("traits"), list) else []
    return Template(id=uuid.uuid4(), category=spec.category, severity=spec.severity, text=words, placeholders=tpl.used(words),
                    traits=[t for t in tpl.TRAITS if t in traits], conditions=[], intensity=intensity, source="ai",
                    status="pending", enabled=True, language="en"), None


async def next_event_type(session: AsyncSession, now: datetime) -> EventType | None:
    """The next event type that has no words of its own and is due for generation."""
    own = select(Template.id).where(Template.event_id == EventType.id).exists()
    return (await session.execute(select(EventType).where(EventType.private.is_(False), EventType.generate_after <= now, ~own)
                                  .order_by(EventType.last_seen_at.desc()).limit(1))).scalar_one_or_none()


async def background(settings) -> None:
    """At most one new event type per run, only within the budget."""
    now = ha_cache.now()
    async with database.session() as session:
        await close_interrupted(session, now)
        if not settings.ai_auto or await blocked(session, settings, now) is not None:
            return
        et = await next_event_type(session, now)
        if et is None:
            return
        event_id = et.id
        # Written before the request, so an error or a restart never repeats it at once.
        et.generate_after = now + RETRY_AFTER_ERROR
        await session.commit()
    try:
        done = await generate(settings, event_id, trigger="auto")
    except (Blocked, openai.OpenAIError) as exc:
        log.info("no templates generated for %s: %s", event_id, exc)
        return
    async with database.session() as session:
        et = await session.get(EventType, event_id)
        if et is not None:
            et.generate_after = None if done.created else now + RETRY_AFTER_NOTHING_USABLE
            await session.commit()
    log.info("generated %d templates for %s, waiting for approval", len(done.created), event_id)
