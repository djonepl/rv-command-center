"""Compass Connect: Grand Design / Lippert OneControl equipment through Home Assistant.

Home Assistant (ha-onecontrol integration, local Bluetooth) stays the only communication layer:
no Bluetooth or Lippert cloud connection here. States come from the Home Assistant module's
shared cache (live over its WebSocket); commands go through its allow-listed call_service().

This is the first module that sends commands. Only lights (on, off, brightness), the water pump
and the tank heater can be controlled, and every request is validated against the equipment
settings: the device must exist, be enabled, not be marked "not installed", be in an enabled
submodule, allow the user's role, be available in Home Assistant, and the Compass gateway must be
healthy. Slides, awnings, leveling and the generator are monitoring only.

Disabling a device or submodule here only changes RV Central. Nothing is ever written to the
Lippert controller's configuration.
"""

import logging
import time
import uuid
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters import AdapterError
from rvcc.core import audit
from rvcc.adapters.homeassistant import parse_history
from rvcc.core.contract import AlertCondition, CardSpec, JobContext, JobSpec, ModuleManifest, NavEntry
from rvcc.core.deps import current_user, require_role
from rvcc.core.events import Event
from rvcc.core.models import ROLE_RANK, Role, User
from rvcc.core.realtime import hub
from rvcc.db import db as database
from rvcc.db import get_db
from rvcc.modules import homeassistant as ha
from rvcc.modules.homeassistant import MODULE as HA, connection_info
from rvcc.modules.homeassistant import cache as ha_cache
from rvcc.modules.homeassistant.models import HAEntity

from . import floorplan as fp
from . import history as hist
from . import state as st
from . import events as ev
from .models import CompassEvent, CompassFloorplan
from .kinds import (DEFAULT_GATEWAY, GATEWAY, KINDS, ROLES, SUBMODULES, SUBMODULES_OFF_BY_DEFAULT, TANK_TYPES,
                    default_devices)

log = logging.getLogger("rvcc.compass")

MODULE = "compass"

RoleName = Literal["viewer", "member", "adult", "admin"]


class FloorplanPosition(BaseModel):
    x: float = Field(ge=0, le=100, title="Across the floorplan (%)")
    y: float = Field(ge=0, le=100, title="Down the floorplan (%)")


class SubmoduleConfig(BaseModel):
    enabled: bool = True


class DeviceConfig(BaseModel):
    key: str = Field(min_length=1, max_length=32, pattern=r"^[a-z0-9_-]+$", title="Short id")
    kind: str = Field(title="Equipment kind")
    entity_id: str = Field(min_length=3, max_length=255, title="Home Assistant entity")
    name: str = Field(min_length=1, max_length=60, title="Display name")
    room: str = Field("", max_length=40, title="Room or location")
    icon: str = Field("", max_length=32, title="Icon (empty = the kind's icon)")
    installed: Literal["installed", "not_installed", "unverified"] = Field("installed", title="Installed")
    enabled: bool = Field(True, title="Enabled in RV Central")
    dashboard: bool = Field(True, title="Show on the dashboard")
    order: int = Field(100, ge=0, le=100000, title="Display order")
    floorplan: FloorplanPosition | None = Field(None, title="Floorplan position")
    view_role: RoleName = Field("viewer", title="Who can see it")
    control_role: Literal["none", "viewer", "member", "adult", "admin"] | None = Field(
        None, title="Who can control it", description="Empty = the kind's default. 'none' = nobody.")
    notify: bool = Field(False, title="Notifications")
    alerts: bool = Field(True, title="Raise alerts", description="Holding tanks: low, approaching full and full.")
    # Holding tanks only.
    tank_type: Literal["fresh", "grey", "black"] | None = Field(None, title="Tank type")
    capacity_gal: float | None = Field(None, gt=0, le=1000, title="Capacity (gal)",
                                       description="Only if you know this tank's own capacity. Gallons are "
                                                   "shown as estimates.")
    low_pct: float | None = Field(None, ge=0, le=100, title="Low at or below (%)")
    approaching_pct: float | None = Field(None, ge=0, le=100, title="Approaching full at or above (%)")
    full_pct: float | None = Field(None, ge=0, le=100, title="Full at or above (%)")
    keep_days: int = Field(90, ge=1, le=3650, title="Keep history (days)")

    @field_validator("entity_id")
    @classmethod
    def _entity(cls, v: str) -> str:
        v = v.strip()
        if "." not in v or " " in v:
            raise ValueError(f"{v!r} is not a Home Assistant entity id.")
        return v

    @model_validator(mode="after")
    def _check(self):
        kind = KINDS.get(self.kind)
        if kind is None:
            raise ValueError(f"Unknown equipment kind {self.kind!r}. Known: {', '.join(KINDS)}.")
        if not self.entity_id.startswith(kind.domain + "."):
            raise ValueError(f"{self.name}: a {kind.label.lower()} needs a {kind.domain}.… entity.")
        if self.control_role not in (None, "none") and not kind.controls:
            raise ValueError(f"{self.name}: {kind.label.lower()} is monitoring only and cannot be controlled.")
        if self.kind == "holding_tank":
            self.tank_type = self.tank_type or "fresh"
            if self.tank_type == "fresh":
                self.low_pct = 33 if self.low_pct is None else self.low_pct
            else:
                self.approaching_pct = 66 if self.approaching_pct is None else self.approaching_pct
                self.full_pct = 100 if self.full_pct is None else self.full_pct
        else:
            self.tank_type = self.capacity_gal = self.low_pct = self.approaching_pct = self.full_pct = None
        return self

    @property
    def effective_control_role(self) -> str:
        kind = KINDS[self.kind]
        if not kind.controls:
            return "none"
        return self.control_role or kind.default_control_role


class SceneAction(BaseModel):
    device: str = Field(min_length=1, max_length=32, title="Light")
    on: bool = Field(True, title="On")
    brightness_pct: int | None = Field(None, ge=1, le=100, title="Brightness (%)",
                                       description="Dimmable lights only. Empty = previous brightness.")


class Scene(BaseModel):
    key: str = Field(min_length=1, max_length=32, pattern=r"^[a-z0-9_-]+$", title="Short id")
    name: str = Field(min_length=1, max_length=40, title="Name")
    icon: str = Field("", max_length=32, title="Icon")
    order: int = Field(100, ge=0, le=100000, title="Display order")
    actions: list[SceneAction] = Field(default_factory=list, max_length=60, title="Lights")


def default_submodules() -> dict[str, SubmoduleConfig]:
    return {k: SubmoduleConfig(enabled=k not in SUBMODULES_OFF_BY_DEFAULT) for k in SUBMODULES}


class CompassSettings(BaseModel):
    submodules: dict[str, SubmoduleConfig] = Field(default_factory=default_submodules, title="Submodules")
    devices: list[DeviceConfig] = Field(default_factory=lambda: [DeviceConfig(**d) for d in default_devices()],
                                        max_length=200, title="Equipment")
    gateway: dict[str, str | None] = Field(default_factory=lambda: dict(DEFAULT_GATEWAY),
                                           title="Gateway health entities")
    scenes: list[Scene] = Field(default_factory=list, max_length=30, title="Lighting scenes")
    require_healthy_gateway: bool = Field(True, title="Only allow commands while the gateway is healthy")
    command_timeout_seconds: int = Field(15, ge=3, le=120, title="Command: wait for Home Assistant (seconds)")
    detect_events: bool = Field(True, title="Infer tank dumps and fresh-water refills from the level history")
    settle_minutes: int = Field(20, ge=5, le=240, title="Dump/refill detection: a level must hold (minutes)")
    entity_prefix: str = Field("gd_compass_", max_length=60, title="Diagnostics: list Home Assistant entities containing")

    @model_validator(mode="after")
    def _check(self):
        self.submodules = {k: self.submodules.get(k, SubmoduleConfig(enabled=k not in SUBMODULES_OFF_BY_DEFAULT))
                           for k in SUBMODULES}
        unknown = [k for k in self.gateway if k not in GATEWAY]
        if unknown:
            raise ValueError(f"Unknown gateway entity role: {', '.join(unknown)}.")
        self.gateway = {k: ((self.gateway.get(k) or "").strip() or None) for k in GATEWAY}
        for role, eid in self.gateway.items():
            if eid and not eid.startswith(GATEWAY[role][1] + "."):
                raise ValueError(f"{GATEWAY[role][0]} needs a {GATEWAY[role][1]}.… entity.")
        keys = [d.key for d in self.devices]
        if len(keys) != len(set(keys)):
            raise ValueError("Each device needs its own short id.")
        devices = {d.key: d for d in self.devices}
        scene_keys = [sc.key for sc in self.scenes]
        if len(scene_keys) != len(set(scene_keys)):
            raise ValueError("Each scene needs its own short id.")
        for sc in self.scenes:
            seen: set[str] = set()
            for a in sc.actions:
                d = devices.get(a.device)
                # Scenes only ever operate lights: never pumps, heaters, the generator, slides or anything else.
                if d is None or KINDS[d.kind].submodule != "lighting":
                    raise ValueError(f"Scene {sc.name}: {a.device!r} is not a light.")
                if a.device in seen:
                    raise ValueError(f"Scene {sc.name}: {d.name} is listed twice.")
                seen.add(a.device)
                if a.brightness_pct is not None and (not a.on or "brightness" not in KINDS[d.kind].controls):
                    raise ValueError(f"Scene {sc.name}: {d.name} cannot take a brightness here.")
        return self

    def submodule_on(self, key: str) -> bool:
        sub = self.submodules.get(key)
        return bool(sub and sub.enabled)

    def device(self, key: str) -> DeviceConfig | None:
        return next((d for d in self.devices if d.key == key), None)

    def entity_ids(self) -> list[str]:
        ids = [d.entity_id for d in self.devices if d.enabled and self.submodule_on(KINDS[d.kind].submodule)]
        ids += [e for e in self.gateway.values() if e]  # health decides whether commands are allowed
        return sorted(set(ids))


def settings_from(registry) -> CompassSettings:
    return CompassSettings.model_validate(registry.settings_for(MODULE) if registry is not None else {})


def _watched(registry) -> list[str]:
    return settings_from(registry).entity_ids()


ha_cache.watch(MODULE, _watched)


async def _broadcast(at: datetime) -> None:
    await hub.broadcast(Event(id=uuid.uuid4(), type="telemetry.updated", payload={"module": MODULE}, created_at=at))


_last_brightness: dict[str, int] = {}


async def _record(session: AsyncSession, registry, only: set[str] | None = None) -> int:
    s = settings_from(registry)
    ids = [d.entity_id for d in hist.tracked(s) if only is None or d.entity_id in only]
    if not ids:
        return 0
    rows = await ha_cache.get_states(session, ids)
    states = {e: (rows[e].state if e in rows and rows[e].present else None) for e in ids}
    return await hist.record(session, s, states, ha_cache.now())


async def _on_ha_update(session: AsyncSession, changed: set[str], registry) -> None:
    """Tell screens when one of our entities changed (wall switches included), or the connection did,
    and keep the tank and pump history."""
    ours = set(_watched(registry))
    if not changed or changed & ours:
        await _broadcast(ha_cache.now())
    if changed & ours:
        await _record(session, registry, changed)


ha_cache.on_update(MODULE, _on_ha_update)


# ---- current state -----------------------------------------------------------------------------
async def _cached(session: AsyncSession, ids: list[str]) -> dict[str, st.Cached]:
    rows = await ha_cache.get_states(session, ids)
    out = {}
    for eid in ids:
        r = rows.get(eid)
        if r is None or not r.present:
            out[eid] = st.Cached(False, None, {}, r.unit if r else None, None, None)
        else:
            out[eid] = st.Cached(True, r.state, r.attributes or {}, r.unit, r.last_changed,
                                 r.last_reported or r.last_updated or r.last_changed)
    return out


def visible(s: CompassSettings, d: DeviceConfig, role: str, view: dict | None = None) -> bool:
    if not d.enabled or d.installed == "not_installed" or not s.submodule_on(KINDS[d.kind].submodule):
        return False
    if ROLE_RANK[Role(role)] < ROLE_RANK[Role(d.view_role)]:
        return False
    if view is not None and KINDS[d.kind].hide_when_unavailable and not view["available"]:
        return False
    return True


# Commands waiting for Home Assistant to report the requested state: device key -> details.
_pending: dict[str, dict] = {}
_last_command: dict[str, float] = {}


def _matches(view: dict, p: dict) -> bool:
    if p["action"] == "off":
        return view.get("is_on") is False
    if view.get("is_on") is not True:
        return False
    target = p.get("brightness_pct")
    return target is None or (view.get("brightness_pct") is not None and abs(view["brightness_pct"] - target) <= 1)


def _reconcile(view: dict, timeout: int, now: datetime) -> dict | None:
    p = _pending.get(view["key"])
    if p is None:
        return None
    if p["status"] == "sent" and _matches(view, p):
        _pending.pop(view["key"], None)
        return None
    age = (now - p["sent_at"]).total_seconds()
    if p["status"] == "sent" and age > timeout:
        p["status"] = "unconfirmed"
        p["error"] = "Home Assistant has not reported the requested state."
    if p["status"] != "sent" and age > timeout + 30:
        _pending.pop(view["key"], None)
        return None
    return {k: p.get(k) for k in ("action", "brightness_pct", "sent_at", "status", "error")}


def blocked_reason(s: CompassSettings, d: DeviceConfig, view: dict, role: str, health: dict) -> tuple[str, str] | None:
    """Why this user cannot control this device right now (code, message), or None."""
    kind = KINDS[d.kind]
    if not kind.controls:
        return "monitoring_only", f"{kind.label} is monitoring only."
    if not s.submodule_on(kind.submodule):
        return "submodule_off", f"{SUBMODULES[kind.submodule]} is turned off in RV Central."
    if not d.enabled or d.installed == "not_installed":
        return "device_off", f"{d.name} is disabled or marked not installed in RV Central."
    need = d.effective_control_role
    if need == "none":
        return "not_permitted", f"Control of {d.name} is turned off in the settings."
    if ROLE_RANK[Role(role)] < ROLE_RANK[Role(need)]:
        return "not_permitted", f"Your role cannot control {d.name}."
    if health["status"] == "ha_unavailable":
        return "ha_unavailable", "Home Assistant is unavailable."
    if s.require_healthy_gateway and health["status"] not in ("healthy", "not_configured"):
        return "gateway_unhealthy", f"Compass gateway: {health['label'].lower()}."
    if not view["available"]:
        return "unavailable", f"{d.name} is unavailable in Home Assistant."
    return None


async def snapshot(session: AsyncSession, registry, role: str, *, include_hidden: bool = False,
                   s: CompassSettings | None = None) -> dict:
    s = s or settings_from(registry)
    at = ha_cache.now()
    conn = await connection_info(session, registry)
    ids = sorted({d.entity_id for d in s.devices} | {e for e in s.gateway.values() if e})
    cached = await _cached(session, ids)
    health = st.gateway_health(s.gateway, cached, conn["state"])
    devices = []
    for d in sorted(s.devices, key=lambda x: (x.order, x.name)):
        c = cached.get(d.entity_id, st.MISSING)
        view = st.device_view(d, c, last_brightness=_last_brightness.get(d.entity_id))
        if view.get("brightness_pct") is not None:
            _last_brightness[d.entity_id] = view["brightness_pct"]
        view["visible"] = visible(s, d, role, view)
        if not view["visible"] and not include_hidden:
            continue
        reason = blocked_reason(s, d, view, role, health)
        view["can_control"] = reason is None
        view["control_blocked"] = None if reason is None else {"code": reason[0], "message": reason[1]}
        view["control_role"] = d.effective_control_role
        view["pending"] = _reconcile(view, s.command_timeout_seconds, at)
        devices.append(view)
    plan = (await session.execute(select(CompassFloorplan.width, CompassFloorplan.height, CompassFloorplan.version)
                                  .where(CompassFloorplan.id == 1))).first()
    water = [v for v in devices if v["kind"] in ("water_pump", "tank_heater")]
    if water:
        day = at - timedelta(days=1)
        pts = await hist.series(session, [v["key"] for v in water], day, at)
        for v in water:
            v["on_seconds_24h"] = hist.on_seconds(pts[v["key"]], day, at)
            v["on_since"] = v["last_changed"] if v.get("is_on") else None
    return {
        "at": at, "health": health,
        "floorplan": {"width": plan[0], "height": plan[1], "version": plan[2]} if plan else None,
        "connection": {k: conn[k] for k in ("state", "last_success_at", "last_error", "live")},
        "submodules": {k: {"label": SUBMODULES[k], "enabled": s.submodule_on(k)} for k in SUBMODULES},
        "devices": devices,
        "scenes": [sc.model_dump() for sc in sorted(s.scenes, key=lambda x: (x.order, x.name))]
        if s.submodule_on("lighting") else [],
        "require_healthy_gateway": s.require_healthy_gateway,
    }


# ---- commands ----------------------------------------------------------------------------------
class Command(BaseModel):
    action: Literal["on", "off"]
    brightness_pct: int | None = Field(None, ge=1, le=100)
    # Advanced: one of the light's own effects (Blink/Swell...). Never applied automatically.
    effect: str | None = Field(None, min_length=1, max_length=40)


def _service_for(d: DeviceConfig, cmd: Command, effects: list[str] | None = None) -> tuple[str, str, dict]:
    kind = KINDS[d.kind]
    if cmd.action not in kind.controls:
        raise HTTPException(409, detail={"code": "not_supported", "message": f"{kind.label} cannot be turned {cmd.action}."})
    data: dict = {"entity_id": d.entity_id}
    if cmd.brightness_pct is not None:
        if cmd.action != "on" or "brightness" not in kind.controls:
            raise HTTPException(409, detail={"code": "not_supported", "message": f"{d.name} is not dimmable."})
        data["brightness_pct"] = cmd.brightness_pct
    if cmd.effect is not None:
        if cmd.action != "on" or d.kind != "dimmable_light":
            raise HTTPException(409, detail={"code": "not_supported", "message": f"{d.name} has no effects."})
        if cmd.effect not in (effects or []):
            raise HTTPException(409, detail={"code": "not_supported",
                                             "message": f"{d.name} does not offer the effect {cmd.effect!r}."})
        data["effect"] = cmd.effect
    return kind.domain, "turn_on" if cmd.action == "on" else "turn_off", data


def _http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, ha.NotAllowed):
        return HTTPException(409, detail={"code": "not_allowed", "message": str(exc)})
    if isinstance(exc, ha.NotSetUp):
        return HTTPException(409, detail={"code": "ha_unavailable", "message": f"Home Assistant: {exc}."})
    return HTTPException(502, detail={"code": "homeassistant_error", "message": str(exc)})


async def _view_for(db: AsyncSession, reg, user: User, key: str, s: CompassSettings | None = None) -> tuple[dict | None, dict]:
    snap = await snapshot(db, reg, user.role, include_hidden=True, s=s)
    return next((v for v in snap["devices"] if v["key"] == key), None), snap["health"]


async def send_command(db: AsyncSession, reg, user: User, key: str, cmd: Command) -> dict:
    s = settings_from(reg)
    d = s.device(key)
    if d is None:
        raise HTTPException(404, detail={"code": "not_found", "message": f"No Compass device {key!r}."})
    view, health = await _view_for(db, reg, user, key, s)
    reason = blocked_reason(s, d, view, user.role, health)
    if reason is not None:
        raise HTTPException(409, detail={"code": reason[0], "message": reason[1]})
    domain, service, data = _service_for(d, cmd, view.get("effect_list"))
    now_m = time.monotonic()
    if now_m - _last_command.get(key, 0.0) < 0.3:
        raise HTTPException(429, detail={"code": "too_fast", "message": "Commands are coming too fast. Send the final value."})
    _last_command[key] = now_m
    _pending[key] = {"action": cmd.action, "brightness_pct": cmd.brightness_pct, "sent_at": ha_cache.now(),
                     "status": "sent", "error": None}
    audit.record(db, "compass.command", actor_id=user.id, target=d.entity_id,
                 detail={"device": key, "service": f"{domain}.{service}",
                         **{k: v for k, v in data.items() if k != "entity_id"}})
    await db.commit()
    try:
        await ha.call_service(db, reg, domain, service, data)
    except (ha.NotAllowed, ha.NotSetUp, AdapterError) as exc:
        _pending[key].update(status="failed", error=str(exc)[:300])
        await _broadcast(ha_cache.now())
        raise _http_error(exc) from exc
    await _broadcast(ha_cache.now())
    return (await _view_for(db, reg, user, key))[0] or {}


class GroupCommand(BaseModel):
    room: str | None = Field(None, max_length=40)


async def _send_batch(db: AsyncSession, reg, user: User, s: CompassSettings, items: list[tuple[DeviceConfig, str, int | None]],
                      target: str) -> list[str]:
    """Send (device, "on"/"off", brightness) commands with as few service calls as possible.

    Devices with the same domain, action and brightness share one call. Returns error messages.
    """
    groups: dict[tuple[str, str, int | None], list[DeviceConfig]] = {}
    for d, action, pct in items:
        groups.setdefault((KINDS[d.kind].domain, action, pct), []).append(d)
        _pending[d.key] = {"action": action, "brightness_pct": pct, "sent_at": ha_cache.now(), "status": "sent",
                           "error": None}
    audit.record(db, "compass.command", actor_id=user.id, target=target,
                 detail={"devices": {d.key: action + (f" {pct}%" if pct else "") for d, action, pct in items}})
    await db.commit()
    errors = []
    for (domain, action, pct), devs in groups.items():
        data: dict = {"entity_id": [d.entity_id for d in devs]}
        if pct is not None:
            data["brightness_pct"] = pct
        try:
            await ha.call_service(db, reg, domain, "turn_on" if action == "on" else "turn_off", data)
        except (ha.NotAllowed, ha.NotSetUp, AdapterError) as exc:
            errors.append(str(exc)[:300])
            for d in devs:
                _pending[d.key].update(status="failed", error=str(exc)[:300])
    await _broadcast(ha_cache.now())
    if errors and len(errors) == len(groups):
        raise HTTPException(502, detail={"code": "homeassistant_error", "message": "; ".join(errors)})
    return errors


def _skip(v: dict) -> dict:
    return {"key": v["key"], "name": v["name"], "reason": (v["control_blocked"] or {}).get("message")}


async def group_command(db: AsyncSession, reg, user: User, action: Literal["on", "off"], room: str | None) -> dict:
    """All lights (or one room's) on or off. Lighting devices only: never pumps, heaters or anything else."""
    s = settings_from(reg)
    snap = await snapshot(db, reg, user.role, s=s)
    items: list[tuple[DeviceConfig, str, int | None]] = []
    skipped: list[dict] = []
    for v in snap["devices"]:
        if v["submodule"] != "lighting" or (room is not None and v["room"].lower() != room.lower()):
            continue
        if (action == "off" and v.get("is_on") is False) or (action == "on" and v.get("is_on") is True):
            continue
        d = s.device(v["key"])
        if d is None or not v["can_control"]:
            skipped.append(_skip(v))
            continue
        items.append((d, action, None))
    if not items:
        return {"sent": [], "skipped": skipped, "errors": []}
    errors = await _send_batch(db, reg, user, s, items, f"lights:{room or 'all'}")
    return {"sent": [d.key for d, _, _ in items], "skipped": skipped, "errors": errors}


async def activate_scene(db: AsyncSession, reg, user: User, key: str) -> dict:
    """Run a scene: only the lights it lists, each to its own state. Lights you may not control are skipped."""
    s = settings_from(reg)
    scene = next((sc for sc in s.scenes if sc.key == key), None)
    if scene is None:
        raise HTTPException(404, detail={"code": "not_found", "message": f"No scene {key!r}."})
    snap = await snapshot(db, reg, user.role, include_hidden=True, s=s)
    views = {v["key"]: v for v in snap["devices"]}
    items: list[tuple[DeviceConfig, str, int | None]] = []
    skipped: list[dict] = []
    for a in scene.actions:
        d, v = s.device(a.device), views.get(a.device)
        if d is None or v is None or KINDS[d.kind].submodule != "lighting":
            continue
        if not v["can_control"]:
            skipped.append(_skip(v))
            continue
        pct = a.brightness_pct if a.on and d.kind == "dimmable_light" else None
        if not a.on and v.get("is_on") is False:
            continue  # already off
        if a.on and v.get("is_on") is True and (pct is None or v.get("brightness_pct") == pct):
            continue  # already as wanted
        items.append((d, "on" if a.on else "off", pct))
    errors = await _send_batch(db, reg, user, s, items, f"scene:{scene.key}") if items else []
    return {"scene": scene.key, "sent": [d.key for d, _, _ in items], "skipped": skipped, "errors": errors}


# ---- API ---------------------------------------------------------------------------------------
router = APIRouter(prefix="/api/compass", tags=["compass"])


@router.get("/kinds")
async def kinds(_: User = Depends(current_user)) -> dict:
    """Equipment kinds, submodules, gateway roles and the default equipment list, for the settings screen."""
    return {"kinds": [k.public() for k in KINDS.values()], "submodules": SUBMODULES, "roles": list(ROLES),
            "tank_types": list(TANK_TYPES), "gateway": {k: {"label": v[0], "domain": v[1]} for k, v in GATEWAY.items()},
            "default_devices": default_devices(), "default_gateway": DEFAULT_GATEWAY}


@router.get("/current")
async def current(request: Request, include_hidden: bool = False, user: User = Depends(current_user),
                  db: AsyncSession = Depends(get_db)) -> dict:
    """Every visible Compass device with its state, what this user may control, and gateway health."""
    show_all = include_hidden and ROLE_RANK[Role(user.role)] >= ROLE_RANK[Role.admin]
    return await snapshot(db, request.app.state.registry, user.role, include_hidden=show_all)


@router.post("/devices/{key}/command")
async def command(key: str, body: Command, request: Request, user: User = Depends(current_user),
                  db: AsyncSession = Depends(get_db)) -> dict:
    """Turn a light, the water pump or the tank heater on or off; set a dimmable light's brightness (1-100 %).

    Turning a dimmable light on without brightness_pct lets the integration restore its previous brightness.
    """
    return await send_command(db, request.app.state.registry, user, key, body)


@router.post("/scenes/{key}/activate")
async def scene(key: str, request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Run a lighting scene. Scenes only ever contain lights."""
    return await activate_scene(db, request.app.state.registry, user, key)


@router.post("/lights/off")
async def lights_off(request: Request, body: GroupCommand | None = None, user: User = Depends(current_user),
                     db: AsyncSession = Depends(get_db)) -> dict:
    """All lights off (or one room's, with {"room": ...}). Lights only."""
    return await group_command(db, request.app.state.registry, user, "off", body.room if body else None)


@router.post("/lights/on")
async def lights_on(body: GroupCommand, request: Request, user: User = Depends(current_user),
                    db: AsyncSession = Depends(get_db)) -> dict:
    """One room's lights on, at their previous brightness."""
    if not body.room:
        raise HTTPException(422, detail={"code": "room_required", "message": "Name the room to turn on."})
    return await group_command(db, request.app.state.registry, user, "on", body.room)


# ---- history, alerts, floorplan ------------------------------------------------------------------
_import_tried: set[str] = set()
_pruned = {"at": 0.0}


async def sample_job(ctx: JobContext) -> None:
    """Catch any change the live hook missed, prune old rows hourly, import HA history once per device."""
    async with database.session() as session:
        await _record(session, ctx.registry)
        s = settings_from(ctx.registry)
        if time.monotonic() - _pruned["at"] > 3600:
            _pruned["at"] = time.monotonic()
            await hist.prune(session, s, ha_cache.now())
        if s.detect_events:
            if await detect_events(session, s, ha_cache.now()):
                await _broadcast(ha_cache.now())
        fresh = [d for d in hist.tracked(s) if d.key not in _import_tried]
        if fresh and ctx.registry is not None and ctx.registry.is_enabled(HA):
            _import_tried.update(d.key for d in fresh)
            try:
                await import_history(session, ctx.registry, s, days=10)
            except (ha.NotSetUp, AdapterError) as exc:
                _import_tried.difference_update(d.key for d in fresh)
                log.info("Compass history import skipped: %s", exc)


async def import_history(session: AsyncSession, reg, s: CompassSettings, days: int = 10) -> dict[str, int]:
    full = {**reg.settings_for(HA), **await reg.full_settings(session, HA)}
    end = ha_cache.now()
    ids = sorted({d.entity_id for d in hist.tracked(s)})
    if not ids:
        return {}
    async with ha.client_for(full) as client:
        series = parse_history(await client.history(ids, end - timedelta(days=days), end))
    return await hist.import_history(session, s, series)


async def alert_conditions(session: AsyncSession, registry) -> list[AlertCondition]:
    """Tank levels past their thresholds, and a lost Compass gateway. Never from the unverified relay codes."""
    s = settings_from(registry)
    snap = await snapshot(session, registry, "admin", s=s)
    out = []
    for v in snap["devices"]:
        d = s.device(v["key"])
        if v["kind"] != "holding_tank" or d is None or not d.alerts or not v.get("severity"):
            continue
        words = {"low": "low" if v["value"] else "empty", "approaching": "approaching full", "full": "full"}[v["level"]]
        out.append(AlertCondition(f"compass:tank:{d.key}", v["severity"], f"{d.name} {words}",
                                  f"{v['fill_label']} ({round(v['value'])}%). The sensor reports in steps.", MODULE, None))
    h = snap["health"]
    if h["status"] in ("disconnected", "auth_problem") and s.submodule_on("gateway"):
        out.append(AlertCondition("compass:gateway", "warning", f"Compass gateway: {h['label'].lower()}",
                                  h["detail"] or "", MODULE, None))
    return out


@router.get("/history")
async def tank_history(request: Request, range: Literal["24h", "7d", "30d"] = "24h", user: User = Depends(current_user),
                  db: AsyncSession = Depends(get_db)) -> dict:
    """Stepped level history of the tanks, and on/off history of the pump and heater, that this user can see."""
    reg = request.app.state.registry
    s = settings_from(reg)
    end = ha_cache.now()
    start = end - hist.RANGES[range]
    devs = [d for d in hist.tracked(s) if visible(s, d, user.role)]
    pts = await hist.series(db, [d.key for d in devs], start, end)
    out = {}
    for d in devs:
        # The last change can be older than the range: look back further for it.
        recent = pts[d.key]
        older = recent if len(recent) > 2 else (await hist.series(db, [d.key], end - timedelta(days=d.keep_days), end))[d.key]
        out[d.key] = {"name": d.name, "kind": d.kind, "tank_type": d.tank_type, "points": recent,
                      "last_change": hist.last_change(older),
                      "on_seconds": hist.on_seconds(recent, start, end) if d.kind != "holding_tank" else None}
    return {"range": range, "start": start, "end": end, "series": out}


@router.post("/import-history")
async def import_now(request: Request, days: int = Query(10, ge=1, le=30), _: User = Depends(require_role(Role.admin)),
                     db: AsyncSession = Depends(get_db)) -> dict:
    reg = request.app.state.registry
    try:
        counts = await import_history(db, reg, settings_from(reg), days)
    except ha.NotSetUp as exc:
        raise HTTPException(400, detail={"code": "not_set_up", "message": str(exc)}) from exc
    except AdapterError as exc:
        raise HTTPException(502, detail={"code": "homeassistant_error", "message": str(exc)}) from exc
    hist._loaded.clear()
    return {"imported": counts}


@router.get("/floorplan")
async def floorplan_image(_: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> Response:
    row = await db.get(CompassFloorplan, 1)
    if row is None:
        raise HTTPException(404, detail={"code": "no_floorplan", "message": "No floorplan uploaded yet."})
    return Response(row.data, media_type=row.content_type,
                    headers={"Cache-Control": "private, max-age=86400", "ETag": f'"fp-{row.version}"'})


@router.put("/floorplan")
async def floorplan_upload(request: Request, user: User = Depends(require_role(Role.admin)),
                           db: AsyncSession = Depends(get_db)) -> dict:
    """Upload or replace the floorplan: the raw image as the request body (PNG, JPEG or WebP, up to 8 MB)."""
    data = await request.body()
    try:
        ct, w, h = fp.inspect(data)
    except fp.BadImage as exc:
        raise HTTPException(422, detail={"code": "bad_image", "message": str(exc)}) from exc
    row = await db.get(CompassFloorplan, 1)
    if row is None:
        row = CompassFloorplan(id=1, version=0)
        db.add(row)
    row.content_type, row.data, row.width, row.height = ct, data, w, h
    row.version, row.updated_at = (row.version or 0) + 1, ha_cache.now()
    audit.record(db, "compass.floorplan_uploaded", actor_id=user.id, detail={"bytes": len(data), "width": w, "height": h})
    await db.commit()
    await _broadcast(ha_cache.now())
    return {"width": w, "height": h, "version": row.version}


@router.delete("/floorplan")
async def floorplan_delete(user: User = Depends(require_role(Role.admin)), db: AsyncSession = Depends(get_db)) -> dict:
    row = await db.get(CompassFloorplan, 1)
    if row is not None:
        await db.delete(row)
        audit.record(db, "compass.floorplan_removed", actor_id=user.id)
        await db.commit()
        await _broadcast(ha_cache.now())
    return {"removed": row is not None}


class Positions(BaseModel):
    positions: dict[str, FloorplanPosition | None]


@router.put("/positions")
async def set_positions(body: Positions, request: Request, user: User = Depends(require_role(Role.admin)),
                        db: AsyncSession = Depends(get_db)) -> dict:
    """Place (or remove, with null) device icons on the floorplan. Stored with the device settings."""
    reg = request.app.state.registry
    s = settings_from(reg)
    unknown = [k for k in body.positions if s.device(k) is None]
    if unknown:
        raise HTTPException(404, detail={"code": "not_found", "message": f"No device {', '.join(unknown)}."})
    devices = []
    for d in s.devices:
        if d.key in body.positions:
            d = d.model_copy(update={"floorplan": body.positions[d.key]})
        devices.append(d.model_dump(mode="json"))
    await reg.update_settings(db, MODULE, {"devices": devices}, user.id)
    await _broadcast(ha_cache.now())
    return {"positions": {d["key"]: d["floorplan"] for d in devices if d["floorplan"]}}


# ---- dumps, refills and tank usage -----------------------------------------------------------------
DETECT_DAYS = 45
EVENT_KINDS = {"grey": "dump", "black": "dump", "fresh": "refill"}


def _event_dict(e: CompassEvent) -> dict:
    return {"id": e.id, "device_key": e.device_key, "kind": e.kind, "at": e.at, "source": e.source,
            "inferred": e.source == "inferred", "from_pct": e.from_pct, "to_pct": e.to_pct, "note": e.note,
            "dismissed": e.dismissed, "created_by": e.created_by, "created_at": e.created_at}


def _tanks(s: CompassSettings) -> list[DeviceConfig]:
    return [d for d in hist.tracked(s) if d.kind == "holding_tank" and d.tank_type in EVENT_KINDS]


async def detect_events(session: AsyncSession, s: CompassSettings, now: datetime) -> int:
    """Add inferred dumps/refills found in the recent history. Existing ones (dismissed too) are never re-added."""
    tanks = _tanks(s)
    if not tanks:
        return 0
    start = now - timedelta(days=DETECT_DAYS)
    pts = await hist.series(session, [d.key for d in tanks], start, now)
    have = set((await session.execute(select(CompassEvent.device_key, CompassEvent.kind, CompassEvent.at)
                                      .where(CompassEvent.source == "inferred", CompassEvent.at >= start))).all())
    n = 0
    for d in tanks:
        for f in ev.infer([(at, v) for at, v in pts[d.key]], d.tank_type, timedelta(minutes=s.settle_minutes), now):
            if (d.key, f.kind, f.at) in have:
                continue
            session.add(CompassEvent(device_key=d.key, kind=f.kind, at=f.at, source="inferred", from_pct=f.from_pct,
                                     to_pct=f.to_pct, note="", dismissed=False, created_at=now))
            have.add((d.key, f.kind, f.at))
            n += 1
    if n:
        await session.commit()
    return n


def _visible_tanks(s: CompassSettings, role: str) -> dict[str, DeviceConfig]:
    return {d.key: d for d in _tanks(s) if visible(s, d, role)}


@router.get("/events")
async def list_events(request: Request, device: str | None = None, include_dismissed: bool = False,
                      limit: int = Query(100, ge=1, le=500), user: User = Depends(current_user),
                      db: AsyncSession = Depends(get_db)) -> dict:
    """Dumps and refills, newest first: logged by hand, or inferred (always marked inferred)."""
    tanks = _visible_tanks(settings_from(request.app.state.registry), user.role)
    keys = [k for k in tanks if device is None or k == device]
    q = select(CompassEvent).where(CompassEvent.device_key.in_(keys or [""]))
    if not include_dismissed:
        q = q.where(CompassEvent.dismissed.is_(False))
    rows = (await db.execute(q.order_by(CompassEvent.at.desc()).limit(limit))).scalars().all()
    return {"events": [_event_dict(e) | {"device_name": tanks[e.device_key].name} for e in rows]}


class NewEvent(BaseModel):
    device: str = Field(min_length=1, max_length=32)
    kind: Literal["dump", "refill"]
    at: datetime | None = None
    note: str = Field("", max_length=200)


@router.post("/events", status_code=201)
async def log_event(body: NewEvent, request: Request, user: User = Depends(require_role(Role.member)),
                    db: AsyncSession = Depends(get_db)) -> dict:
    """Log a dump or refill by hand. It is only a record: nothing is switched or completed."""
    s = settings_from(request.app.state.registry)
    d = _visible_tanks(s, user.role).get(body.device)
    if d is None:
        raise HTTPException(404, detail={"code": "not_found", "message": "No such tank."})
    if EVENT_KINDS[d.tank_type] != body.kind:
        raise HTTPException(422, detail={"code": "bad_kind",
                                         "message": f"{d.name} takes a {EVENT_KINDS[d.tank_type]}, not a {body.kind}."})
    now = ha_cache.now()
    at = body.at or now
    if at.tzinfo is None or at > now + timedelta(minutes=5):
        raise HTTPException(422, detail={"code": "bad_time", "message": "Give a time with a time zone, not in the future."})
    e = CompassEvent(device_key=d.key, kind=body.kind, at=at, source="manual", note=body.note.strip(),
                     dismissed=False, created_by=user.id, created_at=now)
    db.add(e)
    audit.record(db, "compass.event_logged", actor_id=user.id, target=d.key, detail={"kind": body.kind})
    await db.commit()
    await _broadcast(now)
    return _event_dict(e)


class EventPatch(BaseModel):
    dismissed: bool


async def _event_for(db: AsyncSession, request: Request, user: User, event_id: int) -> CompassEvent:
    e = await db.get(CompassEvent, event_id)
    if e is None or e.device_key not in _visible_tanks(settings_from(request.app.state.registry), user.role):
        raise HTTPException(404, detail={"code": "not_found", "message": "No such event."})
    return e


@router.patch("/events/{event_id}")
async def patch_event(event_id: int, body: EventPatch, request: Request, user: User = Depends(require_role(Role.member)),
                      db: AsyncSession = Depends(get_db)) -> dict:
    """Dismiss a wrong inferred event (or restore it). Dismissed events are kept so detection skips them."""
    e = await _event_for(db, request, user, event_id)
    e.dismissed = body.dismissed
    await db.commit()
    await _broadcast(ha_cache.now())
    return _event_dict(e)


@router.delete("/events/{event_id}")
async def delete_event(event_id: int, request: Request, user: User = Depends(require_role(Role.member)),
                       db: AsyncSession = Depends(get_db)) -> dict:
    """Delete a manual entry (its author or an admin). Inferred events can only be dismissed."""
    e = await _event_for(db, request, user, event_id)
    if e.source != "manual":
        raise HTTPException(409, detail={"code": "inferred", "message": "Inferred events can be dismissed, not deleted."})
    if e.created_by != user.id and not ROLE_RANK[Role(user.role)] >= ROLE_RANK[Role.admin]:
        raise HTTPException(403, detail={"code": "forbidden", "message": "Only the person who logged it or an admin."})
    await db.delete(e)
    await db.commit()
    await _broadcast(ha_cache.now())
    return {"deleted": event_id}


@router.get("/usage")
async def tank_usage(request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Per tank: last dump (grey/black) or refill (fresh), days since, average days between, and when the
    level reached each step afterwards. Built from stepped sensors, so every figure is approximate."""
    s = settings_from(request.app.state.registry)
    tanks = _visible_tanks(s, user.role)
    now = ha_cache.now()
    out = {}
    for d in tanks.values():
        start = now - timedelta(days=d.keep_days)
        pts = (await hist.series(db, [d.key], start, now))[d.key]
        rows = (await db.execute(select(CompassEvent).where(CompassEvent.device_key == d.key,
                                                            CompassEvent.dismissed.is_(False))
                                 .order_by(CompassEvent.at))).scalars().all()
        u = ev.usage([(at, v) for at, v in pts], [_event_dict(e) for e in rows], d.tank_type, now)
        out[d.key] = {"name": d.name, "tank_type": d.tank_type, **u}
    return {"at": now, "detect_events": s.detect_events, "settle_minutes": s.settle_minutes, "tanks": out}


# ---- advanced diagnostics -------------------------------------------------------------------------
@router.get("/diagnostics")
async def diagnostics(request: Request, _: User = Depends(require_role(Role.admin)),
                      db: AsyncSession = Depends(get_db)) -> dict:
    """Everything Home Assistant reports for the Compass entities, raw, for troubleshooting. Read only.

    The relay 'DTC' attributes are passed through untouched and marked unverified. Nothing here can
    clear faults, pair, reset the controller or clear the motion lockout. Entities that match the
    prefix but are not configured are listed as discovered: they are not assumed to exist on this RV.
    """
    reg = request.app.state.registry
    s = settings_from(reg)
    conn = await connection_info(db, reg)
    configured = {d.entity_id: d for d in s.devices}
    gateway = {e: role for role, e in s.gateway.items() if e}
    q = select(HAEntity)
    prefix = s.entity_prefix.strip()
    if prefix:
        q = q.where((HAEntity.entity_id.in_(list(configured) + list(gateway))) | HAEntity.entity_id.contains(prefix))
    else:
        q = q.where(HAEntity.entity_id.in_(list(configured) + list(gateway) or [""]))
    rows = {r.entity_id: r for r in (await db.execute(q.order_by(HAEntity.entity_id))).scalars()}
    cached = await _cached(db, sorted(set(configured) | set(gateway)))
    health = st.gateway_health(s.gateway, cached, conn["state"])
    entities = []
    for eid in sorted(set(rows) | set(configured) | set(gateway)):
        r = rows.get(eid)
        d = configured.get(eid)
        c = cached.get(eid) or (st.Cached(True, r.state, r.attributes or {}, r.unit, r.last_changed,
                                          r.last_reported or r.last_updated) if r is not None and r.present else st.MISSING)
        entities.append({
            "entity_id": eid, "device_key": d.key if d else None, "name": d.name if d else (r.friendly_name if r else None),
            "kind": d.kind if d else None, "gateway_role": gateway.get(eid),
            "status": "configured" if d or eid in gateway else "discovered",
            "found": r is not None and r.present, "state": r.state if r is not None and r.present else None,
            "unit": r.unit if r else None, "attributes": (r.attributes or {}) if r is not None and r.present else {},
            "last_changed": r.last_changed if r else None, "last_updated": r.last_updated if r else None,
            "last_reported": r.last_reported if r else None, "raw_diagnostics": st.raw_diagnostics(c),
        })
    return {"at": ha_cache.now(), "health": health,
            "connection": {k: conn[k] for k in ("state", "last_success_at", "last_error", "live")},
            "prefix": prefix, "entities": entities,
            "note": "Raw values as Home Assistant reports them. Relay codes (dtc_*) are unverified: not confirmed faults, "
                    "not amps or watts."}


# ---- read-only status for the travel checklist -------------------------------------------------------
@router.get("/checklist-status")
async def checklist_status(request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Facts shown next to the travel checklist, for reference only. Checklist tasks are never ticked from
    these values: slide and awning sensors report movement status (such as Stopped), not position."""
    reg = request.app.state.registry
    snap = await snapshot(db, reg, user.role)
    items = []
    for v in snap["devices"]:
        if v["kind"] in ("slide", "awning", "leveler"):
            items.append({"key": v["key"], "group": "motion", "name": v["name"],
                          "text": v["state"] if v["available"] else "Unavailable", "available": v["available"],
                          "note": "Movement status, not position" if v["kind"] != "leveler" else None})
        elif v["kind"] == "holding_tank":
            items.append({"key": v["key"], "group": "tanks", "name": v["name"],
                          "text": v["fill_label"] if v["value"] is not None else "Unavailable",
                          "available": v["value"] is not None, "severity": v.get("severity")})
        elif v["kind"] in ("water_pump", "tank_heater"):
            text = "Unavailable" if v.get("is_on") is None else ("On" if v["is_on"] else "Off")
            items.append({"key": v["key"], "group": "water", "name": v["name"], "text": text,
                          "available": v.get("is_on") is not None})
    lights_on = [v["name"] for v in snap["devices"] if v["submodule"] == "lighting" and v.get("is_on")]
    lockout = snap["health"]["in_motion_lockout"]
    return {"at": snap["at"], "health": {k: snap["health"][k] for k in ("status", "label")},
            "in_motion_lockout": lockout, "lights_on": lights_on, "items": items,
            "note": "For reference only. Nothing here ticks a checklist task."}


manifest = ModuleManifest(
    id=MODULE, name="Compass Connect", version="0.13.0",
    description="Grand Design Compass Connect (Lippert OneControl) through Home Assistant: lights with dimming, "
                "scenes and a floorplan, holding tanks with history, alerts and dump/refill tracking, water pump and tank heater, "
                "slide/awning/leveler status, gateway health and raw diagnostics. Commands only for lights, water pump and tank heater; "
                "slides, awnings, leveling and generator are monitoring only.",
    depends_on=("control_center", HA), settings_model=CompassSettings,
    nav=[NavEntry(id="compass.lighting", label="Lighting", path="/lighting", icon="bulb"),
         NavEntry(id="compass.tanks", label="Tanks", path="/tanks", icon="tank"),
         NavEntry(id="compass.status", label="Compass", path="/compass", icon="gauge")],
    cards=[CardSpec(id="compass.lighting", title="Lighting", default_order=8),
           CardSpec(id="compass.tanks", title="Holding tanks", default_order=9),
           CardSpec(id="compass.floorplan", title="Floorplan", default_order=7),
           CardSpec(id="compass.utilities", title="Water & utilities", default_order=10),
           CardSpec(id="compass.motion", title="Slides & leveling", default_order=11),
           CardSpec(id="compass.health", title="Compass", default_order=40)],
    router=router, alert_conditions=alert_conditions,
    jobs=[JobSpec(name="sample", interval_seconds=300, run=sample_job)],
)
