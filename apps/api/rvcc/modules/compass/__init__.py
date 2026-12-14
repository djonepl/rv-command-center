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
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters import AdapterError
from rvcc.core import audit
from rvcc.core.contract import CardSpec, ModuleManifest, NavEntry
from rvcc.core.deps import current_user
from rvcc.core.events import Event
from rvcc.core.models import ROLE_RANK, Role, User
from rvcc.core.realtime import hub
from rvcc.db import get_db
from rvcc.modules import homeassistant as ha
from rvcc.modules.homeassistant import MODULE as HA, connection_info
from rvcc.modules.homeassistant import cache as ha_cache

from . import state as st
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


def default_submodules() -> dict[str, SubmoduleConfig]:
    return {k: SubmoduleConfig(enabled=k not in SUBMODULES_OFF_BY_DEFAULT) for k in SUBMODULES}


class CompassSettings(BaseModel):
    submodules: dict[str, SubmoduleConfig] = Field(default_factory=default_submodules, title="Submodules")
    devices: list[DeviceConfig] = Field(default_factory=lambda: [DeviceConfig(**d) for d in default_devices()],
                                        max_length=200, title="Equipment")
    gateway: dict[str, str | None] = Field(default_factory=lambda: dict(DEFAULT_GATEWAY),
                                           title="Gateway health entities")
    require_healthy_gateway: bool = Field(True, title="Only allow commands while the gateway is healthy")
    command_timeout_seconds: int = Field(15, ge=3, le=120, title="Command: wait for Home Assistant (seconds)")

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


async def _on_ha_update(session: AsyncSession, changed: set[str], registry) -> None:
    """Tell screens when one of our entities changed (wall switches included), or the connection did."""
    ours = set(_watched(registry))
    if not changed or changed & ours:
        await _broadcast(ha_cache.now())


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
    return {
        "at": at, "health": health,
        "connection": {k: conn[k] for k in ("state", "last_success_at", "last_error", "live")},
        "submodules": {k: {"label": SUBMODULES[k], "enabled": s.submodule_on(k)} for k in SUBMODULES},
        "devices": devices,
        "require_healthy_gateway": s.require_healthy_gateway,
    }


# ---- commands ----------------------------------------------------------------------------------
class Command(BaseModel):
    action: Literal["on", "off"]
    brightness_pct: int | None = Field(None, ge=1, le=100)


def _service_for(d: DeviceConfig, cmd: Command) -> tuple[str, str, dict]:
    kind = KINDS[d.kind]
    if cmd.action not in kind.controls:
        raise HTTPException(409, detail={"code": "not_supported", "message": f"{kind.label} cannot be turned {cmd.action}."})
    data: dict = {"entity_id": d.entity_id}
    if cmd.brightness_pct is not None:
        if cmd.action != "on" or "brightness" not in kind.controls:
            raise HTTPException(409, detail={"code": "not_supported", "message": f"{d.name} is not dimmable."})
        data["brightness_pct"] = cmd.brightness_pct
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
    domain, service, data = _service_for(d, cmd)
    now_m = time.monotonic()
    if now_m - _last_command.get(key, 0.0) < 0.3:
        raise HTTPException(429, detail={"code": "too_fast", "message": "Commands are coming too fast. Send the final value."})
    _last_command[key] = now_m
    _pending[key] = {"action": cmd.action, "brightness_pct": cmd.brightness_pct, "sent_at": ha_cache.now(),
                     "status": "sent", "error": None}
    audit.record(db, "compass.command", actor_id=user.id, target=d.entity_id,
                 detail={"device": key, "service": f"{domain}.{service}", **({"brightness_pct": cmd.brightness_pct}
                                                                            if cmd.brightness_pct else {})})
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


async def group_command(db: AsyncSession, reg, user: User, action: Literal["on", "off"], room: str | None) -> dict:
    """All lights (or one room's) on or off. Lighting devices only: never pumps, heaters or anything else."""
    s = settings_from(reg)
    snap = await snapshot(db, reg, user.role, s=s)
    targets: dict[str, list[str]] = {}
    keys: list[str] = []
    skipped: list[dict] = []
    for v in snap["devices"]:
        if v["submodule"] != "lighting" or (room is not None and v["room"].lower() != room.lower()):
            continue
        if (action == "off" and v.get("is_on") is False) or (action == "on" and v.get("is_on") is True):
            continue
        d = s.device(v["key"])
        if d is None or not v["can_control"]:
            skipped.append({"key": v["key"], "name": v["name"], "reason": (v["control_blocked"] or {}).get("message")})
            continue
        targets.setdefault(KINDS[d.kind].domain, []).append(d.entity_id)
        keys.append(d.key)
    if not keys:
        return {"sent": [], "skipped": skipped}
    for k in keys:
        _pending[k] = {"action": action, "brightness_pct": None, "sent_at": ha_cache.now(), "status": "sent", "error": None}
    audit.record(db, "compass.command", actor_id=user.id, target=f"lights:{room or 'all'}",
                 detail={"action": action, "devices": keys})
    await db.commit()
    errors = []
    for domain, ids in targets.items():
        try:
            await ha.call_service(db, reg, domain, "turn_on" if action == "on" else "turn_off", {"entity_id": ids})
        except (ha.NotAllowed, ha.NotSetUp, AdapterError) as exc:
            errors.append(str(exc)[:300])
            for k in keys:
                dev = s.device(k)
                if dev and dev.entity_id in ids:
                    _pending[k].update(status="failed", error=str(exc)[:300])
    await _broadcast(ha_cache.now())
    if errors and len(errors) == len(targets):
        raise HTTPException(502, detail={"code": "homeassistant_error", "message": "; ".join(errors)})
    return {"sent": keys, "skipped": skipped, "errors": errors}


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


manifest = ModuleManifest(
    id=MODULE, name="Compass Connect", version="0.11.0",
    description="Grand Design Compass Connect (Lippert OneControl) through Home Assistant: lights with dimming, "
                "holding tanks and gateway health. Commands only for lights, water pump and tank heater; "
                "slides, awnings, leveling and generator are monitoring only.",
    depends_on=("control_center", HA), settings_model=CompassSettings,
    nav=[NavEntry(id="compass.lighting", label="Lighting", path="/lighting", icon="bulb"),
         NavEntry(id="compass.tanks", label="Tanks", path="/tanks", icon="tank")],
    cards=[CardSpec(id="compass.lighting", title="Lighting", default_order=8),
           CardSpec(id="compass.tanks", title="Holding tanks", default_order=9),
           CardSpec(id="compass.health", title="Compass", default_order=40)],
    router=router,
)
