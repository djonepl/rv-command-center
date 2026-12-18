"""Announcements: spoken alerts on Home Assistant speakers (Option D of the alert architecture).

This module never decides what is an alert. The Alerts module keeps raising, escalating, clearing
and acknowledging alerts exactly as before; this module only listens to its events
(alert.raised, alert.cleared, alert.acknowledged) through the transactional outbox and turns them
into announcements for the configured destinations.

Flow:
1. An event handler reads the full alert from cc_alerts (title, detail, module, entity, severity),
   checks each destination's filters, quiet hours and cool-down, and queues one row per destination
   in announcements_deliveries. Handlers use their own database session and never raise, so a
   problem here can never hold up the outbox or the alert checks.
2. A worker job (every second) plays the queue: per destination one announcement at a time, highest
   priority first (tests, critical, repeats, warning, manual, info, recoveries). Right before
   playing it checks the alert again, so nothing plays after the alert cleared or was acknowledged.
3. Playback is a single allow-listed Home Assistant call, media_player.play_media with announce:
   true and a TTS media-source URL (Piper), through the Home Assistant module's server-side client
   and token. Home Assistant answering 200 means it accepted the request, not that anyone heard it.

Never announced: alerts from before the module was turned on, events older than
max_event_age_seconds (for example after a restart), and anything a browser does (browsers only
see the result). Destinations have a "type" so a Fully Kiosk tablet can be added later.
"""

import asyncio
import logging
import time as _time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters import AdapterError
from rvcc.core import audit
from rvcc.core.contract import JobContext, JobSpec, ModuleManifest, NavEntry
from rvcc.core.deps import current_user, require_role
from rvcc.core.events import Event
from rvcc.core.models import ModuleState, OutboxEvent, Role, User, role_at_least
from rvcc.core.realtime import hub
from rvcc.db import db as database
from rvcc.db import get_db
from rvcc.modules import homeassistant as ha
from rvcc.modules.control_center.models import Alert
from rvcc.modules.homeassistant import cache as ha_cache
from rvcc.modules.homeassistant.models import HAEntity

from . import logic
from .logic import SEVERITY_RANK
from .models import AlertState, Delivery, ProcessedEvent

log = logging.getLogger("rvcc.announcements")

MODULE = "announcements"
RoleName = Literal["viewer", "member", "adult", "admin"]
Severity = Literal["info", "warning", "critical"]
KEY = r"^[a-z0-9_-]+$"
HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"
ACCEPTED_NOTE = "Home Assistant accepted the playback request. That does not confirm it was heard."


# ---- settings ---------------------------------------------------------------------------------------------
class Destination(BaseModel):
    key: str = Field(min_length=1, max_length=32, pattern=KEY, title="Short id")
    name: str = Field(min_length=1, max_length=60, title="Name")
    # Only Home Assistant speakers today. A Fully Kiosk tablet will be another type with its own player.
    type: Literal["ha_media_player"] = Field("ha_media_player", title="Kind")
    enabled: bool = Field(True, title="Announce here")
    media_player: str = Field(min_length=14, max_length=255, title="Home Assistant media player")
    tts_entity: str = Field("tts.piper", min_length=5, max_length=255, title="Text-to-speech entity")
    language: str | None = Field(None, max_length=12, title="Language (empty = the TTS default)")
    media_content_type: Literal["music", "audio/mpeg"] = Field("music", title="Media content type")
    volume: int | None = Field(40, ge=0, le=100, title="Announcement volume (%)",
                               description="Empty = the speaker's current volume. Music resumes afterwards.")
    severities: list[Severity] = Field(default_factory=lambda: ["warning", "critical"], title="Announce these severities")
    modules: list[str] = Field(default_factory=list, max_length=40, title="Only alerts from these modules (empty = all)")
    quiet_hours: bool = Field(False, title="Quiet hours")
    quiet_start: str = Field("22:00", pattern=HHMM, title="Quiet from (local time)")
    quiet_end: str = Field("07:00", pattern=HHMM, title="Quiet until (local time)")
    quiet_allow: Literal["critical", "none"] = Field("critical", title="During quiet hours, still announce")
    cooldown_minutes: int = Field(10, ge=0, le=1440, title="Cool-down per alert (minutes)",
                                  description="The same alert is not announced again here within this time, unless it gets worse.")
    announce_recovery: bool = Field(False, title="Announce when an alert clears")
    repeat_critical: bool = Field(False, title="Repeat critical alerts until someone acknowledges them")
    repeat_minutes: int = Field(5, ge=1, le=240, title="Repeat every (minutes)")
    repeat_max: int = Field(3, ge=1, le=50, title="Repeat at most (times)")
    message_template: str | None = Field(None, max_length=300, title="Message (empty = the module's template for the severity)")

    @field_validator("media_player")
    @classmethod
    def _player(cls, v: str) -> str:
        v = v.strip()
        if not logic.MEDIA_PLAYER.match(v):
            raise ValueError(f"{v!r} is not a media_player entity.")
        return v

    @field_validator("tts_entity")
    @classmethod
    def _tts(cls, v: str) -> str:
        v = v.strip()
        if not logic.TTS_ENTITY.match(v):
            raise ValueError(f"{v!r} is not a tts entity.")
        return v

    @field_validator("language", "message_template")
    @classmethod
    def _blank(cls, v: str | None) -> str | None:
        return (v or "").strip() or None

    @field_validator("language")
    @classmethod
    def _lang(cls, v: str | None) -> str | None:
        if v is not None and not logic.LANGUAGE.match(v):
            raise ValueError(f"{v!r} is not a language code such as en_US.")
        return v

    @field_validator("message_template")
    @classmethod
    def _tpl(cls, v: str | None) -> str | None:
        return logic.check_template(v) if v else v

    @field_validator("severities", "modules")
    @classmethod
    def _uniq(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(x.strip() for x in v if x.strip()))


def default_destinations() -> list[Destination]:
    """Lukas's kitchen Sonos with local Piper TTS (verified in Home Assistant). Editable in settings."""
    return [Destination(key="kitchen", name="Kitchen speaker", media_player="media_player.kitchen_kitchen",
                        tts_entity="tts.piper", volume=40)]


def _template(title: str, default: str):
    return Field(default, min_length=1, max_length=300, title=title)


class AnnouncementSettings(BaseModel):
    destinations: list[Destination] = Field(default_factory=default_destinations, max_length=20, title="Destinations")
    template_info: str = _template("Message for info alerts", "{title}.")
    template_warning: str = _template("Message for warnings", "Attention. {title}. {detail}")
    template_critical: str = _template("Message for critical alerts", "Warning! {title}. {detail}")
    template_repeat: str = _template("Message for repeats", "Reminder. {title}. Please acknowledge the alert.")
    template_recovery: str = _template("Message when an alert clears", "Resolved. {title}.")
    template_manual: str = _template("Message for manual announcements", "{message}")
    manual_role: RoleName = Field("adult", title="Who can make manual announcements")
    max_event_age_seconds: int = Field(120, ge=10, le=3600, title="Ignore alert events older than (seconds)",
                                       description="After a restart or outage, old alerts are not announced.")
    queue_timeout_seconds: int = Field(180, ge=30, le=3600, title="Drop announcements that waited longer than (seconds)")
    max_queued_per_destination: int = Field(10, ge=1, le=50, title="Most announcements waiting per destination")
    seconds_per_word: float = Field(0.45, ge=0.1, le=2, title="Speaking time per word (seconds)",
                                    description="Home Assistant does not report when speech ends; the next message waits this long.")
    gap_seconds: float = Field(2, ge=0, le=30, title="Pause between announcements (seconds)")
    request_timeout_seconds: float = Field(10, ge=2, le=60, title="Home Assistant request timeout (seconds)")
    history_days: int = Field(30, ge=1, le=365, title="Keep delivery history (days)")

    @field_validator("template_info", "template_warning", "template_critical", "template_repeat", "template_recovery",
                     "template_manual")
    @classmethod
    def _tpl(cls, v: str) -> str:
        return logic.check_template(v.strip())

    @model_validator(mode="after")
    def _unique(self):
        keys = [d.key for d in self.destinations]
        if len(keys) != len(set(keys)):
            raise ValueError("Each destination needs its own short id.")
        return self

    def destination(self, key: str) -> Destination | None:
        return next((d for d in self.destinations if d.key == key), None)

    def template_for(self, kind: str, severity: str) -> str:
        if kind in ("repeat", "recovery", "manual"):
            return getattr(self, f"template_{kind}")
        return getattr(self, f"template_{severity}", self.template_info)


def settings_from(registry) -> AnnouncementSettings:
    return AnnouncementSettings.model_validate(registry.settings_for(MODULE) if registry is not None else {})


async def _settings_db(session: AsyncSession) -> AnnouncementSettings:
    """Settings straight from the database (event handlers are not given the registry)."""
    row = await session.get(ModuleState, MODULE)
    return AnnouncementSettings.model_validate((row.settings if row else None) or {})


_registry_ref: dict = {}


def _module_name(module: str | None) -> str:
    reg = _registry_ref.get("registry")
    m = reg.manifests.get(module) if reg is not None and module else None
    return m.name if m is not None else (module or "").replace("_", " ")


async def local_tz(session: AsyncSession, registry=None) -> ZoneInfo:
    """The RV's time zone: from the GPS fix, else the Location module's setting, else America/Chicago."""
    name = None
    try:
        from rvcc.modules.control_center import telemetry

        v = telemetry.view("location.fix", (await telemetry.latest(session, ["location.fix"])).get("location.fix"))
        if isinstance(v.value, dict):
            name = v.value.get("timezone")
    except Exception:  # noqa: BLE001  (no location module or no fix)
        log.debug("no location fix", exc_info=True)
    if not name:
        reg = registry or _registry_ref.get("registry")
        name = reg.settings_for("location").get("timezone") if reg is not None else None
    try:
        return ZoneInfo(name or "America/Chicago")
    except Exception:  # noqa: BLE001
        return ZoneInfo("UTC")


async def armed_at(session: AsyncSession) -> datetime | None:
    """When the module was last turned on (its module.enabled event). Nothing from before then is announced."""
    return await session.scalar(
        select(func.max(OutboxEvent.created_at)).where(OutboxEvent.event_type == "module.enabled",
                                                       OutboxEvent.payload["module"].as_string() == MODULE))


async def _changed() -> None:
    try:
        await hub.broadcast(Event(id=uuid.uuid4(), type="announcements.updated", payload={}, created_at=ha_cache.now()))
    except Exception:  # noqa: BLE001
        log.debug("broadcast failed", exc_info=True)


# ---- overrides: modules and alert rules that speak their own alerts ---------------------------------------
@dataclass
class Override:
    """How one alert is announced, decided by the module or rule that owns it.

    skip: never through the destination filters (the owner announces it itself, or it is set to silent).
    custom: on the given destinations (None = every enabled one) whatever their severity/module filters,
            with this text. Quiet hours, cool-down and the once-per-severity rule still apply.
    text: the destinations' own filters decide; only the wording is replaced.
    """

    mode: str
    text: str | None = None
    destinations: list[str] | None = None


OverrideFn = Callable[[AsyncSession, Alert], Awaitable[Override | None]]
_overrides: list[OverrideFn] = []


def register_override(fn: OverrideFn) -> None:
    if fn not in _overrides:
        _overrides.append(fn)


async def override_for(session: AsyncSession, alert: Alert) -> Override | None:
    for fn in list(_overrides):
        try:
            ov = await fn(session, alert)
        except Exception:  # noqa: BLE001  (a broken hook must not silence alerts)
            log.exception("announcement override failed for %s", alert.key)
            continue
        if ov is not None:
            return ov
    return None


# ---- queueing ---------------------------------------------------------------------------------------------
def _values(a: Alert | None, dest: Destination, message: str = "") -> dict:
    return {"title": a.title if a else "", "detail": a.detail if a else "", "severity": a.severity if a else "",
            "module": _module_name(a.module) if a else "", "entity": (a.entity_id or "") if a else "",
            "destination": dest.name, "message": message}


def _new(kind: str, dest: Destination, severity: str, message: str, now: datetime, *, alert: Alert | None = None,
         status: str = "queued", detail: str | None = None, by: uuid.UUID | None = None) -> Delivery:
    return Delivery(id=uuid.uuid4(), kind=kind, destination_key=dest.key, destination_name=dest.name,
                    alert_id=alert.id if alert else None, alert_key=alert.key if alert else None, severity=severity,
                    module=alert.module if alert else None, message=message, priority=logic.priority(kind, severity),
                    status=status, detail=detail, requested_by=by, created_at=now,
                    finished_at=None if status == "queued" else now)


async def _make_room(session: AsyncSession, s: AnnouncementSettings, d: Delivery, now: datetime) -> bool:
    """Keep at most max_queued_per_destination waiting. Drops the least important waiting one if the new one is
    more important; otherwise the new one is skipped. Returns False when the new one should not be queued."""
    waiting = (await session.execute(select(Delivery).where(Delivery.destination_key == d.destination_key,
                                                            Delivery.status == "queued")
                                     .order_by(Delivery.priority, Delivery.created_at.desc()))).scalars().all()
    if len(waiting) < s.max_queued_per_destination:
        return True
    lowest = waiting[0]
    if lowest.priority >= d.priority:
        return False
    lowest.status, lowest.detail, lowest.finished_at = "expired", "Dropped: too many announcements waiting.", now
    return True


async def enqueue(session: AsyncSession, s: AnnouncementSettings, d: Delivery, now: datetime) -> Delivery:
    if d.status == "queued" and not await _make_room(session, s, d, now):
        d.status, d.detail, d.finished_at = "skipped", "Too many announcements waiting.", now
    session.add(d)
    return d


async def _seen(session: AsyncSession, evt: Event) -> bool:
    return await session.get(ProcessedEvent, evt.id) is not None


def _mark(session: AsyncSession, evt: Event, now: datetime) -> None:
    session.add(ProcessedEvent(event_id=evt.id, event_type=evt.type, processed_at=now))


async def _too_old(session: AsyncSession, s: AnnouncementSettings, evt: Event, now: datetime) -> str | None:
    armed = await armed_at(session)
    if armed is not None and evt.created_at < armed:
        return "from before announcements were turned on"
    if (now - evt.created_at).total_seconds() > s.max_event_age_seconds:
        return f"older than {s.max_event_age_seconds} s"
    return None


async def handle_raised(session: AsyncSession, evt: Event, now: datetime | None = None) -> list[Delivery]:
    """Queue an alert (new or escalated) for every destination that wants it. Idempotent."""
    now = now or ha_cache.now()
    if await _seen(session, evt):
        return []
    s = await _settings_db(session)
    out: list[Delivery] = []
    why = await _too_old(session, s, evt, now)
    alert = await session.get(Alert, uuid.UUID(str(evt.payload.get("id")))) if evt.payload.get("id") else None
    if why:
        log.info("not announcing %s: event %s", evt.payload.get("key"), why)
    elif alert is None or alert.cleared_at is not None:
        pass  # gone already: nothing to say
    else:
        tz = await local_tz(session)
        local = now.astimezone(tz)
        ov = await override_for(session, alert)
        for dest in s.destinations if not (ov and ov.mode == "skip") else []:
            if not dest.enabled:
                continue
            if ov and ov.mode == "custom":
                if ov.destinations is not None and dest.key not in ov.destinations:
                    continue
            elif not logic.wants(dest.severities, dest.modules, alert.severity, alert.module):
                continue
            st = await session.get(AlertState, (alert.id, dest.key))
            if st is not None and SEVERITY_RANK[st.severity] >= SEVERITY_RANK.get(alert.severity, 0):
                continue  # already announced at this level (duplicate event or a re-report)
            escalated = st is not None
            if ov and ov.text:
                text = logic.clean_text(ov.text)
            else:
                text = logic.render(dest.message_template or s.template_for("alert", alert.severity), _values(alert, dest))
            d = _new("alert", dest, alert.severity, text, now, alert=alert)
            if not escalated:
                last = (await session.execute(
                    select(Delivery).where(Delivery.destination_key == dest.key, Delivery.alert_key == alert.key,
                                           Delivery.kind.in_(("alert", "repeat")),
                                           Delivery.status.in_(("queued", "sending", "accepted")))
                    .order_by(Delivery.created_at.desc()).limit(1))).scalar_one_or_none()
                if (last is not None and logic.cooldown_active(last.created_at, now, dest.cooldown_minutes)
                        and SEVERITY_RANK.get(alert.severity, 0) <= SEVERITY_RANK.get(last.severity, 0)):
                    d.status, d.detail, d.finished_at = "skipped", f"Cool-down ({dest.cooldown_minutes} min).", now
            if d.status == "queued" and logic.quiet_blocks(local, dest.quiet_hours, dest.quiet_start, dest.quiet_end,
                                                           dest.quiet_allow, alert.severity, "alert"):
                d.status, d.detail, d.finished_at = "skipped", "Quiet hours.", now
            if st is None:
                st = AlertState(alert_id=alert.id, destination_key=dest.key, alert_key=alert.key, first_at=now, repeats=0)
                session.add(st)
            st.severity, st.last_at, st.repeats = alert.severity, now, 0
            out.append(await enqueue(session, s, d, now))
    _mark(session, evt, now)
    await session.commit()
    return out


async def queue_text(session: AsyncSession, text: str, destinations: list[str] | None, *, kind: str = "alert",
                     alert: Alert | None = None, severity: str | None = None, now: datetime | None = None) -> list[Delivery]:
    """Queue a message chosen by another module or an alert rule's "announce" action.

    destinations None = every enabled destination. With kind "alert" and an alert, the once-per-severity rule
    applies (an alert already announced at this level on a destination is not queued again there), so an
    alert rule and the destination filters never both speak the same alert. Quiet hours apply. Commits.
    """
    now = now or ha_cache.now()
    s = await _settings_db(session)
    sev = severity or (alert.severity if alert else "info")
    local = now.astimezone(await local_tz(session))
    out: list[Delivery] = []
    text = logic.clean_text(text)
    if not text:
        return out
    for dest in s.destinations:
        if not dest.enabled or (destinations is not None and dest.key not in destinations):
            continue
        if alert is not None and kind == "alert":
            st = await session.get(AlertState, (alert.id, dest.key))
            if st is not None and SEVERITY_RANK[st.severity] >= SEVERITY_RANK.get(sev, 0):
                continue
            if st is None:
                st = AlertState(alert_id=alert.id, destination_key=dest.key, alert_key=alert.key, first_at=now, repeats=0)
                session.add(st)
            st.severity, st.last_at = sev, now
        d = _new(kind if kind in ("alert", "repeat") else "manual", dest, sev, text, now, alert=alert)
        if logic.quiet_blocks(local, dest.quiet_hours, dest.quiet_start, dest.quiet_end, dest.quiet_allow, sev,
                              "repeat" if kind == "repeat" else "alert"):
            d.status, d.detail, d.finished_at = "skipped", "Quiet hours.", now
        out.append(await enqueue(session, s, d, now))
    try:
        await session.commit()
    except IntegrityError:  # the same alert was being announced at the same moment by the destination filters
        await session.rollback()
        return []
    if out:
        await _changed()
    return out


async def _cancel(session: AsyncSession, alert_ids: list[uuid.UUID], kinds: tuple[str, ...], why: str, now: datetime) -> int:
    rows = (await session.execute(select(Delivery).where(Delivery.alert_id.in_(alert_ids), Delivery.status == "queued",
                                                         Delivery.kind.in_(kinds)))).scalars().all()
    for d in rows:
        d.status, d.detail, d.finished_at = "cancelled", why, now
    return len(rows)


async def handle_cleared(session: AsyncSession, evt: Event, now: datetime | None = None) -> list[Delivery]:
    """Drop anything still waiting for the alert; optionally say it has cleared where it was heard. Idempotent."""
    now = now or ha_cache.now()
    if await _seen(session, evt) or not evt.payload.get("id"):
        return []
    alert_id = uuid.UUID(str(evt.payload["id"]))
    await _cancel(session, [alert_id], ("alert", "repeat"), "The alert cleared before it was announced.", now)
    s = await _settings_db(session)
    out: list[Delivery] = []
    if not await _too_old(session, s, evt, now):
        alert = await session.get(Alert, alert_id)
        tz = await local_tz(session)
        local = now.astimezone(tz)
        states = (await session.execute(select(AlertState).where(AlertState.alert_id == alert_id,
                                                                 AlertState.recovery_at.is_(None)))).scalars().all()
        for st in states:
            st.recovery_at = now
            dest = s.destination(st.destination_key)
            if dest is None or not dest.enabled or not dest.announce_recovery or alert is None:
                continue
            heard = await session.scalar(select(func.count()).select_from(Delivery).where(
                Delivery.alert_id == alert_id, Delivery.destination_key == dest.key, Delivery.status == "accepted"))
            if not heard:
                continue  # never announced here, so nothing to take back
            text = logic.render(s.template_recovery, _values(alert, dest))
            d = _new("recovery", dest, "info", text, now, alert=alert)
            if logic.quiet_blocks(local, dest.quiet_hours, dest.quiet_start, dest.quiet_end, dest.quiet_allow, "info",
                                  "recovery"):
                d.status, d.detail, d.finished_at = "skipped", "Quiet hours.", now
            out.append(await enqueue(session, s, d, now))
    _mark(session, evt, now)
    await session.commit()
    return out


async def handle_acknowledged(session: AsyncSession, evt: Event, now: datetime | None = None) -> int:
    """Someone saw the alert: stop waiting announcements and repeats for it. Idempotent."""
    now = now or ha_cache.now()
    if await _seen(session, evt):
        return 0
    raw = evt.payload.get("ids") or ([evt.payload["id"]] if evt.payload.get("id") else [])
    ids = [uuid.UUID(str(x)) for x in raw]
    n = await _cancel(session, ids, ("alert", "repeat"), "Acknowledged before it was announced.", now) if ids else 0
    _mark(session, evt, now)
    await session.commit()
    return n


def _isolated(fn: Callable[[AsyncSession, Event], Awaitable[object]]):
    """Run a handler in its own session and swallow every error: an announcement problem must never hold up the
    outbox (which would delay alerts for every browser) or the alert checks."""
    async def handler(evt: Event, _session: AsyncSession) -> None:
        try:
            async with database.session() as session:
                await fn(session, evt)
        except Exception:  # noqa: BLE001
            log.exception("announcements: handling %s failed (ignored)", evt.type)
        await _changed()
    return handler


# ---- players ----------------------------------------------------------------------------------------------
class PlaybackError(Exception):
    pass


async def play_ha_media_player(session: AsyncSession, registry, s: AnnouncementSettings, dest: Destination,
                               text: str) -> str:
    """One media_player.play_media call with announce: true (Sonos overlays the message and resumes music)."""
    for eid in (dest.media_player, dest.tts_entity):
        row = await session.get(HAEntity, eid)
        if row is None or not row.present:
            raise PlaybackError(f"{eid} is not in Home Assistant (refresh entities under Modules › Home Assistant).")
    data: dict = {"entity_id": dest.media_player, "announce": True,
                  "media_content_id": logic.build_media_id(dest.tts_entity, text, dest.language),
                  "media_content_type": dest.media_content_type}
    if dest.volume is not None:
        data["extra"] = {"volume": dest.volume}
    try:
        await ha.call_service(session, registry, "media_player", "play_media", data, timeout=s.request_timeout_seconds)
    except ha.NotAllowed as exc:
        raise PlaybackError(f"Refused by RV Central: {exc}") from exc
    except ha.NotSetUp as exc:
        raise PlaybackError(f"Home Assistant not set up: {exc}") from exc
    except AdapterError as exc:
        raise PlaybackError(str(exc)) from exc
    return ACCEPTED_NOTE


Player = Callable[[AsyncSession, object, AnnouncementSettings, Destination, str], Awaitable[str]]
PLAYERS: dict[str, Player] = {"ha_media_player": play_ha_media_player}


# ---- the queue worker ---------------------------------------------------------------------------------------
_busy_until: dict[str, float] = {}  # destination key -> monotonic time the speaker is free again
_queue_lock = asyncio.Lock()
_maintenance = {"at": 0.0}


async def _stale(session: AsyncSession, d: Delivery) -> str | None:
    """Why a waiting announcement must not play any more, or None."""
    if d.kind not in ("alert", "repeat") or d.alert_id is None:
        return None
    a = await session.get(Alert, d.alert_id)
    if a is None or a.cleared_at is not None:
        return "The alert cleared before it was announced."
    if a.acknowledged_at is not None:
        return "Acknowledged before it was announced."
    if d.kind == "repeat" and a.severity != "critical":
        return "No longer critical."
    return None


async def _repeat_due(session: AsyncSession, s: AnnouncementSettings, now: datetime) -> int:
    """Queue reminders for critical alerts nobody has acknowledged, where a destination asks for them."""
    wanted = {d.key: d for d in s.destinations if d.enabled and d.repeat_critical}
    if not wanted:
        return 0
    rows = (await session.execute(
        select(AlertState, Alert).join(Alert, Alert.id == AlertState.alert_id)
        .where(AlertState.destination_key.in_(list(wanted)), AlertState.recovery_at.is_(None),
               Alert.cleared_at.is_(None), Alert.acknowledged_at.is_(None), Alert.severity == "critical"))).all()
    if not rows:
        return 0
    local = now.astimezone(await local_tz(session))
    n = 0
    for st, alert in rows:
        dest = wanted[st.destination_key]
        if not logic.repeat_due(st.last_at, now, dest.repeat_minutes, st.repeats, dest.repeat_max):
            continue
        if not logic.wants(dest.severities, dest.modules, alert.severity, alert.module):
            continue
        if logic.quiet_blocks(local, dest.quiet_hours, dest.quiet_start, dest.quiet_end, dest.quiet_allow, "critical",
                              "repeat"):
            continue
        waiting = await session.scalar(select(func.count()).select_from(Delivery).where(
            Delivery.alert_id == alert.id, Delivery.destination_key == dest.key, Delivery.status.in_(("queued", "sending"))))
        if waiting:
            continue  # the last one has not played yet
        text = logic.render(s.template_repeat, _values(alert, dest))
        st.last_at, st.repeats = now, st.repeats + 1
        await enqueue(session, s, _new("repeat", dest, "critical", text, now, alert=alert), now)
        n += 1
    if n:
        await session.commit()
    return n


async def _housekeeping(session: AsyncSession, s: AnnouncementSettings, now: datetime) -> None:
    """Hourly: forget history older than history_days and handled events older than two days."""
    if _time.monotonic() - _maintenance["at"] < 3600:
        return
    _maintenance["at"] = _time.monotonic()
    cutoff = now - timedelta(days=s.history_days)
    await session.execute(delete(Delivery).where(Delivery.created_at < cutoff, Delivery.status.notin_(("queued", "sending"))))
    await session.execute(delete(AlertState).where(AlertState.last_at < cutoff))
    await session.execute(delete(ProcessedEvent).where(ProcessedEvent.processed_at < now - timedelta(days=2)))
    await session.commit()


async def process_queue(session: AsyncSession, registry, now: datetime | None = None) -> list[Delivery]:
    """One pass: expire old entries, queue repeats, then play the most important waiting announcement on every
    destination that is free. Returns the deliveries attempted (for tests)."""
    async with _queue_lock:
        return await _process(session, registry, now)


async def _process(session: AsyncSession, registry, now: datetime | None) -> list[Delivery]:
    now = now or ha_cache.now()
    s = settings_from(registry)
    armed = await armed_at(session)
    changed = False
    waiting = (await session.execute(select(Delivery).where(Delivery.status.in_(("queued", "sending")))
                                     .order_by(Delivery.priority.desc(), Delivery.created_at))).scalars().all()
    for d in waiting:
        if d.status == "sending":  # interrupted by a restart: we cannot know whether Home Assistant got it
            d.status, d.detail, d.finished_at = "failed", "Interrupted (server restarted while sending).", now
            changed = True
        elif armed is not None and d.created_at < armed:
            d.status, d.detail, d.finished_at = "expired", "Queued before announcements were turned on.", now
            changed = True
        elif (now - d.created_at).total_seconds() > s.queue_timeout_seconds:
            d.status, d.detail, d.finished_at = "expired", f"Waited more than {s.queue_timeout_seconds} s.", now
            changed = True
    if changed:
        await session.commit()
    if await _repeat_due(session, s, now):
        changed = True

    attempted: list[Delivery] = []
    queued = (await session.execute(select(Delivery).where(Delivery.status == "queued")
                                    .order_by(Delivery.priority.desc(), Delivery.created_at))).scalars().all()
    taken: set[str] = set()
    for d in queued:
        key = d.destination_key
        if key in taken or _busy_until.get(key, 0.0) > _time.monotonic():
            continue  # one at a time per speaker
        taken.add(key)
        dest = s.destination(key)
        why = None
        if dest is None:
            why = "Destination removed."
        elif not dest.enabled and d.kind != "test":
            why = "Destination turned off."
        else:
            why = await _stale(session, d)
        if why:
            d.status, d.detail, d.finished_at = ("skipped" if "Destination" in why else "cancelled"), why, now
            await session.commit()
            changed = True
            taken.discard(key)
            continue
        d.status, d.sent_at = "sending", ha_cache.now()
        await session.commit()
        player = PLAYERS.get(dest.type)
        try:
            if player is None:
                raise PlaybackError(f"No player for destination kind {dest.type}.")
            d.detail, d.status = (await player(session, registry, s, dest, d.message))[:500], "accepted"
            _busy_until[key] = _time.monotonic() + logic.speaking_seconds(d.message, s.seconds_per_word, s.gap_seconds)
        except PlaybackError as exc:
            d.status, d.detail = "failed", str(exc)[:500]
        except Exception as exc:  # noqa: BLE001  (never let one bad delivery stop the worker)
            log.exception("announcement %s failed", d.id)
            d.status, d.detail = "failed", f"Unexpected error: {exc.__class__.__name__}"
        d.finished_at = ha_cache.now()
        await session.commit()
        attempted.append(d)
        changed = True
    await _housekeeping(session, s, now)
    if changed:
        await _changed()
    return attempted


async def worker_job(ctx: JobContext) -> None:
    _registry_ref["registry"] = ctx.registry
    async with database.session() as session:
        await process_queue(session, ctx.registry)


# ---- API --------------------------------------------------------------------------------------------------
router = APIRouter(prefix="/api/announcements", tags=["announcements"])


def delivery_out(d: Delivery) -> dict:
    return {"id": str(d.id), "kind": d.kind, "destination_key": d.destination_key, "destination_name": d.destination_name,
            "alert_id": str(d.alert_id) if d.alert_id else None, "alert_key": d.alert_key, "severity": d.severity,
            "module": d.module, "message": d.message, "priority": d.priority, "status": d.status, "detail": d.detail,
            "created_at": d.created_at, "sent_at": d.sent_at, "finished_at": d.finished_at}


def _reg(request: Request):
    _registry_ref["registry"] = request.app.state.registry
    return request.app.state.registry


@router.get("/status")
async def get_status(request: Request, user: User = Depends(require_role(Role.adult)),
                 db: AsyncSession = Depends(get_db)) -> dict:
    """Destinations (with what Home Assistant reports for each speaker), the waiting queue and what this user may do."""
    reg = _reg(request)
    s = settings_from(reg)
    ents = {r.entity_id: r for r in (await db.execute(select(HAEntity).where(HAEntity.entity_id.in_(
        [x for d in s.destinations for x in (d.media_player, d.tts_entity)])))).scalars()}
    queue = (await db.execute(select(Delivery).where(Delivery.status.in_(("queued", "sending")))
                              .order_by(Delivery.priority.desc(), Delivery.created_at))).scalars().all()
    mono = _time.monotonic()

    def dest_out(d: Destination) -> dict:
        mp, tts = ents.get(d.media_player), ents.get(d.tts_entity)
        problem = None
        if mp is None or not mp.present:
            problem = f"{d.media_player} is not in Home Assistant."
        elif tts is None or not tts.present:
            problem = f"{d.tts_entity} is not in Home Assistant."
        elif mp.state in ("unavailable", "unknown"):
            problem = f"The speaker is {mp.state}."
        return {"key": d.key, "name": d.name, "type": d.type, "enabled": d.enabled, "media_player": d.media_player,
                "media_player_name": mp.friendly_name if mp else None, "media_player_state": mp.state if mp else None,
                "tts_entity": d.tts_entity, "volume": d.volume, "severities": d.severities, "modules": d.modules,
                "quiet_hours": f"{d.quiet_start}–{d.quiet_end}" if d.quiet_hours else None,
                "announce_recovery": d.announce_recovery,
                "repeat": {"minutes": d.repeat_minutes, "max": d.repeat_max} if d.repeat_critical else None,
                "busy": _busy_until.get(d.key, 0.0) > mono, "problem": problem}

    return {
        "destinations": [dest_out(d) for d in s.destinations],
        "queue": [delivery_out(d) for d in queue],
        "ha": (await ha.connection_info(db, reg))["state"],
        "can_announce": role_at_least(user.role, Role(s.manual_role)),
        "can_test": role_at_least(user.role, Role.admin),
        "accepted_note": ACCEPTED_NOTE,
    }


@router.get("/history")
async def history(limit: int = Query(100, ge=1, le=500), destination: str | None = None, status: str | None = None,
                  _: User = Depends(require_role(Role.adult)), db: AsyncSession = Depends(get_db)) -> dict:
    q = select(Delivery)
    if destination:
        q = q.where(Delivery.destination_key == destination)
    if status:
        q = q.where(Delivery.status == status)
    rows = (await db.execute(q.order_by(Delivery.created_at.desc()).limit(limit))).scalars().all()
    return {"items": [delivery_out(d) for d in rows]}


SPOKEN = ("accepted",)  # Home Assistant took the playback request: the speaker said it


@router.get("/spoken")
async def spoken(request: Request, limit: int = Query(50, ge=1, le=500), user: User = Depends(current_user),
                 db: AsyncSession = Depends(get_db)) -> dict:
    """The speaker log: everything that was played, newest first, kept after its alert clears
    (for history_days). Every signed-in person can read it, so a missed announcement can be looked up."""
    rows = (await db.execute(select(Delivery, Alert.title, Alert.cleared_at)
                             .outerjoin(Alert, Alert.id == Delivery.alert_id)
                             .where(Delivery.status.in_(SPOKEN))
                             .order_by(func.coalesce(Delivery.sent_at, Delivery.created_at).desc())
                             .limit(limit))).all()
    s = settings_from(_reg(request))
    return {"items": [{**delivery_out(d), "played_at": d.sent_at or d.finished_at or d.created_at,
                       "alert_title": title, "alert_cleared_at": cleared} for d, title, cleared in rows],
            "keep_days": s.history_days,
            "can_repeat": role_at_least(user.role, Role(s.manual_role))}


@router.post("/deliveries/{delivery_id}/repeat", status_code=202)
async def repeat(delivery_id: uuid.UUID, request: Request, user: User = Depends(current_user),
                 db: AsyncSession = Depends(get_db)) -> dict:
    """Say an earlier announcement again on the same speaker (for when nobody caught it)."""
    reg = _reg(request)
    s = settings_from(reg)
    if not role_at_least(user.role, Role(s.manual_role)):
        raise HTTPException(403, detail={"code": "forbidden", "required_role": s.manual_role})
    old = await db.get(Delivery, delivery_id)
    if old is None:
        raise HTTPException(404, detail={"code": "not_found", "message": "That announcement is no longer in the log."})
    dest = s.destination(old.destination_key)
    if dest is None or not dest.enabled:
        raise HTTPException(400, detail={"code": "no_destination", "message": f"{old.destination_name} is not turned on."})
    now = ha_cache.now()
    d = await enqueue(db, s, _new("manual", dest, "info", old.message, now, by=user.id), now)
    audit.record(db, "announcement.repeat", actor_id=user.id, target=f"{MODULE}:{dest.key}",
                 detail={"of": str(old.id), "message": old.message[:120]})
    return {"deliveries": await _queue_now(db, reg, [d]), "note": ACCEPTED_NOTE}


class ManualIn(BaseModel):
    message: str = Field(min_length=1, max_length=logic.MAX_TEXT)
    destinations: list[str] = Field(default_factory=list, max_length=20, title="Destination keys (empty = all enabled)")


class TestIn(BaseModel):
    message: str | None = Field(None, max_length=logic.MAX_TEXT)


async def _queue_now(db: AsyncSession, reg, deliveries: list[Delivery]) -> list[dict]:
    """Play right away if the speakers are free (otherwise the worker does it within a second)."""
    await db.commit()
    ids = [d.id for d in deliveries]
    try:
        await process_queue(db, reg)
    except Exception:  # noqa: BLE001
        log.exception("announcement queue pass failed")
    rows = (await db.execute(select(Delivery).where(Delivery.id.in_(ids)))).scalars().all()
    for r in rows:
        await db.refresh(r)
    return [delivery_out(r) for r in sorted(rows, key=lambda r: r.destination_name)]


@router.post("/announce", status_code=202)
async def announce(body: ManualIn, request: Request, user: User = Depends(current_user),
                   db: AsyncSession = Depends(get_db)) -> dict:
    """A spoken message typed by a person ("Dinner is ready"). Ignores alert filters and quiet hours."""
    reg = _reg(request)
    s = settings_from(reg)
    if not role_at_least(user.role, Role(s.manual_role)):
        raise HTTPException(403, detail={"code": "forbidden", "required_role": s.manual_role})
    dests = [d for d in s.destinations if d.enabled and (not body.destinations or d.key in body.destinations)]
    unknown = sorted(set(body.destinations) - {d.key for d in s.destinations})
    if unknown or not dests:
        raise HTTPException(400, detail={"code": "no_destination",
                                         "message": f"Unknown destination {', '.join(unknown)}." if unknown
                                         else "No destination is turned on."})
    now = ha_cache.now()
    out = [await enqueue(db, s, _new("manual", d, "info", logic.render(s.template_manual, {"message": body.message,
                                                                                         "destination": d.name}),
                                     now, by=user.id), now) for d in dests]
    if not any(d.message for d in out):
        raise HTTPException(400, detail={"code": "empty", "message": "Nothing to say."})
    audit.record(db, "announcement.manual", actor_id=user.id, target=MODULE,
                 detail={"destinations": [d.key for d in dests], "message": body.message[:120]})
    return {"deliveries": await _queue_now(db, reg, out), "note": ACCEPTED_NOTE}


@router.post("/destinations/{key}/test", status_code=202)
async def test_destination(key: str, request: Request, body: TestIn | None = None,
                           user: User = Depends(require_role(Role.admin)), db: AsyncSession = Depends(get_db)) -> dict:
    """Play a test message on one destination now (also when it is turned off, to try it before enabling)."""
    reg = _reg(request)
    s = settings_from(reg)
    dest = s.destination(key)
    if dest is None:
        raise HTTPException(404, detail={"code": "not_found", "message": "No such destination. Save the settings first."})
    text = logic.clean_text((body.message if body and body.message else "") or
                            f"This is a test announcement from RV Command Center on the {dest.name}.")
    now = ha_cache.now()
    d = await enqueue(db, s, _new("test", dest, "info", text, now, by=user.id), now)
    audit.record(db, "announcement.test", actor_id=user.id, target=f"{MODULE}:{key}")
    return {"deliveries": await _queue_now(db, reg, [d]), "note": ACCEPTED_NOTE}


@router.post("/queue/clear")
async def clear_queue(request: Request, user: User = Depends(require_role(Role.adult)),
                      db: AsyncSession = Depends(get_db)) -> dict:
    """Stop everything that is waiting (what is already playing cannot be taken back)."""
    now = ha_cache.now()
    rows = (await db.execute(select(Delivery).where(Delivery.status == "queued"))).scalars().all()
    for d in rows:
        d.status, d.detail, d.finished_at = "cancelled", "Cleared by a person.", now
    audit.record(db, "announcement.queue_cleared", actor_id=user.id, target=MODULE, detail={"count": len(rows)})
    await db.commit()
    await _changed()
    return {"cancelled": len(rows)}


manifest = ModuleManifest(
    id=MODULE, name="Announcements", version="0.2.0",
    description="Speaks alerts on Home Assistant speakers (Piper TTS, Sonos announce with music resuming): per-speaker "
                "volume, severity and module filters, quiet hours, cool-downs, templates, recovery messages, repeats "
                "for unacknowledged critical alerts, manual and test announcements, a log of everything spoken "
                "(with Say again) and a delivery history. "
                "Listens to the Alerts module's events; never changes how alerts are raised.",
    depends_on=("alerts", "homeassistant"), default_enabled=False, settings_model=AnnouncementSettings,
    nav=[NavEntry(id="announcements.page", label="Announcements", path="/announcements", icon="speaker", min_role="adult")],
    router=router,
    jobs=[JobSpec(name="worker", interval_seconds=1, run=worker_job)],
    event_handlers={"alert.raised": _isolated(handle_raised), "alert.cleared": _isolated(handle_cleared),
                    "alert.acknowledged": _isolated(handle_acknowledged)},
)


def _reset() -> None:
    """Tests: forget in-memory state."""
    _busy_until.clear()
    _maintenance["at"] = 0.0
