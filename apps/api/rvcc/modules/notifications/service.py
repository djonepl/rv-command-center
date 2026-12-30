"""Deciding what goes out. Everything here only reads and writes the local database.

notify() and resolve() are what other modules call. They write in the caller's transaction and never wait for
anything outside, so counting water, for example, can't be held up. The worker (delivery.py) does the rest.
"""

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core.models import ModuleState
from rvcc.modules import announcements as ann
from rvcc.modules.announcements.models import Delivery as Spoken
from rvcc.modules.control_center.models import Alert
from rvcc.modules.homeassistant import cache as ha_cache

from . import logic
from .models import Delivery, Item

log = logging.getLogger("rvcc.notifications")

MODULE = "notifications"
OLD_EVENT = timedelta(minutes=15)  # an alert event that waited longer than this is not news
LIFE = {"info": 600, "warning": 1800, "urgent": 600, "critical": 1800}  # seconds, when the caller sets no expiry
REPEAT_LIFE = 300  # a repeating notice nobody refreshes any more stops after this
SOON = timedelta(seconds=60)  # shortest time between two urgent notices with the same key


@dataclass
class Notice:
    """Something a module wants to tell the household.

    text must be complete by itself: it is what is sent when Atlas has no words for event_id, and always for
    urgent and critical notices. key identifies it: while one is active, calling notify() again only refreshes
    its words and expiry (a higher severity goes out at once). group ties together notices about one thing, such as
    a tank fill: a new one replaces the unsent older ones of the same or a lower severity.
    """

    module: str
    key: str
    severity: str  # info, warning, urgent, critical
    title: str
    text: str
    event_id: str | None = None
    values: dict[str, str] = field(default_factory=dict)  # Atlas's placeholders, in words
    written: dict[str, str] = field(default_factory=dict)  # the same with digits, where words.digits() is not enough
    person: str | None = None
    category: str | None = None
    group: str | None = None
    supersedes: bool = True
    expires_at: datetime | None = None
    repeat_seconds: int | None = None  # again and again until resolve(), or until it expires
    ack_stops: bool = True  # False: "seen" does not mean it is over, so the repeats go on
    once: bool = False  # never a second time for this key
    cooldown_seconds: int | None = None
    url: str | None = None


# ---- alerts a module notifies about itself ---------------------------------------------------------------------
_own: set[str] = set()


def own_alerts(prefix: str) -> None:
    """Alerts whose key starts with this are still shown, but not sent or spoken from the alert: the module calls
    notify() for them. While notifications are off, the Announcements module speaks them as usual."""
    _own.add(prefix)


def owned(key: str) -> bool:
    return any(key.startswith(p) for p in _own)


async def settings_db(session: AsyncSession):
    """The settings straight from the database, or None while notifications are off."""
    from . import NotificationSettings

    row = await session.get(ModuleState, MODULE)
    if row is None or not row.enabled:
        return None
    s = NotificationSettings.model_validate(row.settings or {})
    return s if s.active else None


async def _override(session: AsyncSession, alert: Alert):
    if owned(alert.key) and await settings_db(session) is not None:
        return ann.Override("skip")
    return None


ann.register_override(_override)


# ---- what modules call --------------------------------------------------------------------------------------------
async def notify(session: AsyncSession, registry, n: Notice, now: datetime | None = None) -> str:
    """Queue a notice. Returns new, refreshed, escalated, suppressed, or off when nothing will be sent, so that the
    caller can use another way. Doesn't commit and never raises."""
    try:
        async with session.begin_nested():  # a problem here must not spoil the caller's transaction
            s = await settings_db(session)
            if s is None:
                return "off"
            return await _notify(session, s, n, now or ha_cache.now())
    except Exception:  # noqa: BLE001
        log.exception("notification %s could not be queued", n.key)
        return "off"


async def resolve(session: AsyncSession, key_or_group: str, reason: str = "It is over.", now: datetime | None = None) -> int:
    """It is over: no more repeats, and nothing about it is sent any more. Doesn't commit and never raises."""
    now = now or ha_cache.now()
    try:
        async with session.begin_nested():
            rows = (await session.execute(select(Item).where(Item.state == "active", or_(
                Item.key == key_or_group, Item.group_key == key_or_group)))).scalars().all()
            for i in rows:
                await end(session, i, "resolved", reason, now)
            return len(rows)
    except Exception:  # noqa: BLE001
        log.exception("notification %s could not be resolved", key_or_group)
        return 0


async def end(session: AsyncSession, i: Item, state: str, reason: str, now: datetime) -> None:
    i.state, i.next_at, i.ended_at, i.end_reason = state, None, now, reason[:200]
    await cancel(session, i, reason, now)
    # "Shut off the water now" must not stay on the lock screen after the water stopped.
    if state == "resolved" and i.source == "module" and i.severity in logic.PLAIN:
        seen = set()
        for d in (await session.execute(select(Delivery).where(Delivery.item_id == i.id, Delivery.channel == "push", Delivery.kind == "message",
                                                               Delivery.status.in_(("accepted", "sending"))))).scalars().all():
            if d.device.get("service") not in seen:
                seen.add(d.device.get("service"))
                session.add(Delivery(id=uuid.uuid4(), item_id=i.id, round=d.round, kind="clear", channel="push", recipient_id=d.recipient_id,
                                     recipient_name=d.recipient_name, device=d.device, severity="info", status="queued", attempts=0,
                                     created_at=now, next_attempt_at=now, offline=False, fallback=False, spoken_ids=[]))


async def cancel(session: AsyncSession, i: Item, reason: str, now: datetime) -> None:
    """Whatever has not left yet stays here, also announcements still waiting for a speaker."""
    spoken: list[str] = []
    for d in (await session.execute(select(Delivery).where(Delivery.item_id == i.id, Delivery.kind == "message"))).scalars().all():
        if d.status == "queued":
            d.status, d.detail, d.finished_at = "cancelled", reason[:500], now
        spoken += d.spoken_ids or []
    if spoken:
        for a in (await session.execute(select(Spoken).where(Spoken.id.in_([uuid.UUID(x) for x in spoken]), Spoken.status == "queued"))).scalars().all():
            a.status, a.detail, a.finished_at = "cancelled", reason[:500], now


async def _notify(session: AsyncSession, s, n: Notice, now: datetime) -> str:
    if n.severity not in logic.RANK:
        raise ValueError(f"unknown severity {n.severity}")
    values = {k: str(v) for k, v in {**n.values, "person": n.person}.items() if v}
    life = n.expires_at or now + timedelta(seconds=max(REPEAT_LIFE, 3 * n.repeat_seconds) if n.repeat_seconds else LIFE[n.severity])
    if life <= now:
        return "suppressed"
    active = (await session.execute(select(Item).where(Item.key == n.key, Item.state == "active"))).scalars().first()
    if active is not None and active.expires_at is not None and active.expires_at <= now:
        await end(session, active, "expired", "Nothing confirmed it any more.", now)
        await session.flush()
        active = None
    if active is not None:
        worse = logic.RANK[n.severity] > logic.RANK[active.severity]
        active.title, active.text, active.values, active.written = n.title[:200], n.text, values, dict(n.written)
        active.severity, active.expires_at, active.url, active.ack_stops = n.severity, life, n.url, n.ack_stops
        if n.repeat_seconds != active.repeat_seconds:
            active.repeat_seconds = n.repeat_seconds
            if n.repeat_seconds and active.next_at is None and active.last_at and not (n.ack_stops and active.acknowledged_at):
                active.next_at = active.last_at + timedelta(seconds=n.repeat_seconds)
        if worse:
            active.acknowledged_at = active.acknowledged_by = None
            active.next_at = now
            await _supersede(session, n, active, now)
            return "escalated"
        return "refreshed"
    last = (await session.execute(select(Item).where(Item.key == n.key).order_by(Item.created_at.desc()).limit(1))).scalars().first()
    if last is not None:
        wait = timedelta(seconds=n.cooldown_seconds) if n.cooldown_seconds is not None else timedelta(minutes=s.cooldown_minutes)
        if n.severity in logic.PLAIN and n.cooldown_seconds is None:
            wait = min(wait, SOON)
        too_soon = now - (last.last_at or last.created_at) < wait and logic.RANK[n.severity] <= logic.RANK[last.severity]
        if n.once or too_soon:
            last.suppressed += 1
            return "suppressed"
    i = new_item(source="module", module=n.module, key=n.key, severity=n.severity, title=n.title, text=n.text, now=now,
                 category=n.category or logic.categorize(n.key, n.module, n.title))
    i.group_key, i.event_id, i.values, i.written, i.url = n.group, n.event_id, values, dict(n.written), n.url
    i.expires_at, i.repeat_seconds, i.ack_stops = life, n.repeat_seconds, n.ack_stops
    await _supersede(session, n, i, now)
    session.add(i)
    await session.flush()
    return "new"


async def _supersede(session: AsyncSession, n: Notice, i: Item, now: datetime) -> None:
    if not n.group or not n.supersedes:
        return
    for o in (await session.execute(select(Item).where(Item.group_key == n.group, Item.state == "active", Item.key != n.key))).scalars().all():
        if logic.RANK[o.severity] <= logic.RANK[n.severity]:
            await end(session, o, "superseded", "A newer message about the same thing took over.", now)


def new_item(*, source: str, module: str, key: str, severity: str, title: str, text: str, category: str, now: datetime) -> Item:
    return Item(id=uuid.uuid4(), source=source, module=module, key=key[:200], severity=severity, title=title[:200], text=text,
                category=category if category in logic.CATEGORIES else "other", values={}, written={}, state="active", created_at=now,
                next_at=now, ack_stops=True, rounds=0, suppressed=0)


# ---- alerts: every module that raises one is covered ----------------------------------------------------------------
def alert_words(a: Alert) -> str:
    detail = (a.detail or "").strip()
    title = a.title.strip().rstrip(".")
    return f"{title}. {detail}" if detail else f"{title}."


async def alert_raised(session: AsyncSession, evt, now: datetime | None = None) -> None:
    """A new or worse alert. Safe to run twice for one event. Commits."""
    now = now or ha_cache.now()
    s = await settings_db(session)
    a = await session.get(Alert, uuid.UUID(str(evt.payload["id"]))) if s and evt.payload.get("id") else None
    if a is None or a.cleared_at is not None or owned(a.key) or now - evt.created_at > OLD_EVENT:
        return
    sev = a.severity if a.severity in logic.RANK else "warning"
    repeat = s.alert_repeat_minutes * 60 if sev == "critical" and s.alert_repeat_minutes else None
    active = (await session.execute(select(Item).where(Item.key == a.key, Item.state == "active"))).scalars().first()
    if active is not None and active.alert_id != a.id:  # its clearing was missed
        await end(session, active, "resolved", "The alert cleared.", now)
        await session.flush()
        active = None
    if active is not None:
        worse = logic.RANK[sev] > logic.RANK[active.severity]
        active.title, active.text, active.severity, active.repeat_seconds = a.title, alert_words(a), sev, repeat
        if worse:
            active.next_at, active.acknowledged_at, active.acknowledged_by = now, None, None
        await session.commit()
        return
    last = (await session.execute(select(Item).where(Item.key == a.key, Item.source == "alert").order_by(Item.created_at.desc()).limit(1))).scalars().first()
    if last is not None and last.alert_id == a.id:
        return  # this very alert was handled and has ended
    i = new_item(source="alert", module=a.module, key=a.key, severity=sev, title=a.title, text=alert_words(a), now=now,
                 category=logic.categorize(a.key, a.module, a.title))
    i.alert_id, i.repeat_seconds, i.url = a.id, repeat, "/control-center/alerts"
    if last is not None and last.last_at and logic.RANK[sev] <= logic.RANK[last.severity]:
        # A sensor that comes and goes: not again right away, but not forgotten either if it stays.
        i.next_at = max(now, last.last_at + timedelta(minutes=s.cooldown_minutes))
        i.suppressed = int(i.next_at > now)
    session.add(i)
    await session.commit()


async def alert_cleared(session: AsyncSession, evt, now: datetime | None = None) -> None:
    now = now or ha_cache.now()
    if evt.payload.get("id"):
        await _over(session, uuid.UUID(str(evt.payload["id"])), now, fresh=now - evt.created_at <= OLD_EVENT)
        await session.commit()


async def _over(session: AsyncSession, alert_id: uuid.UUID, now: datetime, fresh: bool) -> None:
    rows = (await session.execute(select(Item).where(Item.alert_id == alert_id, Item.source == "alert", Item.state == "active"))).scalars().all()
    s = await settings_db(session)
    for i in rows:
        told = await session.scalar(select(Delivery.id).where(Delivery.item_id == i.id, Delivery.channel == "push", Delivery.status == "accepted").limit(1))
        await end(session, i, "resolved", "The alert cleared.", now)
        if fresh and told and s is not None and s.push_recovery:
            await session.flush()
            r = new_item(source="recovery", module=i.module, key=f"over:{i.key}"[:190], severity="info", title=i.title,
                         text=f"Resolved. {i.title.rstrip('.')}.", category=i.category, now=now)
            old = (await session.execute(select(Item).where(Item.key == r.key, Item.state == "active"))).scalars().all()
            for o in old:
                await end(session, o, "superseded", "A newer message took over.", now)
            await session.flush()
            r.alert_id, r.expires_at, r.group_key = alert_id, now + timedelta(seconds=LIFE["info"]), None
            r.url, r.values = "/control-center/alerts", {"was": i.severity}  # whoever wanted the alert gets its end
            session.add(r)


async def alert_acknowledged(session: AsyncSession, evt, now: datetime | None = None) -> None:
    now = now or ha_cache.now()
    ids = [uuid.UUID(str(x)) for x in evt.payload.get("ids") or ([evt.payload["id"]] if evt.payload.get("id") else [])]
    by = uuid.UUID(str(evt.payload["by"])) if evt.payload.get("by") else None
    for i in (await session.execute(select(Item).where(Item.alert_id.in_(ids), Item.state == "active"))).scalars().all() if ids else []:
        await acknowledge(session, i, by, now)
    await session.commit()


async def acknowledge(session: AsyncSession, i: Item, by: uuid.UUID | None, now: datetime) -> None:
    """Somebody has seen it. That says nothing about the problem itself."""
    if i.acknowledged_at is None:
        i.acknowledged_at, i.acknowledged_by = now, by
    if i.ack_stops and i.state == "active":
        i.next_at = None
        await cancel(session, i, "Acknowledged before it was sent.", now)


async def reconcile(session: AsyncSession, now: datetime) -> None:
    """End alert notices whose alert is gone (its event may have been missed while notifications were off). Commits."""
    for i, cleared, found in (await session.execute(
            select(Item, Alert.cleared_at, Alert.id).outerjoin(Alert, Alert.id == Item.alert_id)
            .where(Item.source == "alert", Item.state == "active"))).all():
        if found is None or cleared is not None:
            await end(session, i, "resolved", "The alert cleared.", now)
    await session.commit()
