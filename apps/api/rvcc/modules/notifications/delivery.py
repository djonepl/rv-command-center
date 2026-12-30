"""Sending. A worker looks every second: which notices are due, who gets them, and what each attempt came to.

Phones are reached through Home Assistant (notify.mobile_app_*), each in its own background task, so that a slow answer
for one phone delays nobody else. Home Assistant answering 200 means that it took the request. It logs, but does not
report, a push that did not get out because the RV had no internet; RVCC therefore looks at the internet connection itself.
"""

import asyncio
import logging
import time as _time
import uuid
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters import AdapterError
from rvcc.core.events import Event
from rvcc.core.realtime import hub
from rvcc.db import db as database
from rvcc.modules import announcements as ann
from rvcc.modules import homeassistant as ha
from rvcc.modules.announcements.models import Delivery as Spoken
from rvcc.modules.control_center.models import Alert
from rvcc.modules.homeassistant import cache as ha_cache

from . import logic, service
from .models import Delivery, Item, Recipient

log = logging.getLogger("rvcc.notifications")

SEND_SECONDS = 15  # Home Assistant itself waits up to ten seconds for the push service
RESEND_WITHIN = timedelta(hours=2)
_running: dict[uuid.UUID, asyncio.Task] = {}
_house = {"at": 0.0}
phones: dict = {"services": None, "at": None, "error": None, "tried": 0.0}  # what Home Assistant can notify


async def changed(item: Item | None = None) -> None:
    payload = {"id": str(item.id), "severity": item.severity} if item is not None else {}
    try:
        await hub.broadcast(Event(id=uuid.uuid4(), type="notifications.updated", payload=payload, created_at=ha_cache.now()))
    except Exception:  # noqa: BLE001
        log.debug("broadcast failed", exc_info=True)


async def no_internet(session: AsyncSession) -> bool:
    """True only when RVCC knows that there is no connection."""
    from rvcc.modules.control_center import telemetry

    v = telemetry.view("network.status", (await telemetry.latest(session, ["network.status"])).get("network.status"))
    return v.status in ("live", "demo") and isinstance(v.value, dict) and bool(v.value.get("wans")) and v.value.get("active_wan") is None


async def recipients(session: AsyncSession) -> list[Recipient]:
    return list((await session.execute(select(Recipient).order_by(Recipient.name, Recipient.created_at))).scalars())


# ---- words ------------------------------------------------------------------------------------------------------------
async def words_for(session: AsyncSession, s, i: Item, now: datetime) -> ann.Wording | None:
    """Atlas's words, from the same library as everything he says. Never for urgent and critical notices."""
    if i.severity in logic.PLAIN or not s.personality or i.source == "test":
        return None
    if i.source in ("alert", "recovery"):
        a = await session.get(Alert, i.alert_id)
        if a is None:
            return None
        ov = await ann.override_for(session, a)
        if ov and ov.authored:  # somebody wrote words of their own for this alert
            return ann.Wording(ov.text, written=ov.text) if ov.text and i.source == "alert" else None
        return await ann.wording_for(ann.WordingRequest("recovery" if i.source == "recovery" else "alert", i.severity, i.text, now,
                                                        {f: getattr(a, f) for f in ann._ALERT_FIELDS}))
    from rvcc.modules.atlas.events import EVENTS

    if i.event_id not in EVENTS:
        return None
    return await ann.wording_for(ann.WordingRequest("manual", i.severity, i.text, now, event_id=i.event_id, values=dict(i.values), written=dict(i.written)))


# ---- one round of a notice -----------------------------------------------------------------------------------------------
def _new(i: Item, channel: str, now: datetime, *, status: str = "queued", detail: str | None = None, who: Recipient | None = None,
         device: dict | None = None, fallback: bool = False) -> Delivery:
    return Delivery(id=uuid.uuid4(), item_id=i.id, round=i.rounds, kind="message", channel=channel, recipient_id=who.id if who else None,
                    recipient_name=who.name if who else "", device=dict(device or {}), severity=i.severity, status=status, detail=detail,
                    attempts=0, created_at=now, next_attempt_at=now if status == "queued" else None,
                    finished_at=None if status == "queued" else now, offline=False, fallback=fallback, spoken_ids=[])


async def start_round(session: AsyncSession, registry, s, i: Item, now: datetime) -> None:
    """Decide who gets this notice now. Commits."""
    if i.source == "alert":
        a = await session.get(Alert, i.alert_id, populate_existing=True)
        if a is None or a.cleared_at is not None:
            await service.end(session, i, "resolved", "The alert cleared.", now)
            await session.commit()
            return
        if a.acknowledged_at is not None:
            i.next_at = None
            await session.commit()
            return
    said = await words_for(session, s, i, now)
    await service.cancel(session, i, "A newer round took over.", now)
    i.rounds += 1
    i.last_at, i.message = now, (said.written or said.text) if said else i.text
    i.next_at = now + timedelta(seconds=i.repeat_seconds) if i.repeat_seconds else None
    local = now.astimezone(await ann.local_tz(session, registry))
    wanted = i.values.get("was", i.severity) if i.source == "recovery" else i.severity
    held = await ann.held(session, i.severity, i.event_id, now)  # nobody home to hear it
    more = held is not None and held.tell_phones and i.category not in s.categories
    if s.push:
        for r in await recipients(session):
            level = (r.categories or {}).get(i.category) or s.level(i.category)
            if more and level == "warning" and i.category not in (r.categories or {}):
                level = "info"  # only the built-in level gives way, never what somebody chose
            if not r.enabled or not r.push or not logic.passes(level, wanted):
                continue
            hush = logic.quiet(local, r.quiet_hours, r.quiet_start, r.quiet_end, r.quiet_allow, i.severity)
            for d in r.devices or []:
                if d.get("enabled", True):
                    session.add(_new(i, "push", now, who=r, device=d, status="skipped" if hush else "queued", detail="Quiet hours." if hush else None))
    if s.in_app:
        session.add(_new(i, "in_app", now, status="accepted", detail="Shown as an alert." if i.source == "alert" else "Shown in RVCC."))
    speak = i.source == "module" and s.speech and logic.passes(s.speech_level, i.severity)  # alerts are spoken by Announcements
    d = _new(i, "speech", now) if speak else None
    if d is not None:
        session.add(d)
    await session.commit()
    if d is not None:
        await speak_now(session, registry, s, i, d, said, now)
    await changed(i)


async def speak_now(session: AsyncSession, registry, s, i: Item, d: Delivery, said: ann.Wording | None, now: datetime) -> None:
    """Hand it to the Announcements module, whose queue, quiet hours and voices apply. Commits."""
    if registry is None or not registry.is_enabled(ann.MODULE):
        d.status, d.detail, d.finished_at = "skipped", "The Announcements module is turned off.", now
        await session.commit()
        return
    d.status, d.attempts = "sending", 1
    await session.commit()
    try:
        out = await ann.queue_text(session, i.text, s.speech_destinations or None, kind="alert", severity=logic.SEVERITY[i.severity], now=now, wording=said,
                                   urgency=i.severity)
        d.spoken_ids = [str(x.id) for x in out]
        waiting = [x for x in out if x.status == "queued"]
        d.status = "accepted" if waiting else "skipped"
        d.detail = "Handed to the speakers." if waiting else out[0].detail if out else "No speaker is turned on."
    except Exception as exc:  # noqa: BLE001
        log.exception("notification %s could not be spoken", i.key)
        await session.rollback()
        await session.refresh(d)
        d.status, d.detail = "failed", f"Unexpected error: {exc.__class__.__name__}"
    d.finished_at = ha_cache.now()
    await session.commit()


async def say_instead(session: AsyncSession, registry, i: Item, why: str, now: datetime) -> None:
    """A phone could not be reached: say it in the RV, unless it is being said already. Commits."""
    from . import settings_from

    s = settings_from(registry)
    if i.state != "active" or not s.local_fallback or logic.RANK[i.severity] < logic.RANK["warning"] or i.source == "test":
        return
    if await session.scalar(select(Delivery.id).where(Delivery.item_id == i.id, Delivery.round == i.rounds, Delivery.channel == "speech").limit(1)):
        return
    if i.alert_id and await session.scalar(select(Spoken.id).where(Spoken.alert_id == i.alert_id, Spoken.status.in_(("queued", "sending", "accepted"))).limit(1)):
        return
    d = _new(i, "speech", now, fallback=True)
    session.add(d)
    await session.commit()
    await speak_now(session, registry, s, i, d, None, now)
    if d.status == "accepted":
        d.detail = f"Said in the RV because {why}"[:500]
        await session.commit()


# ---- phones --------------------------------------------------------------------------------------------------------------
def tag(i: Item) -> str:
    """Notices with the same tag replace each other on the phone (iOS never replaces critical alerts)."""
    return f"rvcc-{(i.group_key or i.key).removeprefix('over:')}"[:120]


async def send(delivery_id: uuid.UUID, registry) -> None:
    """One attempt for one phone, in its own session."""
    from . import settings_from

    async with database.session() as session:
        d = await session.get(Delivery, delivery_id)
        i = await session.get(Item, d.item_id)
        s = settings_from(registry)
        now = ha_cache.now()
        if d.kind == "clear":
            data = logic.clear_payload(tag(i))
        else:
            url = f"{s.public_url}/notifications?open={d.id}" if s.public_url else None
            data = logic.payload(platform=d.device.get("platform", "ios"), severity=i.severity, title=i.title, message=i.message or i.text,
                                 tag=tag(i), category=i.category, url=url, critical=s.critical_alerts and bool(d.device.get("critical_alerts")),
                                 volume=s.critical_volume / 100)
        offline = await no_internet(session)
        error, final = None, False
        d.attempts += 1
        try:
            await ha.call_service(session, registry, "notify", d.device["service"], data, timeout=SEND_SECONDS)
        except ha.NotAllowed as exc:
            error, final = f"Refused by RVCC: {exc}", True
        except ha.NotSetUp as exc:
            error = f"Home Assistant: {exc}"
        except AdapterError as exc:
            error = str(exc)
        except Exception as exc:  # noqa: BLE001
            log.exception("notification %s failed", d.id)
            error = f"Unexpected error: {exc.__class__.__name__}"
        done = ha_cache.now()
        await session.commit()
        await session.refresh(i)
        if error is None:
            d.status, d.finished_at, d.next_attempt_at, d.offline = "accepted", done, None, offline and d.kind == "message"
            d.detail = ("Home Assistant accepted it, but the RV has no internet connection, so it may not have arrived." if d.offline
                        else "Home Assistant accepted it. That does not confirm that the phone got it.")
        elif d.kind == "clear" or final or d.attempts >= s.max_attempts or i.state != "active":
            d.status, d.finished_at, d.next_attempt_at, d.detail = "failed", done, None, error[:500]
        else:
            d.status, d.next_attempt_at = "queued", done + timedelta(seconds=logic.retry_in(d.severity, d.attempts))
            d.detail = f"{error} Trying again."[:500]
        await session.commit()
        if error is not None and d.kind == "message":
            log.warning("notification to %s: %s", d.device.get("service"), error)
            await say_instead(session, registry, i, "a phone could not be reached.", now)
        elif d.offline:
            await say_instead(session, registry, i, "the RV has no internet connection.", now)
        await changed()


async def _claim(session: AsyncSession, d: Delivery) -> bool:
    got = await session.execute(update(Delivery).where(Delivery.id == d.id, Delivery.status == "queued").values(status="sending")
                                .execution_options(synchronize_session=False))
    await session.commit()
    return bool(got.rowcount)


async def _run(delivery_id: uuid.UUID, registry) -> None:
    try:
        await send(delivery_id, registry)
    except Exception:  # noqa: BLE001
        log.exception("notification attempt %s broke", delivery_id)  # it stays "sending" and is taken up again below
    finally:
        _running.pop(delivery_id, None)


async def process(session: AsyncSession, registry, now: datetime | None = None, *, wait: bool = False) -> None:
    """One look: end what expired, start what is due, send what is waiting."""
    from . import settings_from

    s = settings_from(registry)
    if not s.active:
        return
    now = now or ha_cache.now()
    for i in (await session.execute(select(Item).where(Item.state == "active", Item.expires_at <= now))).scalars().all():
        await service.end(session, i, "expired", "It was no longer current.", now)
    for d in (await session.execute(select(Delivery).where(Delivery.status == "sending"))).scalars().all():
        if d.id not in _running:  # RVCC restarted in the middle: rather twice than not at all
            if d.channel == "push":
                d.status, d.next_attempt_at = "queued", now
            else:
                d.status, d.detail, d.finished_at = "failed", "Interrupted (server restarted).", now
    await session.commit()
    due = (await session.execute(select(Item).where(Item.state == "active", Item.next_at <= now))).scalars().all()
    for i in sorted(due, key=lambda i: (-logic.RANK[i.severity], i.next_at)):
        try:
            await start_round(session, registry, s, i, now)
        except Exception:  # noqa: BLE001  (one bad notice must not stop the others)
            log.exception("notification %s failed", i.key)
            await session.rollback()
            await session.execute(update(Item).where(Item.id == i.id).values(next_at=now + timedelta(seconds=30)))
            await session.commit()
    await _again_with_internet(session, now)
    waiting = (await session.execute(select(Delivery).where(Delivery.channel == "push", Delivery.status == "queued",
                                                            Delivery.next_attempt_at <= now))).scalars().all()
    tasks = []
    for d in sorted(waiting, key=lambda d: (-logic.RANK[d.severity], d.created_at)):
        if d.id in _running or not await _claim(session, d):
            continue
        _running[d.id] = asyncio.create_task(_run(d.id, registry))
        tasks.append(_running[d.id])
    if wait and tasks:
        await asyncio.gather(*tasks)


async def _again_with_internet(session: AsyncSession, now: datetime) -> None:
    """Send once more what was accepted while the RV was offline and still matters."""
    rows = (await session.execute(select(Delivery).join(Item, Item.id == Delivery.item_id).where(
        Delivery.offline.is_(True), Delivery.status == "accepted", Delivery.opened_at.is_(None),
        Item.state == "active", Item.acknowledged_at.is_(None), Delivery.round == Item.rounds))).scalars().all()
    if not rows or await no_internet(session):
        return
    for d in rows:
        d.offline = False
        if now - d.created_at < RESEND_WITHIN:
            d.status, d.next_attempt_at, d.detail = "queued", now, "The internet is back. Sending it again."
    await session.commit()


async def refresh_phones(session: AsyncSession, registry, *, force: bool = False) -> None:
    """Ask Home Assistant which phones it can notify, at most every five minutes (every minute after a problem)."""
    if not force and phones["tried"] and _time.monotonic() - phones["tried"] < (60 if phones["error"] else 300):
        return
    phones["tried"] = _time.monotonic()
    try:
        phones.update(services=await ha.phone_services(session, registry), at=ha_cache.now(), error=None)
    except (ha.NotSetUp, AdapterError) as exc:
        phones.update(error=str(exc)[:300])


async def housekeeping(session: AsyncSession, s, now: datetime) -> None:
    if _house["at"] and _time.monotonic() - _house["at"] < 60:
        return
    _house["at"] = _time.monotonic()
    await service.reconcile(session, now)
    await session.execute(delete(Item).where(Item.created_at < now - timedelta(days=s.history_days), Item.state != "active"))
    await session.commit()


async def last(session: AsyncSession, status: str) -> Delivery | None:
    return (await session.execute(select(Delivery).where(Delivery.channel == "push", Delivery.kind == "message", Delivery.status == status)
                                  .order_by(func.coalesce(Delivery.finished_at, Delivery.created_at).desc()).limit(1))).scalars().first()
