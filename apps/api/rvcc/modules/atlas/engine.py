"""The personality engine: picks a template for an event, fills it in and remembers what was said.

It only reads the local database. It never calls a cloud service, never waits for one, and never decides whether
something is announced: that happened before. When anything is missing it returns None and the alert's own words
are spoken, as without Atlas's personality.
"""

import random
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.modules.announcements.logic import MAX_TEXT

from . import context as ctx
from . import library
from . import templates as tpl
from . import words
from .events import Found
from .models import Activity, EventType, FamilyMember, Template

SOON = timedelta(minutes=5)  # closer to the last announcement than this: calmer, and no greeting
REPEAT_WINDOW = timedelta(hours=12)
LAST_VARIATIONS = 3
RECENT_TEXTS = 4  # how far back catchphrases are remembered

_rng = random.Random()  # replaced in tests


@dataclass(frozen=True)
class Spoken:
    text: str
    speech: str | None  # what the voice gets, when names need another spelling
    activity_id: uuid.UUID
    written: str = ""  # the same sentence for reading: numbers as digits


# ---- the library in the database -------------------------------------------------------------------------------
async def ensure_library(session: AsyncSession) -> None:
    """Add new built-in templates and refresh the ones nobody edited. Cheap when nothing changed. Commits."""
    want = library.builtins()
    have = dict((await session.execute(select(Template.builtin_key, Template.builtin_hash)
                                       .where(Template.builtin_key.is_not(None)))).all())
    todo = [k for k, f in want.items() if have.get(k) != f["builtin_hash"]]
    gone = [k for k in have if k not in want]
    if not todo and not gone:
        return
    if todo:  # in one statement: the first announcement after an update may be waiting for this
        stmt = insert(Template).values([dict(id=uuid.uuid4(), builtin_key=k, source="builtin", status="approved", language="en",
                                             placeholders=tpl.used(want[k]["text"]), edited=False, enabled=True, usage_count=0, **want[k])
                                        for k in todo])
        refresh = {c: stmt.excluded[c] for c in ("text", "intensity", "traits", "conditions", "placeholders", "builtin_hash",
                                                 "severity", "category")}
        await session.execute(stmt.on_conflict_do_update(index_elements=["builtin_key"], set_=refresh,
                                                         where=Template.edited.is_(False)))
        # An edited one keeps its text; remember that this version was seen.
        for k in (await session.execute(select(Template.builtin_key).where(Template.builtin_key.in_(todo), Template.edited.is_(True)))).scalars().all():
            await session.execute(update(Template).where(Template.builtin_key == k).values(builtin_hash=want[k]["builtin_hash"]))
    if gone:  # lines that no longer ship
        await session.execute(update(Template).where(Template.builtin_key.in_(gone)).values(builtin_key=None, source="custom",
                                                                                            enabled=False))
    await session.commit()


async def restore(session: AsyncSession, template_id: uuid.UUID | None = None) -> int:
    """Put built-in templates (all, or one) back as shipped. Own and generated templates are not touched."""
    want = library.builtins()
    q = select(Template).where(Template.builtin_key.is_not(None))
    if template_id:
        q = q.where(Template.id == template_id)
    n = 0
    for t in (await session.execute(q)).scalars():
        f = want.get(t.builtin_key)
        if f is None:
            continue
        if t.edited or not t.enabled or t.status != "approved":
            n += 1
        for k in ("text", "intensity", "traits", "conditions", "builtin_hash"):
            setattr(t, k, f[k])
        t.placeholders, t.edited, t.enabled, t.status = tpl.used(f["text"]), False, True, "approved"
    return n


# ---- names ------------------------------------------------------------------------------------------------------
async def pronounce(session: AsyncSession, text: str) -> str | None:
    """The text with the family's pronunciation overrides, or None when nothing changes. Only for the voice."""
    people = (await session.execute(select(FamilyMember).where(FamilyMember.pronunciation != ""))).scalars().all()
    pairs = {n.lower(): p.pronunciation for p in people for n in (p.name, p.said) if n}
    if not pairs:
        return None
    # One pass over the text, so a respelling is never respelled again. Longest name first.
    rx = re.compile(r"(?<!\w)(" + "|".join(re.escape(n) for n in sorted(pairs, key=len, reverse=True)) + r")(?!\w)", re.I)
    out = rx.sub(lambda m: pairs[m[1].lower()], text)
    return out if out != text and len(out) <= MAX_TEXT else None


# ---- choosing ---------------------------------------------------------------------------------------------------
async def _recent(session: AsyncSession, now: datetime) -> list[Activity]:
    return list((await session.execute(select(Activity).where(Activity.at <= now).order_by(Activity.at.desc())
                                       .limit(RECENT_TEXTS))).scalars())


async def _repeats(session: AsyncSession, alert_key: str | None, now: datetime) -> int:
    """How often this alert was already announced lately."""
    if not alert_key:
        return 0
    return await session.scalar(select(func.count()).select_from(Activity).where(
        Activity.alert_key == alert_key, Activity.kind.in_(("alert", "repeat")), Activity.at > now - REPEAT_WINDOW)) or 0


async def candidates(session: AsyncSession, event_id: str, language: str = "en") -> list[Template]:
    return list((await session.execute(select(Template).where(
        Template.event_id == event_id, Template.enabled.is_(True), Template.status == "approved",
        Template.language == language).order_by(Template.created_at, Template.id))).scalars())


async def _last_used(session: AsyncSession, event_ids: list[str]) -> list[uuid.UUID]:
    """The templates used for this event last, newest first."""
    return [i for i in (await session.execute(select(Activity.template_id).where(
        Activity.event_id.in_(event_ids), Activity.template_id.is_not(None)).order_by(Activity.at.desc())
        .limit(LAST_VARIATIONS))).scalars()]


def choose(rows: list, last: list[uuid.UUID], style: tpl.Style, top: int, recent_texts: list[str]):
    """One of the usable templates: not one of the last three while there is another."""
    if not rows:
        return None
    pool = rows
    if style.avoid_repetition:
        for n in range(len(last), 0, -1):
            fresh = [t for t in rows if t.id not in last[:n]]
            if fresh:
                pool = fresh
                break
    return _rng.choices(pool, weights=[max(0.001, tpl.weight(t, style, top, recent_texts)) for t in pool])[0]


GREETING = {"morning": "Good morning", "afternoon": "Good afternoon", "evening": "Good evening"}


async def _greeting(session: AsyncSession, c: ctx.Context, style: tpl.Style) -> str | None:
    """"Good morning, humans." with the first announcement of that part of the day. Never at night."""
    part = ctx.part_of_day(c.local)
    if part not in GREETING:
        return None
    last = await session.scalar(select(func.max(Activity.at)).where(Activity.greeting.is_(True)))
    if last is not None:
        before = last.astimezone(c.local.tzinfo)
        if before.date() == c.local.date() and ctx.part_of_day(before) == part:
            return None
    return f"{GREETING[part]}, {'humans' if style.humans else 'everybody'}."


async def compose(session: AsyncSession, registry, style: tpl.Style, found: Found, values: dict[str, str], *, kind: str,
                  severity: str, original: str, now: datetime, tz: ZoneInfo, greet: bool = False,
                  alert_key: str | None = None, written: dict[str, str] | None = None) -> Spoken | None:
    """Atlas's words for one event, or None when there are none that fit. Commits what was chosen.
    written: values for the readable version, where the owner knows better than words.digits()."""
    await ensure_library(session)
    tone = "recovery" if kind == "recovery" else severity
    c = await ctx.gather(session, registry, now, tz)
    recent = await _recent(session, now)
    soon = bool(recent) and now - recent[0].at < SOON
    repeats = await _repeats(session, alert_key, now)
    if kind == "repeat":
        repeats = max(1, repeats)
    if repeats:
        c.flags.add("repeated")
    top = tpl.cap(style, tone, repeats, soon and kind != "family")
    if "traveling" in c.flags and tone == "warning":
        top = min(top, 30)  # somebody is driving
    everything = {**c.values, **values}
    if not {"level", "percent"} & values.keys():
        c.flags.add("level_unknown")
    last = await _last_used(session, found.chain)
    texts = [a.text for a in recent]
    t = None
    for event_id in found.chain:  # its own templates, else the parent's
        rows = await candidates(session, event_id)
        t = choose([r for r in rows if tpl.usable(r, style, top, everything, c.flags)], last, style, top, texts)
        if t is not None:
            break
    if t is None:
        return None
    text = tpl.fill(t.text, everything)
    shown = tpl.fill(t.text, {**{k: words.written_value(k, v) for k, v in everything.items()}, **(written or {})})
    greeting = None
    if greet and not soon and repeats == 0 and kind == "alert" and not re.match(r"good (morning|afternoon|evening)", text, re.I):
        greeting = await _greeting(session, c, style)
    if greeting:
        with_it = tpl.fill(f"{greeting} " + re.sub(r"^(attention\.|(attention, )?humans\.)\s+", "", text, flags=re.I), {})
        if len(with_it) <= MAX_TEXT and not with_it.endswith("…"):
            text = with_it
            shown = tpl.fill(f"{greeting} " + re.sub(r"^(attention\.|(attention, )?humans\.)\s+", "", shown, flags=re.I), {})
        else:
            greeting = None
    if not text or text.endswith("…") or not text.isprintable():
        return None  # a cut-off sentence is worse than the original
    a = Activity(id=uuid.uuid4(), at=now, event_id=found.id, kind=kind, severity=severity, alert_key=alert_key,
                 template_id=t.id, text=text, original=original, greeting=greeting is not None)
    session.add(a)
    await session.commit()
    return Spoken(text, await pronounce(session, text), a.id, shown)


async def mark_spoken(session: AsyncSession, activity_id: uuid.UUID, now: datetime) -> None:
    """Home Assistant accepted it: count the template once, however many speakers said it."""
    template_id = (await session.execute(
        update(Activity).where(Activity.id == activity_id, Activity.spoken_at.is_(None)).values(spoken_at=now)
        .returning(Activity.template_id))).scalar_one_or_none()
    if template_id is not None:
        await session.execute(update(Template).where(Template.id == template_id).values(
            usage_count=Template.usage_count + 1, last_used_at=now, updated_at=Template.updated_at))
    await session.commit()


async def note_event_type(session: AsyncSession, found: Found, now: datetime) -> None:
    """Remember an event type that has no words of its own yet. Commits."""
    if not found.is_new_type:
        return
    stmt = insert(EventType).values(id=found.id, parent=found.spec.id, label=found.label[:160] or found.id, private=found.private,
                                    first_seen_at=now, last_seen_at=now, seen=1, generate_after=None if found.private else now)
    await session.execute(stmt.on_conflict_do_update(index_elements=["id"], set_={
        "last_seen_at": now, "seen": EventType.seen + 1, "label": stmt.excluded.label, "parent": stmt.excluded.parent}))
    await session.commit()
