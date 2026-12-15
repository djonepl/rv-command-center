"""Security & Cameras: the Blink cameras and Sync Module, through Home Assistant.

RV Central never talks to Blink. Metadata comes from the Home Assistant module's shared cache
(live over its WebSocket); images come through Home Assistant's camera proxy and are served to
browsers by RV Central, so the browser never sees the Home Assistant token or Blink.

Battery first: Home Assistant's cached state is read, never a forced Blink update. Every
check_seconds (60 s by default), and when Home Assistant reports a change, each camera's
thumbnail timestamp is compared with the one of the stored image; the image is downloaded only
when that timestamp changed or no image is stored. Fresh captures happen only when someone presses
Capture: never automatically, never repeated, rate-limited per camera, one at a time per camera.
No streaming, recording or clip downloads.

A capture is request-and-verify: the current thumbnail time and image hash are noted, Blink is
asked for a snapshot (blink.trigger_camera), and Home Assistant is checked every few seconds until
a new thumbnail time or a different image arrives, or the timeout passes ("Capture requested — no
new image received"). The previous image stays visible throughout. Home Assistant answering the
request with an empty list does not mean it failed.

Arming and disarming are not available here.
"""

import asyncio
import hashlib
import logging
import time
import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters import AdapterError, AdapterTimeout
from rvcc.core import audit
from rvcc.core import images
from rvcc.core.contract import AlertCondition, CardSpec, JobContext, JobSpec, ModuleManifest, NavEntry
from rvcc.core.deps import current_user, require_role
from rvcc.core.events import Event
from rvcc.core.models import Role, User, role_at_least
from rvcc.core.realtime import hub
from rvcc.db import db as database
from rvcc.db import get_db
from rvcc.modules import homeassistant as ha
from rvcc.modules.homeassistant import MODULE as HA, connection_info
from rvcc.modules.homeassistant import cache as ha_cache
from rvcc.modules.homeassistant.models import HAEntity

from . import logic
from .models import CameraSnapshot

log = logging.getLogger("rvcc.cameras")

MODULE = "cameras"
RoleName = Literal["viewer", "member", "adult", "admin"]
NO_NEW_IMAGE = "Capture requested — no new image received."


class FloorplanPosition(BaseModel):
    x: float = Field(ge=0, le=100, title="Across the floorplan (%)")
    y: float = Field(ge=0, le=100, title="Down the floorplan (%)")


class CameraConfig(BaseModel):
    key: str = Field(min_length=1, max_length=32, pattern=r"^[a-z0-9_-]+$", title="Short id")
    entity_id: str = Field(min_length=8, max_length=255, title="Home Assistant camera")
    name: str = Field(min_length=1, max_length=60, title="Display name")
    enabled: bool = Field(True, title="Shown in RV Central")
    dashboard: bool = Field(True, title="Count on the dashboard card")
    order: int = Field(100, ge=0, le=100000, title="Display order")
    low_battery_alert: bool = Field(True, title="Alert when the battery is low")
    floorplan: FloorplanPosition | None = Field(None, title="Floorplan position")

    @field_validator("entity_id")
    @classmethod
    def _entity(cls, v: str) -> str:
        v = v.strip()
        if not v.startswith("camera.") or " " in v or "/" in v or "?" in v:
            raise ValueError(f"{v!r} is not a camera.… entity.")
        return v


def default_cameras() -> list[CameraConfig]:
    return [CameraConfig(key="front", entity_id="camera.outside_front", name="Front", order=10),
            CameraConfig(key="back", entity_id="camera.outside_back", name="Back", order=20),
            CameraConfig(key="front_door", entity_id="camera.outside_front_door", name="Front Door", order=30)]


class CamerasSettings(BaseModel):
    cameras: list[CameraConfig] = Field(default_factory=default_cameras, max_length=40, title="Cameras")
    sync_module: str | None = Field("alarm_control_panel.blink_rv_home", title="Sync Module entity")
    discover: bool = Field(True, title="Also show other Blink cameras",
                           description="Camera entities whose brand is Blink that are not listed above.")
    view_role: RoleName = Field("viewer", title="Who can see the cameras")
    check_seconds: int = Field(60, ge=15, le=3600, title="Re-read each camera's image from Home Assistant every (seconds)",
                               description="Gets the image Home Assistant already has (also after captures in the Blink "
                                           "app or Home Assistant); never wakes the cameras.")
    capture_enabled: bool = Field(True, title="Allow manual snapshots")
    capture_role: RoleName = Field("member", title="Who can request a snapshot")
    capture_request_timeout_seconds: int = Field(120, ge=10, le=300, title="Snapshot: wait for Home Assistant to answer the request (seconds)",
                                                 description="A request that takes longer is not a failure; RV Central keeps checking for the new image.")
    capture_timeout_seconds: int = Field(360, ge=10, le=1800, title="Snapshot: wait for the new image (seconds)",
                                         description="Blink can take several minutes to deliver the new picture to Home "
                                                     "Assistant. After this the normal image refresh carries on.")
    capture_metadata_poll_seconds: int = Field(10, ge=2, le=120, title="Snapshot: check the camera's thumbnail time every (seconds)")
    capture_image_poll_seconds: int = Field(15, ge=2, le=300, title="Snapshot: download the image to compare every (seconds)")
    capture_sync_notice_seconds: int = Field(30, ge=5, le=300, title="Snapshot: say it's waiting for Blink after (seconds)")
    capture_min_interval_seconds: int = Field(60, ge=10, le=3600, title="Snapshot: at most one per camera every (seconds)")
    alerts: bool = Field(True, title="Raise alerts (low battery, Sync Module offline)")

    @field_validator("sync_module")
    @classmethod
    def _sync(cls, v: str | None) -> str | None:
        v = (v or "").strip() or None
        if v and not v.startswith("alarm_control_panel."):
            raise ValueError("The Sync Module needs an alarm_control_panel.… entity.")
        return v

    @model_validator(mode="after")
    def _unique(self):
        keys = [c.key for c in self.cameras]
        if len(keys) != len(set(keys)):
            raise ValueError("Each camera needs its own short id.")
        ids = [c.entity_id for c in self.cameras]
        if len(ids) != len(set(ids)):
            raise ValueError("Each camera entity can be listed once.")
        return self


def settings_from(registry) -> CamerasSettings:
    return CamerasSettings.model_validate(registry.settings_for(MODULE) if registry is not None else {})


async def _broadcast() -> None:
    await hub.broadcast(Event(id=uuid.uuid4(), type="telemetry.updated", payload={"module": MODULE},
                              created_at=ha_cache.now()))


# ---- which cameras ---------------------------------------------------------------------------------
async def cameras(session: AsyncSession, s: CamerasSettings) -> list[CameraConfig]:
    """Enabled configured cameras, then (if discover is on) Blink cameras not configured at all."""
    out = sorted([c for c in s.cameras if c.enabled], key=lambda c: (c.order, c.name.lower()))
    if s.discover:
        configured = {c.entity_id for c in s.cameras}
        keys = {c.key for c in s.cameras}
        rows = (await session.execute(select(HAEntity).where(HAEntity.domain == "camera", HAEntity.present.is_(True)))).scalars()
        for r in sorted(rows, key=lambda r: r.entity_id):
            brand = (r.attributes or {}).get("brand")
            if r.entity_id in configured or not isinstance(brand, str) or brand.lower() != "blink":
                continue
            key = logic.key_for(r.entity_id)
            while key in keys:
                key = (key[:29] + "_" + str(len(keys)))[:32]
            keys.add(key)
            out.append(CameraConfig(key=key, entity_id=r.entity_id, name=(r.friendly_name or key)[:60], order=100000))
    return out


async def _camera(session: AsyncSession, s: CamerasSettings, key: str) -> CameraConfig:
    for c in await cameras(session, s):
        if c.key == key:
            return c
    raise HTTPException(404, detail={"code": "unknown_camera", "message": f"No camera {key}."})


def watched_ids(s: CamerasSettings) -> set[str]:
    ids = {c.entity_id for c in s.cameras if c.enabled}
    if s.sync_module:
        ids.add(s.sync_module)
    return ids


# ---- images ------------------------------------------------------------------------------------------
_locks: dict[str, asyncio.Lock] = {}


def _lock(entity_id: str) -> asyncio.Lock:
    return _locks.setdefault(entity_id, asyncio.Lock())


async def _snapshot(session: AsyncSession, entity_id: str) -> CameraSnapshot:
    row = await session.get(CameraSnapshot, entity_id)
    if row is None:
        row = CameraSnapshot(entity_id=entity_id)
        session.add(row)
    return row


async def fetch_image(session: AsyncSession, registry, entity_id: str, thumbnail_at: datetime | None) -> bool:
    """Download the camera's image from Home Assistant now (never RV Central's stored copy) and store it.

    Returns True if the bytes differ from the stored image. The stored image, its hash (the browser's
    image revision) and its times are replaced in one commit. A failed download keeps the previous image.
    """
    try:
        ctype, data = await ha.camera_image(session, registry, entity_id)
        try:
            ctype, w, h = images.inspect(data)
        except images.BadImage as exc:
            raise AdapterError(f"Home Assistant did not send a usable image ({exc})") from exc
    except (AdapterError, ha.NotSetUp, ha.NotAllowed) as exc:
        row = await _snapshot(session, entity_id)
        row.last_error, row.last_error_at = str(exc)[:500], ha_cache.now()
        await session.commit()
        log.info("camera %s: image retrieval failed: %s", entity_id, exc)
        raise
    digest = hashlib.sha256(data).hexdigest()
    row = await _snapshot(session, entity_id)
    changed = digest != row.sha256
    now = ha_cache.now()
    if changed:
        old = row.sha256
        new_ts = thumbnail_at is not None and thumbnail_at != row.thumbnail_at
        row.data, row.content_type, row.sha256, row.width, row.height = data, ctype, digest, w, h
        row.image_changed_at = now
        # Only a new thumbnail time says when the picture was taken; otherwise we only know when it arrived.
        row.image_time_source = "thumbnail" if (new_ts or old is None) and thumbnail_at is not None else "received"
        log.info("camera %s: cached image replaced (hash %s -> %s, revision %s, thumbnail %s, %d bytes)",
                 entity_id, (old or "none")[:12], digest[:12], digest[:16],
                 thumbnail_at.isoformat() if thumbnail_at else "none", len(data))
        if row.capture_result == "awaiting_snapshot" and entity_id not in _capturing:
            # The picture arrived after the verification window: the regular refresh confirms it.
            row.capture_result, row.capture_message = "confirmed", MESSAGES["confirmed"]
            row.capture_detail, row.capture_confirmed_at = "The new image arrived after the verification period", now
            log.info("camera %s: capture confirmed late by the regular image refresh", entity_id)
    row.retrieved_at = now
    row.thumbnail_at = thumbnail_at
    row.last_error = row.last_error_at = None
    await session.commit()
    return changed


async def check_camera(session: AsyncSession, registry, cam: CameraConfig, *, force: bool = False) -> bool:
    """Bring the stored image up to date with Home Assistant. Returns True if the image changed.

    Without force, the image is downloaded only when the cached thumbnail time differs from the stored
    one or no image is stored (used on every Home Assistant change). With force (the periodic refresh)
    it is always downloaded and compared by hash, because the picture can change without a new
    thumbnail time. Either way only Home Assistant's copy is read: the camera is never woken.
    """
    async with _lock(cam.entity_id):
        rows = await ha_cache.get_states(session, [cam.entity_id])
        r = rows.get(cam.entity_id)
        if r is None or not r.present:
            return False
        ts = logic.thumbnail_time((r.attributes or {}).get("thumbnail"))
        row = await session.get(CameraSnapshot, cam.entity_id)
        have = row is not None and row.data is not None
        if not force and have and (ts is None or ts == row.thumbnail_at):
            return False
        try:
            return await fetch_image(session, registry, cam.entity_id, ts)
        except (AdapterError, ha.NotSetUp, ha.NotAllowed):
            return False


async def check_all(session: AsyncSession, registry, *, force: bool = False) -> int:
    s = settings_from(registry)
    n = 0
    for cam in await cameras(session, s):
        if cam.entity_id in _capturing:
            continue  # the capture check is reading it every few seconds
        n += await check_camera(session, registry, cam, force=force)
    return n


async def check_job(ctx: JobContext) -> None:
    """Every check_seconds: re-read each camera's image from Home Assistant and keep it if it changed."""
    reg = ctx.registry
    if reg is None or not reg.is_enabled(HA):
        return
    async with database.session() as session:
        if await check_all(session, reg, force=True):
            await _broadcast()


_check_task: dict[str, asyncio.Task] = {}


async def _on_ha_update(session: AsyncSession, changed: set[str], registry) -> None:
    """A camera entity changed (a new thumbnail after a capture in the Blink app or Home Assistant, say):
    fetch the new image soon, then tell the screens."""
    s = settings_from(registry)
    ours = watched_ids(s)
    if changed and not changed & ours and not any(e.startswith("camera.") for e in changed):
        return
    await _broadcast()
    if registry is None or not registry.jobs_active:
        return
    task = _check_task.get("all")
    if task is not None and not task.done():
        return

    async def run() -> None:
        await asyncio.sleep(1.0)
        async with database.session() as session2:
            if await check_all(session2, registry):
                await _broadcast()

    _check_task["all"] = asyncio.create_task(run(), name="cameras:check")


ha_cache.on_update(MODULE, _on_ha_update)


# ---- manual capture ------------------------------------------------------------------------------------
# One background task per camera does the whole capture: it sends blink.trigger_camera once (with a
# long, service-specific timeout) and, at the same time, checks Home Assistant: the camera's thumbnail
# time every capture_metadata_poll_seconds and the image itself every capture_image_poll_seconds. Only
# a different image (by SHA-256) confirms the capture. The request is never sent twice, and nothing
# else (no homeassistant.update_entity) is sent either. Blink can take minutes to hand the picture to
# Home Assistant, so running out of time is not a failure: the normal refresh keeps reading the image,
# and if it changes later the capture is confirmed then.
PENDING = ("requesting", "waiting", "timed_out_checking", "syncing")
_capturing: dict[str, asyncio.Task] = {}
_capture_all: dict[str, asyncio.Task] = {}

MESSAGES = {
    "requesting": "Requesting capture…",
    "waiting": "Waiting for new image…",
    "timed_out_checking": "Request timed out — checking for new image…",
    "syncing": "Capture requested — waiting for Blink synchronization.",
    "confirmed": "Capture confirmed.",
    "awaiting_snapshot": "Waiting for updated snapshot",
    "no_new_image": "No new image received within the verification period.",  # 0.15.2 rows only
    "rejected": "Capture request rejected.",
}


class CaptureRefused(Exception):
    def __init__(self, status: int, code: str, message: str, retry_after: int | None = None) -> None:
        super().__init__(message)
        self.status, self.code, self.retry_after = status, code, retry_after


async def _set_capture(entity_id: str, result: str, *, detail: str | None = None, finished: bool = False,
                       confirmed: bool = False) -> None:
    async with database.session() as session:
        row = await _snapshot(session, entity_id)
        row.capture_result, row.capture_message = result, MESSAGES[result]
        if detail is not None:
            row.capture_detail = detail[:300]
        now = ha_cache.now()
        if finished:
            row.capture_finished_at = now
        if confirmed:
            row.capture_confirmed_at = now
        await session.commit()
    await _broadcast()


async def start_capture(session: AsyncSession, registry, cam: CameraConfig, user: User | None) -> asyncio.Task:
    """Note the current image, then request and verify a new one in the background. Answers at once.

    Raises CaptureRefused (disabled, already pending, too soon).
    """
    s = settings_from(registry)
    if not s.capture_enabled:
        raise CaptureRefused(403, "capture_disabled", "Manual snapshots are turned off in settings.")
    running = _capturing.get(cam.entity_id)
    if running is not None and not running.done():
        raise CaptureRefused(409, "capture_pending", f"A snapshot of {cam.name} is already on its way.")
    row = await _snapshot(session, cam.entity_id)
    now = ha_cache.now()
    if row.capture_requested_at is not None:
        wait = s.capture_min_interval_seconds - (now - row.capture_requested_at).total_seconds()
        if wait > 0:
            raise CaptureRefused(429, "rate_limited", f"Wait {int(wait) + 1} s before asking {cam.name} again.",
                                 int(wait) + 1)
    cached = (await ha_cache.get_states(session, [cam.entity_id])).get(cam.entity_id)
    base_ts = logic.thumbnail_time((cached.attributes or {}).get("thumbnail")) if cached else None
    base_ts = base_ts or row.thumbnail_at
    base_hash = row.sha256
    row.capture_requested_at, row.capture_finished_at = now, None
    row.capture_result, row.capture_message, row.capture_detail = "requesting", MESSAGES["requesting"], None
    if user is not None:
        audit.record(session, "cameras.capture_requested", actor_id=user.id, target=cam.entity_id)
    await session.commit()
    task = asyncio.create_task(_capture(registry, cam, base_ts, base_hash, s), name=f"cameras:capture:{cam.entity_id}")
    _capturing[cam.entity_id] = task
    await _broadcast()
    return task


async def _request(registry, cam: CameraConfig, s: CamerasSettings) -> tuple[str, str]:
    """Send blink.trigger_camera once. Returns (outcome, detail): ok, timeout or rejected."""
    t0 = time.monotonic()
    try:
        async with database.session() as session:
            await ha.call_service(session, registry, "blink", "trigger_camera", {"entity_id": cam.entity_id},
                                  timeout=float(s.capture_request_timeout_seconds))
        outcome, detail = "ok", "Home Assistant accepted the request"
    except AdapterTimeout:
        outcome, detail = "timeout", f"Home Assistant did not answer within {s.capture_request_timeout_seconds} s"
    except (AdapterError, ha.NotSetUp, ha.NotAllowed) as exc:
        outcome, detail = "rejected", str(exc)
    took = time.monotonic() - t0
    log.info("camera %s: blink.trigger_camera %s after %.1f s (%s)", cam.entity_id, outcome, took, detail)
    return outcome, f"{detail} ({took:.0f} s)"


async def _capture(registry, cam: CameraConfig, base_ts: datetime | None, base_hash: str | None,
                   s: CamerasSettings) -> str:
    """Request once, verify independently. Never re-sends the request."""
    eid = cam.entity_id
    log.info("camera %s: capture started (thumbnail %s, hash %s, verifying for %d s)", eid,
             base_ts.isoformat() if base_ts else "none", (base_hash or "none")[:12], s.capture_timeout_seconds)
    request = asyncio.create_task(_request(registry, cam, s), name=f"cameras:trigger:{eid}")
    start = time.monotonic()
    deadline = start + s.capture_timeout_seconds
    notice_at = start + s.capture_sync_notice_seconds
    next_meta = start + s.capture_metadata_poll_seconds
    next_image = start + s.capture_image_poll_seconds
    seen_ts = base_ts
    result, detail, phase, answered = "awaiting_snapshot", None, "requesting", False
    try:
        while True:
            # The request's outcome changes what the screen says, never whether we keep looking.
            if not answered and request.done():
                answered = True
                outcome, detail = request.result()
                if outcome == "rejected":
                    result = "rejected"
                    break
                if phase != "syncing":
                    phase = "waiting" if outcome == "ok" else "timed_out_checking"
                await _set_capture(eid, phase, detail=detail)
            now = time.monotonic()
            if phase != "syncing" and now >= notice_at:
                phase = "syncing"
                await _set_capture(eid, phase)
            if now >= deadline:
                break
            fetch = now >= next_image
            if now >= next_meta:
                next_meta = now + s.capture_metadata_poll_seconds
                ts = await _read_thumbnail_time(registry, eid)
                if ts is not None and ts != seen_ts:
                    log.info("camera %s: new thumbnail time %s (was %s); fetching the image", eid,
                             ts.isoformat(), seen_ts.isoformat() if seen_ts else "none")
                    seen_ts, fetch = ts, True
            if fetch:
                next_image = time.monotonic() + s.capture_image_poll_seconds
                if await _check_image(registry, eid, seen_ts, base_ts, base_hash):
                    result = "confirmed"
                    break
            now = time.monotonic()
            wake = min(next_meta, next_image, deadline, notice_at if phase != "syncing" else deadline)
            wait = max(0.0, wake - now)
            if not answered:
                await asyncio.wait({request}, timeout=wait)
            else:
                await asyncio.sleep(wait)
    finally:
        # The request task is left to finish on its own (only its log line is still to come); never re-sent.
        if result == "awaiting_snapshot":
            detail = (f"No new image within {s.capture_timeout_seconds} s; the regular image refresh keeps checking"
                      + ("" if request.done() else ". Home Assistant had not answered the request yet"))
        await _set_capture(eid, result, detail=detail, finished=True, confirmed=result == "confirmed")
        _capturing.pop(eid, None)
    log.info("camera %s: capture %s after %.0f s", eid, result, time.monotonic() - start)
    return result


async def _read_thumbnail_time(registry, eid: str) -> datetime | None:
    """Home Assistant's current state of the camera (what it already knows; Blink is not asked)."""
    async with database.session() as session:
        try:
            state = await ha.read_state(session, registry, eid)
        except (AdapterError, ha.NotSetUp, ha.NotAllowed) as exc:
            log.info("camera %s: capture check: state read failed: %s", eid, exc)
            return None
    return logic.thumbnail_time(((state or {}).get("attributes") or {}).get("thumbnail"))


async def _check_image(registry, eid: str, ts: datetime | None, base_ts: datetime | None,
                       base_hash: str | None) -> bool:
    """Download the image from Home Assistant; True when its SHA-256 differs from the one before capture."""
    async with database.session() as session:
        try:
            async with _lock(eid):
                await fetch_image(session, registry, eid, ts)
                row = await session.get(CameraSnapshot, eid)
        except (AdapterError, ha.NotSetUp, ha.NotAllowed) as exc:
            log.info("camera %s: capture check failed: %s", eid, exc)
            return False
    digest = row.sha256 if row else None
    log.info("camera %s: capture check: thumbnail %s -> %s, hash %s -> %s", eid,
             base_ts.isoformat() if base_ts else "none", ts.isoformat() if ts else "none",
             (base_hash or "none")[:12], (digest or "none")[:12])
    if digest is not None and digest != base_hash:
        await _broadcast()
        return True
    return False


# ---- views -------------------------------------------------------------------------------------------------
async def _floorplan(registry) -> dict | None:
    if registry is None or not registry.is_enabled("compass"):
        return None
    from rvcc.modules.compass.models import CompassFloorplan  # the RV floorplan is shared with Compass Connect

    async with database.session() as session:
        row = await session.get(CompassFloorplan, 1)
        return {"width": row.width, "height": row.height, "version": row.version} if row else None


def camera_view(cam: CameraConfig, r: HAEntity | None, snap: CameraSnapshot | None, s: CamerasSettings,
                user: User | None, now: datetime) -> dict:
    present = bool(r and r.present)
    attrs = (r.attributes or {}) if present else {}
    state = r.state if present else None
    available = present and (state or "").strip().lower() not in logic.UNAVAILABLE
    capturing = cam.entity_id in _capturing
    retry_after = None
    if snap and snap.capture_requested_at:
        left = s.capture_min_interval_seconds - (now - snap.capture_requested_at).total_seconds()
        retry_after = int(left) + 1 if left > 0 else None
    can_capture = bool(user and s.capture_enabled and role_at_least(user.role, Role(s.capture_role)))
    blocked = (None if can_capture else "Manual snapshots are turned off." if not s.capture_enabled
               else f"Needs the {s.capture_role} role.")
    has_image = bool(snap and snap.data is not None)
    return {
        "key": cam.key, "entity_id": cam.entity_id, "name": cam.name, "order": cam.order, "dashboard": cam.dashboard,
        "source": "configured" if any(c.key == cam.key for c in s.cameras) else "discovered",
        "present": present, "available": available, "ha_state": state,
        **logic.readings(attrs),
        "thumbnail_at": logic.thumbnail_time(attrs.get("thumbnail")) if present else (snap.thumbnail_at if snap else None),
        "metadata_updated_at": r.last_updated if present else None,
        "image": {
            "available": has_image, "version": snap.sha256[:16] if has_image else None,
            "width": snap.width if has_image else None, "height": snap.height if has_image else None,
            "thumbnail_at": snap.thumbnail_at if snap else None,  # thumbnail time reported with the stored image
            # When the stored picture was taken, if known ("thumbnail"), else when it arrived ("received").
            "time_source": (snap.image_time_source or "thumbnail") if has_image else None,
            "taken_at": ((snap.image_changed_at if snap.image_time_source == "received" else snap.thumbnail_at)
                         if has_image else None),
            "retrieved_at": snap.retrieved_at if snap else None,
            "changed_at": snap.image_changed_at if snap else None,
            "last_error": snap.last_error if snap else None, "last_error_at": snap.last_error_at if snap else None,
        },
        "capture": {
            "status": ((snap.capture_result if snap and snap.capture_result in PENDING else "requesting") if capturing
                       else (snap.capture_result if snap and snap.capture_result not in PENDING else None)),
            "pending": capturing,
            "detail": snap.capture_detail if snap else None,
            "confirmed_at": snap.capture_confirmed_at if snap else None,
            "requested_at": snap.capture_requested_at if snap else None,
            "finished_at": snap.capture_finished_at if snap else None,
            "message": (snap.capture_message if snap and (capturing or snap.capture_result not in PENDING) else None),
            "can_capture": can_capture and available and not capturing and retry_after is None,
            "blocked_reason": blocked, "retry_after": retry_after,
        },
        "floorplan": cam.floorplan.model_dump() if cam.floorplan else None,
        "diagnostics": logic.diagnostics(attrs) | {"entity_id": cam.entity_id, "ha_state": state,
                                                    "ha_last_changed": r.last_changed if present else None},
    }


async def snapshot(session: AsyncSession, registry, user: User | None) -> dict:
    s = settings_from(registry)
    cams = await cameras(session, s)
    ids = [c.entity_id for c in cams] + ([s.sync_module] if s.sync_module else [])
    rows = await ha_cache.get_states(session, ids)
    snaps = {r.entity_id: r for r in (await session.execute(
        select(CameraSnapshot).where(CameraSnapshot.entity_id.in_([c.entity_id for c in cams])))).scalars()}
    now = ha_cache.now()
    views = [camera_view(c, rows.get(c.entity_id), snaps.get(c.entity_id), s, user, now) for c in cams]
    sm = rows.get(s.sync_module) if s.sync_module else None
    sync = logic.sync_module(sm.state if sm else None, (sm.attributes or {}) if sm else {}, bool(sm and sm.present))
    sync |= {"entity_id": s.sync_module, "configured": bool(s.sync_module),
             "metadata_updated_at": sm.last_updated if sm and sm.present else None}
    conn = await connection_info(session, registry)
    counted = [v for v in views if v["dashboard"]]
    return {
        "at": now, "cameras": views, "sync_module": sync,
        "summary": {"cameras": len(counted), "low_battery": sum(1 for v in counted if v["battery_low"]),
                    "unavailable": sum(1 for v in counted if not v["available"]),
                    "connectivity": sync["connectivity"], "armed": sync["armed"]},
        "ha": {"state": conn["state"], "live": conn["live"]["state"]},
        "settings": {"check_seconds": s.check_seconds, "capture_timeout_seconds": s.capture_timeout_seconds,
                     "capture_min_interval_seconds": s.capture_min_interval_seconds, "capture_enabled": s.capture_enabled},
        "floorplan": await _floorplan(registry),
        "capture_all_running": bool(_capture_all.get("all") and not _capture_all["all"].done()),
    }


# ---- alerts ----------------------------------------------------------------------------------------------
async def alert_conditions(session: AsyncSession, registry) -> list[AlertCondition]:
    s = settings_from(registry)
    if not s.alerts:
        return []
    out = []
    cams = await cameras(session, s)
    rows = await ha_cache.get_states(session, [c.entity_id for c in cams] + ([s.sync_module] if s.sync_module else []))
    for c in cams:
        r = rows.get(c.entity_id)
        if c.low_battery_alert and r and r.present and logic.battery_status(r.attributes or {}) == "low":
            out.append(AlertCondition(f"cameras:battery:{c.key}", "warning", f"{c.name} camera battery low",
                                      "Blink reports the battery as low. Replace the batteries soon.", MODULE, c.entity_id))
    sm = rows.get(s.sync_module) if s.sync_module else None
    if sm is not None and sm.present:
        sync = logic.sync_module(sm.state, sm.attributes or {}, True)
        if sync["connectivity"] not in ("online", "unknown"):
            out.append(AlertCondition("cameras:sync_module", "warning", "Blink Sync Module offline",
                                      f"{sync['name'] or 'Sync Module'} reports {sync['connectivity']}.", MODULE, s.sync_module))
    return out


# ---- API -----------------------------------------------------------------------------------------------------
router = APIRouter(prefix="/api/cameras", tags=["cameras"])


def _viewer(request: Request, user: User) -> CamerasSettings:
    s = settings_from(request.app.state.registry)
    if not role_at_least(user.role, Role(s.view_role)):
        raise HTTPException(403, detail={"code": "forbidden", "required_role": s.view_role})
    return s


def _ha_error(exc: Exception) -> HTTPException:
    if isinstance(exc, ha.NotSetUp):
        return HTTPException(400, detail={"code": "not_set_up", "message": f"Home Assistant is not set up: {exc}"})
    if isinstance(exc, ha.NotAllowed):
        return HTTPException(400, detail={"code": "not_allowed", "message": str(exc)})
    return HTTPException(502, detail={"code": "homeassistant_error", "message": str(exc)})


@router.get("/current")
async def current(request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    _viewer(request, user)
    return await snapshot(db, request.app.state.registry, user)


@router.get("/{key}/image")
async def image(key: str, request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> Response:
    """The last image retrieved for the camera, served by RV Central (no Home Assistant token in the browser)."""
    s = _viewer(request, user)
    cam = await _camera(db, s, key)
    row = await db.get(CameraSnapshot, cam.entity_id)
    if row is None or row.data is None:
        try:
            await check_camera(db, request.app.state.registry, cam, force=True)
        except Exception:  # noqa: BLE001  (no image yet is answered below)
            pass
        row = await db.get(CameraSnapshot, cam.entity_id)
        if row is None or row.data is None:
            raise HTTPException(404, detail={"code": "no_image", "message": "No image from this camera yet."})
    etag = f'"cam-{row.sha256[:16]}"'
    headers = {"ETag": etag, "Cache-Control": "private, no-cache, must-revalidate"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return Response(row.data, media_type=row.content_type or "image/jpeg", headers=headers)


@router.post("/{key}/refresh")
async def refresh_image(key: str, request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Download the image Home Assistant has now (does not ask the camera for a new one)."""
    s = _viewer(request, user)
    cam = await _camera(db, s, key)
    reg = request.app.state.registry
    rows = await ha_cache.get_states(db, [cam.entity_id])
    r = rows.get(cam.entity_id)
    ts = logic.thumbnail_time((r.attributes or {}).get("thumbnail")) if r and r.present else None
    try:
        async with _lock(cam.entity_id):
            changed = await fetch_image(db, reg, cam.entity_id, ts)
    except (AdapterError, ha.NotSetUp, ha.NotAllowed) as exc:
        raise _ha_error(exc) from exc
    await _broadcast()
    return {"changed": changed}


def _refused(exc: CaptureRefused) -> HTTPException:
    detail = {"code": exc.code, "message": str(exc)}
    if exc.retry_after:
        detail["retry_after"] = exc.retry_after
    return HTTPException(exc.status, detail=detail,
                         headers={"Retry-After": str(exc.retry_after)} if exc.retry_after else None)


@router.post("/{key}/capture", status_code=202)
async def capture(key: str, request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Request a new snapshot. Answers at once; the camera tile shows the check's progress and result."""
    s = _viewer(request, user)
    if not role_at_least(user.role, Role(s.capture_role)):
        raise HTTPException(403, detail={"code": "forbidden", "required_role": s.capture_role})
    cam = await _camera(db, s, key)
    try:
        await start_capture(db, request.app.state.registry, cam, user)
    except CaptureRefused as exc:
        raise _refused(exc) from exc
    except (AdapterError, ha.NotSetUp, ha.NotAllowed) as exc:
        raise _ha_error(exc) from exc
    return {"status": "pending", "camera": cam.key}


@router.post("/capture-all", status_code=202)
async def capture_all(request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Request snapshots one camera after another (each waits for the previous camera's check to end)."""
    s = _viewer(request, user)
    if not role_at_least(user.role, Role(s.capture_role)):
        raise HTTPException(403, detail={"code": "forbidden", "required_role": s.capture_role})
    if not s.capture_enabled:
        raise HTTPException(403, detail={"code": "capture_disabled", "message": "Manual snapshots are turned off in settings."})
    running = _capture_all.get("all")
    if running is not None and not running.done():
        raise HTTPException(409, detail={"code": "capture_pending", "message": "Snapshots of all cameras are already on their way."})
    reg = request.app.state.registry
    cams = [c for c in await cameras(db, s)]
    rows = await ha_cache.get_states(db, [c.entity_id for c in cams])
    queue, skipped = [], []
    now = ha_cache.now()
    for c in cams:
        r = rows.get(c.entity_id)
        snap = await db.get(CameraSnapshot, c.entity_id)
        if not (r and r.present and (r.state or "").lower() not in logic.UNAVAILABLE):
            skipped.append({"key": c.key, "reason": "unavailable"})
        elif c.entity_id in _capturing:
            skipped.append({"key": c.key, "reason": "already pending"})
        elif snap and snap.capture_requested_at and (now - snap.capture_requested_at).total_seconds() < s.capture_min_interval_seconds:
            skipped.append({"key": c.key, "reason": "asked recently"})
        else:
            queue.append(c)
    user_id = user.id

    async def run() -> None:
        for c in queue:
            async with database.session() as session:
                actor = await session.get(User, user_id)
                try:
                    task = await start_capture(session, reg, c, actor)
                except (CaptureRefused, AdapterError, ha.NotSetUp, ha.NotAllowed) as exc:
                    log.info("capture-all: %s skipped: %s", c.key, exc)
                    continue
            await task

    _capture_all["all"] = asyncio.create_task(run(), name="cameras:capture-all")
    await _broadcast()
    return {"queued": [c.key for c in queue], "skipped": skipped}


class Positions(BaseModel):
    positions: dict[str, FloorplanPosition | None]


@router.put("/positions")
async def set_positions(body: Positions, request: Request, user: User = Depends(require_role(Role.admin)),
                        db: AsyncSession = Depends(get_db)) -> dict:
    """Place (or remove, with null) camera icons on the RV floorplan. A discovered camera is added to the list."""
    reg = request.app.state.registry
    s = settings_from(reg)
    shown = {c.key: c for c in await cameras(db, s)}
    configured = {c.key: c for c in s.cameras}
    unknown = [k for k in body.positions if k not in shown and k not in configured]
    if unknown:
        raise HTTPException(404, detail={"code": "not_found", "message": f"No camera {', '.join(unknown)}."})
    out = []
    for c in s.cameras:
        if c.key in body.positions:
            c = c.model_copy(update={"floorplan": body.positions[c.key]})
        out.append(c)
    for k, pos in body.positions.items():
        if k not in configured:
            out.append(shown[k].model_copy(update={"floorplan": pos}))
    await reg.update_settings(db, MODULE, {"cameras": [c.model_dump(mode="json") for c in out]}, user.id)
    await _broadcast()
    return {"positions": {c.key: c.floorplan.model_dump() for c in out if c.floorplan}}


@router.get("/discovered")
async def discovered(request: Request, _: User = Depends(require_role(Role.admin)), db: AsyncSession = Depends(get_db)) -> dict:
    """For settings: every camera entity Home Assistant has, Blink ones marked, and the alarm panels."""
    rows = (await db.execute(select(HAEntity).where(HAEntity.domain.in_(["camera", "alarm_control_panel"]),
                                                    HAEntity.present.is_(True)).order_by(HAEntity.entity_id))).scalars()
    return {"entities": [{"entity_id": r.entity_id, "name": r.friendly_name, "domain": r.domain, "state": r.state,
                          "brand": (r.attributes or {}).get("brand")} for r in rows]}


manifest = ModuleManifest(
    id=MODULE, name="Security & Cameras", version="0.3.0",
    description="Blink cameras and Sync Module through Home Assistant: last snapshots with their real age, battery "
                "status, signal, temperature and motion, manual snapshots (request and verify), floorplan icons. "
                "No streaming, recording or arming.",
    depends_on=("control_center", HA), settings_model=CamerasSettings,
    nav=[NavEntry(id="cameras.page", label="Cameras", path="/cameras", icon="camera")],
    cards=[CardSpec(id="cameras.summary", title="Security & Cameras", default_order=31)],
    router=router, alert_conditions=alert_conditions,
    jobs=[JobSpec(name="check", interval_seconds=60, run=check_job, interval_setting="check_seconds")],
)


def _reset() -> None:
    """Tests: forget in-memory state."""
    _capturing.clear()
    _capture_all.clear()
    _check_task.clear()

