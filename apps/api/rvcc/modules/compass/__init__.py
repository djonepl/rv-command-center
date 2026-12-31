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
from rvcc.modules.control_center.models import Alert
from rvcc.modules.homeassistant import MODULE as HA, connection_info
from rvcc.modules.homeassistant import cache as ha_cache
from rvcc.modules.homeassistant.models import HAEntity

from . import floorplan as fp
from . import history as hist
from . import state as st
from . import events as ev
from . import stairs, tank_alerts, valves
from .models import CompassEvent, CompassFloorplan
from .kinds import (DEFAULT_GATEWAY, DEFAULT_LIGHT_PRESETS, GATEWAY, KINDS, LIGHT_SOURCES, ROLES, SUBMODULES,
                    SUBMODULES_OFF_BY_DEFAULT, TANK_TYPES, default_devices, entity_domain)

log = logging.getLogger("rvcc.compass")

MODULE = "compass"

RoleName = Literal["viewer", "member", "adult", "admin"]


SEVERITY_RANK = {"info": 0, "warning": 1, "critical": 2}


class FloorplanPosition(BaseModel):
    x: float = Field(ge=0, le=100, title="Across the floorplan (%)")
    y: float = Field(ge=0, le=100, title="Down the floorplan (%)")


class SubmoduleConfig(BaseModel):
    enabled: bool = True


class LightStep(BaseModel):
    """One part of a light that Home Assistant also knows as a light of its own (a step of the stairs)."""

    key: str = Field(min_length=1, max_length=32, pattern=r"^[a-z0-9_-]+$", title="Short id")
    name: str = Field(min_length=1, max_length=40, title="Name")
    entity_id: str = Field(max_length=255, pattern=r"^light\.[a-z0-9_]+$", title="Home Assistant entity")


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
    # Lighting registry (0.24.0): lights from any Home Assistant integration next to the Compass lights.
    source: Literal["compass", "ha"] = Field("compass", title="Hardware",
                                             description="compass = through the Lippert controller (commands need a "
                                                         "healthy gateway); ha = any other Home Assistant device.")
    manufacturer: str = Field("", max_length=40, title="Manufacturer")
    model: str = Field("", max_length=40, title="Model")
    integration: str = Field("", max_length=40, title="Integration", description="For example OneControl, Matter, Zigbee.")
    show_floorplan: bool = Field(True, title="Show on the floorplan")
    show_controls: bool = Field(True, title="Show in lighting controls")
    include_in_all: bool = Field(True, title="Include in All lights commands")
    # Read-only device details shown in settings (never changed by RV Central).
    firmware_entity: str | None = Field(None, max_length=255, title="Firmware entity (update.…)")
    power_on_entity: str | None = Field(None, max_length=255, title="Power-on entity (select.… or number.…)",
                                        description="A relay's power-on behaviour (select, read-only) or a color "
                                                    "light's power-on color temperature (number, admin setting).")

    # Lights that Home Assistant dims by schedule (0.61.0, see stairs.py).
    steps: list[LightStep] = Field(default_factory=list, max_length=12, title="Parts that can be switched one by one")
    max_brightness_pct: int | None = Field(None, ge=1, le=100, title="Never brighter than (%)")
    override_timer: str | None = Field(None, max_length=255, pattern=r"^timer\.[a-z0-9_]+$",
                                       title="Timer that pauses the schedule in Home Assistant")
    override_minutes: int = Field(60, ge=1, le=1439, title="Pause the schedule for (minutes)")

    @field_validator("entity_id")
    @classmethod
    def _entity(cls, v: str) -> str:
        v = v.strip()
        if "." not in v or " " in v:
            raise ValueError(f"{v!r} is not a Home Assistant entity id.")
        return v

    @field_validator("firmware_entity", "power_on_entity")
    @classmethod
    def _extra_entity(cls, v: str | None, info) -> str | None:
        v = (v or "").strip() or None
        need = ("update",) if info.field_name == "firmware_entity" else ("select", "number")
        if v is not None and (not v.startswith(tuple(n + "." for n in need)) or " " in v):
            raise ValueError(f"{v!r} is not a {' or '.join(n + '.…' for n in need)} entity.")
        return v

    @model_validator(mode="after")
    def _check(self):
        kind = KINDS.get(self.kind)
        if kind is None:
            raise ValueError(f"Unknown equipment kind {self.kind!r}. Known: {', '.join(KINDS)}.")
        if entity_domain(self.entity_id) not in kind.domains:
            raise ValueError(f"{self.name}: a {kind.label.lower()} needs a "
                             f"{' or '.join(x + '.…' for x in kind.domains)} entity.")
        if self.control_role not in (None, "none") and not kind.controls:
            raise ValueError(f"{self.name}: {kind.label.lower()} is monitoring only and cannot be controlled.")
        if kind.submodule != "lighting":
            self.steps, self.max_brightness_pct, self.override_timer = [], None, None
        if len({x.key for x in self.steps}) != len(self.steps):
            raise ValueError(f"{self.name}: each step needs its own short id.")
        hard = [stairs.BRIGHTNESS_LIMITS[e] for e in self.light_entities if e in stairs.BRIGHTNESS_LIMITS]
        if hard:
            self.max_brightness_pct = min([*hard, *([self.max_brightness_pct] if self.max_brightness_pct else [])])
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
    def light_entities(self) -> list[str]:
        return [self.entity_id, *(x.entity_id for x in self.steps)]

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
    # Color lights only (0.28.0): a color (hue 0-360, saturation 0-100) or a white temperature, never both.
    hs_color: tuple[float, float] | None = Field(None, title="Color")
    color_temp_kelvin: int | None = Field(None, ge=1000, le=10000, title="White temperature (K)")

    @model_validator(mode="after")
    def _color(self):
        if self.hs_color is not None and self.color_temp_kelvin is not None:
            raise ValueError("A scene light takes a color or a white temperature, not both.")
        if self.hs_color is not None:
            h, sat = self.hs_color
            if not (0 <= h <= 360 and 0 <= sat <= 100):
                raise ValueError("Color is hue 0-360 and saturation 0-100.")
            self.hs_color = (round(h, 1), round(sat, 1))
        if not self.on:
            self.hs_color = self.color_temp_kelvin = None
        return self


class LightPreset(BaseModel):
    """A saved light setting: a white temperature (kelvin) or a color (hue 0-360, saturation 0-100)."""

    key: str = Field(min_length=1, max_length=32, pattern=r"^[a-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=30)
    kelvin: int | None = Field(None, ge=1000, le=10000)
    hs: tuple[float, float] | None = None
    brightness_pct: int | None = Field(None, ge=1, le=100)
    favorite: bool = False

    @model_validator(mode="after")
    def _one(self):
        if (self.kelvin is None) == (self.hs is None):
            raise ValueError(f"Preset {self.name}: give either a white temperature or a color.")
        if self.hs is not None:
            h, sat = self.hs
            if not (0 <= h <= 360 and 0 <= sat <= 100):
                raise ValueError(f"Preset {self.name}: hue 0-360 and saturation 0-100.")
            self.hs = (round(h, 1), round(sat, 1))
        return self


def default_presets() -> list[LightPreset]:
    return [LightPreset(**p) for p in DEFAULT_LIGHT_PRESETS]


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
    light_presets: list[LightPreset] = Field(default_factory=default_presets, max_length=60,
                                             title="Color light presets and favorites")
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
        # One Home Assistant entity is one light: never listed twice in the lighting registry.
        seen_lights: dict[str, str] = {}
        for d in self.devices:
            if KINDS[d.kind].submodule != "lighting":
                continue
            for eid in d.light_entities:
                if eid in seen_lights:
                    raise ValueError(f"{eid} is already the light {seen_lights[eid]}.")
                seen_lights[eid] = d.name
        pkeys = [p.key for p in self.light_presets]
        if len(pkeys) != len(set(pkeys)):
            raise ValueError("Each light preset needs its own short id.")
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
                if (a.hs_color is not None or a.color_temp_kelvin is not None) and d.kind != "color_light":
                    raise ValueError(f"Scene {sc.name}: {d.name} is not a color light.")
        return self

    def submodule_on(self, key: str) -> bool:
        sub = self.submodules.get(key)
        return bool(sub and sub.enabled)

    def device(self, key: str) -> DeviceConfig | None:
        return next((d for d in self.devices if d.key == key), None)

    def entity_ids(self) -> list[str]:
        on = [d for d in self.devices if d.enabled and self.submodule_on(KINDS[d.kind].submodule)]
        ids = [d.entity_id for d in on] + [e for d in on for e in (d.firmware_entity, d.power_on_entity, d.override_timer) if e]
        ids += [x.entity_id for d in on for x in d.steps]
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
    if target is not None and (view.get("brightness_pct") is None or abs(view["brightness_pct"] - target) > 1):
        return False
    color = view.get("color") or {}
    if p.get("hs_color") is not None:
        hs = color.get("hs_color")
        if not hs or color.get("mode") not in ("hs", "xy", "rgb", "rgbw", "rgbww"):
            return False
        dh = abs(hs[0] - p["hs_color"][0]) % 360
        if min(dh, 360 - dh) > 4 or abs(hs[1] - p["hs_color"][1]) > 4:
            return False
    if p.get("color_temp_kelvin") is not None:
        k = color.get("color_temp_kelvin")
        if k is None or color.get("mode") != "color_temp" or abs(k - p["color_temp_kelvin"]) > 60:
            return False
    return True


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
    return {k: p.get(k) for k in ("action", "brightness_pct", "sent_at", "status", "error", "hs_color", "color_temp_kelvin")}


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
    # Only Compass hardware goes through the Lippert gateway: other Home Assistant lights don't wait for it.
    if d.source == "compass" and s.require_healthy_gateway and health["status"] not in ("healthy", "not_configured"):
        return "gateway_unhealthy", f"Compass gateway: {health['label'].lower()}."
    if not view["available"]:
        return "unavailable", f"{d.name} is unavailable in Home Assistant."
    if d.override_timer and not view["schedule"]["available"]:
        return "timer_unavailable", (f"{d.override_timer} is not available in Home Assistant. Without it the automatic schedule "
                                     f"would undo every change, so {d.name} can't be changed here.")
    return None


def _step_view(d: DeviceConfig, x: LightStep, c: st.Cached, timeout: int, at: datetime) -> dict:
    on = st.on_off(c)
    pct = st.brightness_pct(c) if on else None
    if pct is not None:
        _last_brightness[x.entity_id] = pct
    view = {"key": f"{d.key}/{x.key}", "name": x.name, "entity_id": x.entity_id, "found": c.found, "available": c.available,
            "is_on": on, "brightness_pct": pct, "last_brightness_pct": pct if pct is not None else _last_brightness.get(x.entity_id)}
    return view | {"pending": _reconcile(view, timeout, at), "key": x.key}


async def snapshot(session: AsyncSession, registry, role: str, *, include_hidden: bool = False,
                   s: CompassSettings | None = None) -> dict:
    s = s or settings_from(registry)
    at = ha_cache.now()
    conn = await connection_info(session, registry)
    extra = {e for d in s.devices for e in (d.firmware_entity, d.power_on_entity, d.override_timer, *(x.entity_id for x in d.steps)) if e}
    ids = sorted({d.entity_id for d in s.devices} | {e for e in s.gateway.values() if e} | extra)
    cached = await _cached(session, ids)
    health = st.gateway_health(s.gateway, cached, conn["state"])
    marked = await valves.open_now(session)
    valve_ends = await valves.ends_at(session, registry, at) if marked else None
    devices = []
    for d in sorted(s.devices, key=lambda x: (x.order, x.name)):
        c = cached.get(d.entity_id, st.MISSING)
        view = st.device_view(d, c, last_brightness=_last_brightness.get(d.entity_id))
        if d.firmware_entity or d.power_on_entity:
            view["device_info"] = st.device_info(cached.get(d.firmware_entity or "", st.MISSING) if d.firmware_entity else None,
                                                 d.firmware_entity,
                                                 cached.get(d.power_on_entity or "", st.MISSING) if d.power_on_entity else None,
                                                 d.power_on_entity)
        if view.get("brightness_pct") is not None:
            _last_brightness[d.entity_id] = view["brightness_pct"]
        if d.max_brightness_pct is not None:
            view.update(max_brightness_pct=d.max_brightness_pct, effect_list=[])  # an effect could go above the limit
        if d.override_timer:
            view["schedule"] = stairs.schedule_view(cached[d.override_timer], d.override_timer, d.override_minutes, at,
                                                    conn["state"] == "connected")
        if d.steps:
            view["steps"] = [_step_view(d, x, cached[x.entity_id], s.command_timeout_seconds, at) for x in d.steps]
        if d.tank_type == "grey":
            mark = marked.get(d.key)
            view["valve_open"] = {"since": mark.opened_at, "ends_at": valve_ends} if mark else None
            if mark and view["level"] == "approaching":
                view.update(level="ok", severity=None)  # it is draining, not filling up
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
        "light_presets": [p.model_dump(mode="json") for p in s.light_presets],
    }


# ---- commands ----------------------------------------------------------------------------------
class Command(BaseModel):
    action: Literal["on", "off"]
    brightness_pct: int | None = Field(None, ge=1, le=100)
    # Advanced: one of the light's own effects (Blink/Swell...). Never applied automatically.
    effect: str | None = Field(None, min_length=1, max_length=40)
    # Color lights: one color mode per command, never both.
    hs_color: tuple[float, float] | None = None
    color_temp_kelvin: int | None = Field(None, ge=1000, le=10000)
    transition: float | None = Field(None, ge=0, le=30)
    step: str | None = Field(None, max_length=32, description="Only this part of the light (a step of the stairs).")

    @model_validator(mode="after")
    def _modes(self):
        if self.hs_color is not None and self.color_temp_kelvin is not None:
            raise ValueError("Send either a color or a white temperature, not both.")
        if (self.hs_color is not None or self.color_temp_kelvin is not None or self.effect) and self.action != "on":
            raise ValueError("Colors and effects only go with turning on.")
        if self.effect and (self.hs_color is not None or self.color_temp_kelvin is not None):
            raise ValueError("An effect cannot be combined with a color.")
        if self.hs_color is not None:
            h, sat = self.hs_color
            if not (0 <= h <= 360 and 0 <= sat <= 100):
                raise ValueError("hs_color is [hue 0-360, saturation 0-100].")
            self.hs_color = (round(h, 2), round(sat, 2))
        return self


def _service_for(d: DeviceConfig, cmd: Command, effects: list[str] | None = None, view: dict | None = None) -> tuple[str, str, dict]:
    kind = KINDS[d.kind]
    if cmd.action not in kind.controls:
        raise HTTPException(409, detail={"code": "not_supported", "message": f"{kind.label} cannot be turned {cmd.action}."})
    domain = entity_domain(d.entity_id)  # switch.* -> switch.turn_on, light.* -> light.turn_on, whatever the kind
    data: dict = {"entity_id": d.entity_id}
    if cmd.brightness_pct is not None:
        if cmd.action != "on" or "brightness" not in kind.controls or domain != "light":
            raise HTTPException(409, detail={"code": "not_supported", "message": f"{d.name} is not dimmable."})
        data["brightness_pct"] = cmd.brightness_pct
    caps = (view or {}).get("color") or {}
    if cmd.hs_color is not None:
        if d.kind != "color_light" or not caps.get("supports_color"):
            raise HTTPException(409, detail={"code": "not_supported", "message": f"{d.name} has no color."})
        data["hs_color"] = list(cmd.hs_color)
    if cmd.color_temp_kelvin is not None:
        if d.kind != "color_light" or not caps.get("supports_color_temp"):
            raise HTTPException(409, detail={"code": "not_supported", "message": f"{d.name} has no white temperature."})
        lo, hi = caps.get("min_kelvin"), caps.get("max_kelvin")
        if (lo and cmd.color_temp_kelvin < lo) or (hi and cmd.color_temp_kelvin > hi):
            raise HTTPException(409, detail={"code": "out_of_range",
                                             "message": f"{d.name} takes {lo}–{hi} K, not {cmd.color_temp_kelvin} K."})
        data["color_temp_kelvin"] = cmd.color_temp_kelvin
    if cmd.transition is not None:
        if cmd.action == "on" and d.kind == "color_light" and caps.get("supports_transition"):
            data["transition"] = cmd.transition  # only where the light says it can fade
    if cmd.effect is not None:
        if cmd.action != "on" or d.kind not in ("dimmable_light", "color_light"):
            raise HTTPException(409, detail={"code": "not_supported", "message": f"{d.name} has no effects."})
        if cmd.effect not in (effects or []):
            raise HTTPException(409, detail={"code": "not_supported",
                                             "message": f"{d.name} does not offer the effect {cmd.effect!r}."})
        data["effect"] = cmd.effect
    return domain, "turn_on" if cmd.action == "on" else "turn_off", data


def _http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, ha.NotAllowed):
        return HTTPException(409, detail={"code": "not_allowed", "message": str(exc)})
    if isinstance(exc, ha.NotSetUp):
        return HTTPException(409, detail={"code": "ha_unavailable", "message": f"Home Assistant: {exc}."})
    return HTTPException(502, detail={"code": "homeassistant_error", "message": str(exc)})


def _forget_pending(d: DeviceConfig, step: str | None) -> None:
    """A new command replaces what was asked of the same lamps before: the whole light and its steps are the same lamps."""
    for k in [d.key] if step else [f"{d.key}/{x.key}" for x in d.steps]:
        _pending.pop(k, None)


@ha.command_rule
async def light_rule(session: AsyncSession, registry, domain: str, service: str, data: dict) -> dict:
    """The last look at every light command, whoever sends it: the brightness limit, and the timer that must run first.

    Also finds a Home Assistant light group that contains such a light. It can't look into Home Assistant scripts."""
    if domain != "light":
        return data
    ids = [data["entity_id"]] if isinstance(data["entity_id"], str) else list(data["entity_id"])
    rows = await ha_cache.get_states(session, ids)
    timers: dict[str, DeviceConfig] = {}
    limits: list[int] = []
    others = 0
    special = {e: d for d in settings_from(registry).devices if d.max_brightness_pct or d.override_timer for e in d.light_entities}
    for eid in ids:
        members = ((rows[eid].attributes or {}).get("entity_id") if eid in rows else None) or []
        lamps = [eid, *(m for m in members if isinstance(m, str))]
        found = [special[e] for e in lamps if e in special]
        caps = [d.max_brightness_pct for d in found if d.max_brightness_pct] + [stairs.BRIGHTNESS_LIMITS[e] for e in lamps if e in stairs.BRIGHTNESS_LIMITS]
        limits += [min(caps)] if caps else []
        others += not caps
        timers |= {d.override_timer: d for d in found if d.override_timer}
    if service == "turn_on" and limits:
        if others:
            raise ha.NotAllowed("A light with a brightness limit needs a command of its own.")
        if data.get("effect"):
            raise ha.NotAllowed("This light has a brightness limit, so it takes no effects.")
        if data.get("brightness_pct") != 0:
            last = max((_last_brightness[e] for e in ids if e in _last_brightness), default=None)
            data = data | {"brightness_pct": stairs.limited(data.get("brightness_pct"), last, min(limits))}
    for timer, d in timers.items():
        await _start_override(session, registry, timer, d)
    return data


async def _start_override(session: AsyncSession, registry, timer: str, d: DeviceConfig) -> None:
    """Keep the schedule away, always for the full time. When that fails the light is not changed."""
    row = (await ha_cache.get_states(session, [timer])).get(timer)
    if row is None or not row.present or (row.state or "").lower() in ha_cache.UNAVAILABLE:
        raise ha.NotAllowed(f"{timer} is not available in Home Assistant, so {d.name} was not changed.")
    try:
        states = await ha.call_service(session, registry, "timer", "start", {"entity_id": timer, "duration": stairs.duration(d.override_minutes)})
    except AdapterError as exc:
        raise AdapterError(f"The timer that pauses the schedule did not start, so {d.name} was not changed. {exc}") from exc
    if any(x.get("entity_id") == timer and x.get("state") != "active" for x in states):
        raise AdapterError(f"The timer that pauses the schedule did not start, so {d.name} was not changed.")


async def resume_schedule(db: AsyncSession, reg, user: User, key: str) -> dict:
    """Cancel the override timer: Home Assistant's schedule takes the light back. Returns the light as it is now."""
    s = settings_from(reg)
    d = s.device(key)
    if d is None or not d.override_timer:
        raise HTTPException(404, detail={"code": "not_found", "message": f"{d.name if d else key} has no automatic schedule."})
    view, health = await _view_for(db, reg, user, key, s)
    reason = blocked_reason(s, d, view, user.role, health)
    if reason is not None and reason[0] != "unavailable":  # handing back a light that is away for a moment is fine
        raise HTTPException(409, detail={"code": reason[0], "message": reason[1]})
    if not view["schedule"]["available"]:
        raise HTTPException(409, detail={"code": "timer_unavailable", "message": f"{d.override_timer} is not available in Home Assistant."})
    if view["schedule"]["mode"] == "automatic":
        return view
    audit.record(db, "compass.schedule_resumed", actor_id=user.id, target=d.override_timer, detail={"device": key})
    await db.commit()
    try:
        await ha.call_service(db, reg, "timer", "cancel", {"entity_id": d.override_timer})
    except (ha.NotAllowed, ha.NotSetUp, AdapterError) as exc:
        raise _http_error(exc) from exc
    await _broadcast(ha_cache.now())
    return (await _view_for(db, reg, user, key))[0] or {}


async def _view_for(db: AsyncSession, reg, user: User, key: str, s: CompassSettings | None = None) -> tuple[dict | None, dict]:
    return await _view_for_role(db, reg, user.role, key, s)


async def _view_for_role(db: AsyncSession, reg, role: str, key: str, s: CompassSettings | None = None) -> tuple[dict | None, dict]:
    snap = await snapshot(db, reg, role, include_hidden=True, s=s)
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
    last = view.get("last_brightness_pct")
    if cmd.step is not None:
        part = next((x for x in view.get("steps", []) if x["key"] == cmd.step), None)
        if part is None:
            raise HTTPException(404, detail={"code": "not_found", "message": f"{d.name} has no step {cmd.step!r}."})
        if not part["available"]:
            raise HTTPException(409, detail={"code": "unavailable", "message": f"{d.name}: {part['name']} is unavailable in Home Assistant."})
        last = part["last_brightness_pct"] or last
        target = d.model_copy(update={"entity_id": part["entity_id"], "name": f"{d.name}: {part['name']}"})
        key = f"{d.key}/{cmd.step}"
    else:
        target = d
    if cmd.action == "on" and d.max_brightness_pct is not None and "brightness" in KINDS[d.kind].controls:
        cmd = cmd.model_copy(update={"brightness_pct": stairs.limited(cmd.brightness_pct, last, d.max_brightness_pct)})
    domain, service, data = _service_for(target, cmd, view.get("effect_list"), view)
    now_m = time.monotonic()
    if now_m - _last_command.get(key, 0.0) < 0.3:
        raise HTTPException(429, detail={"code": "too_fast", "message": "Commands are coming too fast. Send the final value."})
    _last_command[key] = now_m
    _forget_pending(d, cmd.step)
    _pending[key] = {"action": cmd.action, "brightness_pct": cmd.brightness_pct, "sent_at": ha_cache.now(),
                     "status": "sent", "error": None, "hs_color": cmd.hs_color, "color_temp_kelvin": cmd.color_temp_kelvin}
    audit.record(db, "compass.command", actor_id=user.id, target=target.entity_id,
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
    return (await _view_for(db, reg, user, d.key))[0] or {}


class GroupCommand(BaseModel):
    room: str | None = Field(None, max_length=40)


async def _send_batch(db: AsyncSession, reg, user: User | None, s: CompassSettings,
                      items: list[tuple[DeviceConfig, str, int | None]], target: str,
                      colors: dict[str, dict] | None = None, actor: str | None = None) -> list[str]:
    """Send (device, "on"/"off", brightness) commands with as few service calls as possible.

    Devices with the same domain, action and brightness share one call. A light with a color or white
    temperature in `colors` (device key -> {"hs_color": ...} or {"color_temp_kelvin": ...}) gets its own call.
    `user` None = RV Central itself (an automation, named in `actor`). Returns error messages.
    """
    colors = colors or {}
    groups: dict[tuple, list[DeviceConfig]] = {}
    for d, action, pct in items:
        domain = entity_domain(d.entity_id)
        color = colors.get(d.key) if action == "on" and domain == "light" else None
        key = (domain, action, pct if domain == "light" else None, tuple(sorted((color or {}).items())) or None,
               d.key if color or d.max_brightness_pct or d.override_timer else None)
        groups.setdefault(key, []).append(d)
        _forget_pending(d, None)
        _pending[d.key] = {"action": action, "brightness_pct": pct, "sent_at": ha_cache.now(), "status": "sent",
                           "error": None, **(color or {})}
    audit.record(db, "compass.command", actor_id=user.id if user else None, target=target,
                 detail={**({"by": actor} if actor else {}),
                         "devices": {d.key: action + (f" {pct}%" if pct else "") + (f" {colors[d.key]}" if d.key in colors and action == "on" else "")
                                     for d, action, pct in items}})
    await db.commit()
    errors = []
    for (domain, action, pct, color, _), devs in groups.items():
        data: dict = {"entity_id": [d.entity_id for d in devs]}
        if pct is not None:
            data["brightness_pct"] = pct
        for k, v in color or ():
            data[k] = list(v) if isinstance(v, (list, tuple)) else v
        try:
            await ha.call_service(db, reg, domain, "turn_on" if action == "on" else "turn_off", data)
        except (ha.NotAllowed, ha.NotSetUp, AdapterError) as exc:
            errors.append(str(exc)[:300])
            for d in devs:
                _pending[d.key].update(status="failed", error=str(exc)[:300])
    await _broadcast(ha_cache.now())
    if errors and len(errors) == len(groups) and user is not None:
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
        d = s.device(v["key"])
        if d is not None and room is None and not d.include_in_all:
            continue  # left out of All lights on/off in the lighting registry
        if (action == "off" and v.get("is_on") is False) or (action == "on" and v.get("is_on") is True):
            continue
        d = s.device(v["key"])
        if d is None or not v["can_control"]:
            skipped.append(_skip(v))
            continue
        items.append((d, action, stairs.limited(None, v.get("last_brightness_pct"), d.max_brightness_pct) if action == "on" else None))
    if not items:
        return {"sent": [], "skipped": skipped, "errors": []}
    errors = await _send_batch(db, reg, user, s, items, f"lights:{room or 'all'}")
    return {"sent": [d.key for d, _, _ in items], "skipped": skipped, "errors": errors}


def _scene_color(d: DeviceConfig, a: SceneAction, view: dict) -> dict | None:
    """The color part of a scene light, if this light can show it (else the light just turns on)."""
    if d.kind != "color_light" or not a.on:
        return None
    caps = view.get("color") or {}
    if a.hs_color is not None and caps.get("supports_color"):
        return {"hs_color": tuple(a.hs_color)}
    if a.color_temp_kelvin is not None and caps.get("supports_color_temp"):
        lo, hi = caps.get("min_kelvin") or 1000, caps.get("max_kelvin") or 10000
        return {"color_temp_kelvin": int(max(lo, min(hi, a.color_temp_kelvin)))}
    return None


def _color_matches(view: dict, color: dict | None) -> bool:
    if not color:
        return True
    return _matches(view, {"action": "on", **color})


async def run_scene(db: AsyncSession, reg, key: str, role: str, user: User | None = None,
                    actor: str | None = None) -> dict:
    """Run a scene: only the lights it lists, each to its own state (and color). Lights `role` may not control
    are skipped. user None = RV Central itself (automations), which controls as an admin would."""
    s = settings_from(reg)
    scene = next((sc for sc in s.scenes if sc.key == key), None)
    if scene is None:
        raise HTTPException(404, detail={"code": "not_found", "message": f"No scene {key!r}."})
    snap = await snapshot(db, reg, role, include_hidden=True, s=s)
    views = {v["key"]: v for v in snap["devices"]}
    items: list[tuple[DeviceConfig, str, int | None]] = []
    colors: dict[str, dict] = {}
    skipped: list[dict] = []
    for a in scene.actions:
        d, v = s.device(a.device), views.get(a.device)
        if d is None or v is None or KINDS[d.kind].submodule != "lighting":
            continue
        if not v["can_control"]:
            skipped.append(_skip(v))
            continue
        pct = a.brightness_pct if a.on and "brightness" in KINDS[d.kind].controls else None
        if a.on and "brightness" in KINDS[d.kind].controls:
            pct = stairs.limited(pct, v.get("last_brightness_pct"), d.max_brightness_pct)
        color = _scene_color(d, a, v)
        if not a.on and v.get("is_on") is False:
            continue  # already off
        if a.on and v.get("is_on") is True and (pct is None or v.get("brightness_pct") == pct) and _color_matches(v, color):
            continue  # already as wanted
        items.append((d, "on" if a.on else "off", pct))
        if color:
            colors[d.key] = color
    errors = await _send_batch(db, reg, user, s, items, f"scene:{scene.key}", colors, actor) if items else []
    return {"scene": scene.key, "name": scene.name, "sent": [d.key for d, _, _ in items], "skipped": skipped,
            "errors": errors}


async def activate_scene(db: AsyncSession, reg, user: User, key: str) -> dict:
    return await run_scene(db, reg, key, user.role, user)


async def automation_command(db: AsyncSession, reg, key: str, cmd: "Command", actor: str) -> None:
    """One light from the lighting registry, commanded by RV Central itself (an automation).

    Same checks as a person's command with admin rights: the light must be enabled and controllable
    (control not set to nobody), Home Assistant up, and a Compass light needs a healthy gateway.
    Raises RuntimeError with a plain message when it can't be done.
    """
    s = settings_from(reg)
    d = s.device(key)
    if d is None or KINDS[d.kind].submodule != "lighting":
        raise RuntimeError(f"no light {key!r} in the lighting registry")
    view, health = await _view_for_role(db, reg, "admin", key, s)
    if view is None:
        raise RuntimeError(f"{d.name} is not available")
    reason = blocked_reason(s, d, view, "admin", health)
    if reason is not None:
        raise RuntimeError(reason[1])
    caps = view.get("color") or {}
    if cmd.color_temp_kelvin is not None and caps.get("supports_color_temp"):
        lo, hi = caps.get("min_kelvin") or 1000, caps.get("max_kelvin") or 10000
        cmd = cmd.model_copy(update={"color_temp_kelvin": int(max(lo, min(hi, cmd.color_temp_kelvin)))})
    if cmd.brightness_pct is not None and "brightness" not in KINDS[d.kind].controls:
        cmd = cmd.model_copy(update={"brightness_pct": None})
    elif cmd.action == "on" and d.max_brightness_pct is not None:
        cmd = cmd.model_copy(update={"brightness_pct": stairs.limited(cmd.brightness_pct, view.get("last_brightness_pct"), d.max_brightness_pct)})
    _forget_pending(d, None)
    try:
        domain, service, data = _service_for(d, cmd, view.get("effect_list"), view)
    except HTTPException as exc:
        raise RuntimeError((exc.detail or {}).get("message") if isinstance(exc.detail, dict) else str(exc.detail)) from None
    _pending[key] = {"action": cmd.action, "brightness_pct": cmd.brightness_pct, "sent_at": ha_cache.now(),
                     "status": "sent", "error": None, "hs_color": cmd.hs_color, "color_temp_kelvin": cmd.color_temp_kelvin}
    audit.record(db, "compass.command", actor_id=None, target=d.entity_id,
                 detail={"device": key, "by": actor, "service": f"{domain}.{service}",
                         **{k: v for k, v in data.items() if k != "entity_id"}})
    await db.commit()
    try:
        await ha.call_service(db, reg, domain, service, data)
    except (ha.NotAllowed, ha.NotSetUp, AdapterError) as exc:
        _pending[key].update(status="failed", error=str(exc)[:300])
        await _broadcast(ha_cache.now())
        raise RuntimeError(str(exc)[:300]) from exc
    await _broadcast(ha_cache.now())


async def light_states(db: AsyncSession, reg, keys: list[str]) -> dict[str, dict]:
    """What lights look like now (on, brightness, color), so an automation can put them back afterwards."""
    snap = await snapshot(db, reg, "admin", include_hidden=True)
    out = {}
    for v in snap["devices"]:
        if v["key"] not in keys:
            continue
        color = v.get("color") or {}
        mode = color.get("mode")
        out[v["key"]] = {
            "available": bool(v.get("available")), "is_on": v.get("is_on"), "brightness_pct": v.get("brightness_pct"),
            "hs_color": list(color["hs_color"]) if mode in ("hs", "xy", "rgb", "rgbw", "rgbww") and color.get("hs_color") else None,
            "color_temp_kelvin": color.get("color_temp_kelvin") if mode == "color_temp" else None,
            "name": v.get("name"),
        }
    return out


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


@router.post("/devices/{key}/resume")
async def resume(key: str, request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """End the manual override of a light with an automatic schedule in Home Assistant (cancels its timer)."""
    return await resume_schedule(db, request.app.state.registry, user, key)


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
        left = await valves.close_after_leaving(session, ctx.registry, ha_cache.now())
        if left:
            for m in left:
                audit.record(session, "compass.valve_closed", target=m.device_key, detail={"by": m.closed_by})
            await session.commit()
            await _broadcast(ha_cache.now())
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


async def _hold_tank_alert(session: AsyncSession, d: DeviceConfig, active: Alert, pct: float | None, now: datetime) -> bool:
    """Whether a raised tank alert stays although the level reads better now (see tank_alerts.py)."""
    if pct is None:
        return True  # unavailable says nothing about the tank
    rank = SEVERITY_RANK.get(active.severity, 0)

    def at_level(v: float) -> bool:
        return SEVERITY_RANK.get(st.tank_alert(d.tank_type, v, d.low_pct, d.approaching_pct, d.full_pct)[1] or "", -1) >= rank

    threshold = d.low_pct if d.tank_type == "fresh" else d.full_pct if active.severity == "critical" else d.approaching_pct
    if threshold is None:
        return False
    points = (await hist.series(session, [d.key], active.raised_at, now))[d.key]
    emptied = (await session.execute(select(CompassEvent.id).where(
        CompassEvent.device_key == d.key, CompassEvent.kind == ("refill" if d.tank_type == "fresh" else "dump"),
        CompassEvent.dismissed.is_(False), CompassEvent.at >= active.raised_at).limit(1))).first() is not None
    since = tank_alerts.good_since(points, at_level, now)
    return not tank_alerts.may_clear(d.tank_type, pct, threshold, since, now, emptied)


async def alert_conditions(session: AsyncSession, registry) -> list[AlertCondition]:
    """Tank levels past their thresholds, and a lost Compass gateway. Never from the unverified relay codes."""
    s = settings_from(registry)
    snap = await snapshot(session, registry, "admin", s=s)
    active = {a.key: a for a in (await session.execute(
        select(Alert).where(Alert.cleared_at.is_(None), Alert.key.like("compass:tank:%")))).scalars()}
    out = []
    for v in snap["devices"]:
        d = s.device(v["key"])
        if v["kind"] != "holding_tank" or d is None or not d.alerts:
            continue
        key = f"compass:tank:{d.key}"
        a = active.get(key)
        if v.get("valve_open") and a is not None and a.severity != "critical":
            a = None  # opening the valve settles "approaching full" at once
        if (a is not None and SEVERITY_RANK.get(v.get("severity") or "", -1) < SEVERITY_RANK.get(a.severity, 0)
                and await _hold_tank_alert(session, d, a, v["value"], snap["at"])):
            # Same alert, not cleared and raised again, so it isn't announced again.
            detail = a.detail if v["value"] is None else (
                f"{v['fill_label']} ({round(v['value'])}%) right now. The sensor reports in steps and can jump back and "
                f"forth, so this stays until a {'refill' if d.tank_type == 'fresh' else 'dump'} or a lasting change.")
            out.append(AlertCondition(key, a.severity, a.title, detail, MODULE, None))
            continue
        if not v.get("severity"):
            continue
        words = {"low": "low" if v["value"] else "empty", "approaching": "approaching full", "full": "full"}[v["level"]]
        detail = f"{v['fill_label']} ({round(v['value'])}%). The sensor reports in steps."
        if v.get("valve_open"):
            detail += " It is marked as left open, so check the valve and the sewer hose."
        out.append(AlertCondition(key, v["severity"], f"{d.name} {words}", detail, MODULE, None))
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
    """Add inferred dumps/refills found in the recent history. One already in the log around that time
    (dismissed or logged by hand too) is never added again."""
    tanks = _tanks(s)
    if not tanks:
        return 0
    start = now - timedelta(days=DETECT_DAYS)
    pts = await hist.series(session, [d.key for d in tanks], start, now)
    known: dict[str, list] = {d.key: [] for d in tanks}
    for key, kind, at in (await session.execute(select(CompassEvent.device_key, CompassEvent.kind, CompassEvent.at)
                                                .where(CompassEvent.device_key.in_(list(known)),
                                                       CompassEvent.at >= start - ev.SAME_EVENT))).all():
        known[key].append((kind, at))
    opened = await valves.periods(session, [d.key for d in tanks])
    n = 0
    for d in tanks:
        for f in ev.infer([(at, v) for at, v in pts[d.key]], d.tank_type, timedelta(minutes=s.settle_minutes), now,
                          opened[d.key]):
            if ev.recorded(f.kind, f.at, known[d.key]):
                continue
            session.add(CompassEvent(device_key=d.key, kind=f.kind, at=f.at, source="inferred", from_pct=f.from_pct,
                                     to_pct=f.to_pct, note="", dismissed=False, created_at=now))
            known[d.key].append((f.kind, f.at))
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


class ValveIn(BaseModel):
    open: bool


@router.put("/tanks/{key}/valve")
async def set_valve(key: str, body: ValveIn, request: Request, user: User = Depends(require_role(Role.member)),
                    db: AsyncSession = Depends(get_db)) -> dict:
    """Mark a grey tank's valve as left open, or closed again. Only a note: no valve is operated."""
    reg = request.app.state.registry
    d = _visible_tanks(settings_from(reg), user.role).get(key)
    if d is None:
        raise HTTPException(404, detail={"code": "not_found", "message": "No such tank."})
    if d.tank_type != "grey":
        raise HTTPException(422, detail={"code": "not_grey", "message": f"Only grey tanks can be left open, not {d.name}."})
    if await valves.mark(db, key, body.open, ha_cache.now()):
        audit.record(db, "compass.valve_opened" if body.open else "compass.valve_closed", actor_id=user.id, target=key,
                     detail={"by": "person"})
        await db.commit()
        await _broadcast(ha_cache.now())
    return (await _view_for(db, reg, user, key))[0] or {}


@router.get("/usage")
async def tank_usage(request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Per tank: last dump (grey/black) or refill (fresh), days since, average days between, and when the
    level reached each step afterwards, plus a dump or refill still being confirmed. Built from stepped sensors, so every figure is approximate."""
    s = settings_from(request.app.state.registry)
    tanks = _visible_tanks(s, user.role)
    now = ha_cache.now()
    opened = await valves.periods(db, list(tanks))
    out = {}
    for d in tanks.values():
        start = now - timedelta(days=d.keep_days)
        pts = (await hist.series(db, [d.key], start, now))[d.key]
        points = [(at, v) for at, v in pts]
        rows = (await db.execute(select(CompassEvent).where(CompassEvent.device_key == d.key)
                                 .order_by(CompassEvent.at))).scalars().all()
        u = ev.usage(points, [_event_dict(e) for e in rows], d.tank_type, now, opened[d.key])
        waiting = ev.pending(points, d.tank_type, timedelta(minutes=s.settle_minutes),
                             [(e.kind, e.at) for e in rows], opened[d.key]) if s.detect_events else None
        out[d.key] = {"name": d.name, "tank_type": d.tank_type, **u, "pending": waiting}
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


# ---- lighting registry -----------------------------------------------------------------------------
# Every light, Compass or any other Home Assistant device, is a lighting device in these settings (stored in
# the database with the module's settings, so adding one needs no restart). These endpoints are the admin
# screen's way in: they validate, keep entities unique and keep scenes consistent.
LIGHT_FIELDS = ("name", "room", "icon", "manufacturer", "model", "integration", "source", "show_floorplan",
                "show_controls", "include_in_all", "enabled", "order", "floorplan", "firmware_entity",
                "power_on_entity", "dashboard")
# Words that make a switch look like a light in discovery. Only a hint: a switch is never classified as a
# light without the admin's confirmation (other switches run pumps, heaters and equipment).
_LIGHTISH = ("light", "lamp", "sconce", "lantern", "led", "bulb", "porch", "vanity")


class LightIn(BaseModel):
    entity_id: str = Field(min_length=3, max_length=255)
    name: str = Field(min_length=1, max_length=60)
    room: str = Field("", max_length=40)
    dimmable: bool = False
    color: bool = Field(False, description="Color and/or white-tunable light (light.… only).")
    icon: str = Field("bulb", max_length=32)
    manufacturer: str = Field("", max_length=40)
    model: str = Field("", max_length=40)
    integration: str = Field("", max_length=40)
    source: Literal["compass", "ha"] = "ha"
    show_floorplan: bool = True
    show_controls: bool = True
    include_in_all: bool = True
    dashboard: bool = True
    enabled: bool = True
    order: int | None = Field(None, ge=0, le=100000)
    floorplan: FloorplanPosition | None = None
    firmware_entity: str | None = None
    power_on_entity: str | None = None
    key: str | None = Field(None, min_length=1, max_length=32, pattern=r"^[a-z0-9_-]+$")
    # A switch.* entity is only made a light when the admin says it really is one.
    confirm_switch_is_light: bool = False


class LightPatch(BaseModel):
    entity_id: str | None = Field(None, min_length=3, max_length=255)
    name: str | None = Field(None, min_length=1, max_length=60)
    room: str | None = Field(None, max_length=40)
    dimmable: bool | None = None
    color: bool | None = None
    icon: str | None = Field(None, max_length=32)
    manufacturer: str | None = Field(None, max_length=40)
    model: str | None = Field(None, max_length=40)
    integration: str | None = Field(None, max_length=40)
    source: Literal["compass", "ha"] | None = None
    show_floorplan: bool | None = None
    show_controls: bool | None = None
    include_in_all: bool | None = None
    dashboard: bool | None = None
    enabled: bool | None = None
    order: int | None = Field(None, ge=0, le=100000)
    floorplan: FloorplanPosition | None = None
    clear_floorplan: bool = False
    firmware_entity: str | None = None
    power_on_entity: str | None = None
    confirm_switch_is_light: bool = False


def _vmsg(exc: ValueError) -> str:
    errors = getattr(exc, "errors", None)
    if callable(errors) and errors():
        return str(errors()[0].get("msg", exc)).removeprefix("Value error, ")[:300]
    return str(exc)[:300]


def _bad(code: str, message: str, status: int = 422) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})


def _light_kind(entity_id: str, dimmable: bool, confirmed: bool, was_switch_light: bool = False, color: bool = False) -> str:
    domain = entity_domain(entity_id)
    if domain not in ("light", "switch"):
        raise _bad("bad_domain", "A light must be a light.… or switch.… entity in Home Assistant.")
    if domain == "switch" and not (confirmed or was_switch_light):
        raise _bad("confirm_required", f"{entity_id} is a switch. Switches also run pumps, heaters and equipment: "
                                       "confirm that this one controls a light.")
    if (dimmable or color) and domain != "light":
        raise _bad("not_dimmable", "Only light.… entities can be dimmed or colored. A switch is on/off.")
    return "color_light" if color else "dimmable_light" if dimmable else "switched_light"


def _new_key(s: CompassSettings, name: str) -> str:
    base = "".join(ch if ch.isalnum() else "_" for ch in name.lower()).strip("_")[:28] or "light"
    while "__" in base:
        base = base.replace("__", "_")
    key, n = base, 2
    while s.device(key) is not None:
        key, n = f"{base[:28]}_{n}", n + 1
    return key


def _other_uses(s: CompassSettings, reg, entity_id: str, skip_key: str | None = None) -> str | None:
    """Where else this entity is already set up (another Compass device or the Smart Outlets module)."""
    for d in s.devices:
        if entity_id in d.light_entities and d.key != skip_key:
            return f"Compass: {d.name}"
    if reg is not None and reg.is_enabled("outlets"):
        for dev in reg.settings_for("outlets").get("devices", []) or []:
            for o in (dev.get("outlets") or []) if isinstance(dev, dict) else []:
                if isinstance(o, dict) and o.get("entity_id") == entity_id:
                    return f"Smart Outlets: {o.get('name') or entity_id}"
    return None


async def _save_devices(db: AsyncSession, reg, user: User, devices: list[DeviceConfig], scenes: list[Scene] | None,
                        action: str, key: str) -> None:
    values: dict = {"devices": [d.model_dump(mode="json") for d in devices]}
    if scenes is not None:
        values["scenes"] = [sc.model_dump(mode="json") for sc in scenes]
    try:
        CompassSettings.model_validate({**settings_from(reg).model_dump(mode="json"), **values})
    except ValueError as exc:
        raise _bad("invalid", _vmsg(exc)) from exc
    audit.record(db, f"compass.light_{action}", actor_id=user.id, target=key)
    await reg.update_settings(db, MODULE, values, user.id)
    await _broadcast(ha_cache.now())


@router.get("/lighting/registry")
async def lighting_registry(request: Request, _: User = Depends(require_role(Role.admin)),
                            db: AsyncSession = Depends(get_db)) -> dict:
    """Every light in the registry (Compass and other Home Assistant devices) with its settings, live state and
    read-only device details (firmware, power-on behaviour)."""
    reg = request.app.state.registry
    snap = await snapshot(db, reg, "admin", include_hidden=True)
    s = settings_from(reg)
    lights = [v | {"dimmable": v["kind"] in ("dimmable_light", "color_light"), "color_light": v["kind"] == "color_light",
                   "domain": entity_domain(v["entity_id"]),
                   "also_used_by": _other_uses(s, reg, v["entity_id"], v["key"])}
              for v in snap["devices"] if v["submodule"] == "lighting"]
    return {"lights": lights, "sources": LIGHT_SOURCES, "lighting_enabled": s.submodule_on("lighting"),
            "floorplan": snap["floorplan"]}


@router.get("/lighting/discover")
async def lighting_discover(request: Request, _: User = Depends(require_role(Role.admin)),
                            db: AsyncSession = Depends(get_db)) -> dict:
    """Home Assistant light.* and switch.* entities that could be lights. Nothing is added by this: light.*
    entities are suggested, switch.* ones need the admin's confirmation before they become lights."""
    reg = request.app.state.registry
    s = settings_from(reg)
    rows = (await db.execute(select(HAEntity).where(HAEntity.domain.in_(["light", "switch"]), HAEntity.present.is_(True))
                             .order_by(HAEntity.entity_id))).scalars().all()
    known = {r.entity_id for r in (await db.execute(select(HAEntity.entity_id).where(
        HAEntity.domain.in_(["update", "select", "number"]), HAEntity.present.is_(True)))).all()}
    out = []
    for r in rows:
        obj = r.entity_id.split(".", 1)[1]
        text_ = f"{r.entity_id} {r.friendly_name or ''}".lower()
        lightish = r.domain == "light" or any(w in text_ for w in _LIGHTISH)
        firmware = f"update.{obj}_firmware"
        power_on = f"select.{obj}_power_on_behavior"
        if power_on not in known and f"number.{obj}_power_on_color_temperature" in known:
            power_on = f"number.{obj}_power_on_color_temperature"
        attrs = r.attributes or {}
        out.append({
            "entity_id": r.entity_id, "name": r.friendly_name, "domain": r.domain, "state": r.state,
            "device_class": r.device_class, "available": (r.state or "").lower() not in ha_cache.UNAVAILABLE,
            "dimmable_possible": r.domain == "light" and any(m != "onoff" for m in attrs.get("supported_color_modes") or []),
            "color_possible": r.domain == "light" and any(m in ("hs", "xy", "rgb", "rgbw", "rgbww", "color_temp")
                                                          for m in attrs.get("supported_color_modes") or []),
            "suggestion": "light" if r.domain == "light" else "possible_light" if lightish else "switch",
            "needs_confirmation": r.domain == "switch",
            "used_by": _other_uses(s, reg, r.entity_id),
            "firmware_entity": firmware if firmware in known else None,
            "power_on_entity": power_on if power_on in known else None,
            "gd_compass": "gd_compass_" in r.entity_id,
        })
    return {"entities": out}


@router.post("/lighting/lights", status_code=201)
async def lighting_add(body: LightIn, request: Request, user: User = Depends(require_role(Role.admin)),
                       db: AsyncSession = Depends(get_db)) -> dict:
    """Add a light from Home Assistant. Takes effect at once (no restart); never changes the device itself."""
    reg = request.app.state.registry
    s = settings_from(reg)
    eid = body.entity_id.strip()
    kind = _light_kind(eid, body.dimmable, body.confirm_switch_is_light, color=body.color)
    used = _other_uses(s, reg, eid)
    if used and used.startswith("Compass"):
        raise _bad("duplicate", f"{eid} is already set up ({used}).", 409)
    key = body.key or _new_key(s, body.name)
    if s.device(key) is not None:
        raise _bad("duplicate_key", f"The short id {key!r} is taken.", 409)
    lights = [d for d in s.devices if KINDS[d.kind].submodule == "lighting"]
    order = body.order if body.order is not None else max([d.order for d in lights] or [0]) + 10
    try:
        d = DeviceConfig(key=key, kind=kind, entity_id=eid, order=order,
                         **{f: getattr(body, f) for f in LIGHT_FIELDS if f != "order"},
                         # Added again after somebody removed them: with their steps and their timer, as shipped.
                         **({f: stairs.STAIR_LIGHTS[f] for f in ("steps", "override_timer", "override_minutes")} if eid == stairs.MASTER else {}))
    except ValueError as exc:
        raise _bad("invalid", _vmsg(exc)) from exc
    await _save_devices(db, reg, user, [*s.devices, d], None, "added", key)
    return {"key": key, "also_used_by": used}


@router.patch("/lighting/lights/{key}")
async def lighting_edit(key: str, body: LightPatch, request: Request, user: User = Depends(require_role(Role.admin)),
                        db: AsyncSession = Depends(get_db)) -> dict:
    """Change a light's mapping: name, room, entity, on/off or dimmable, where it shows up, its position."""
    reg = request.app.state.registry
    s = settings_from(reg)
    d = s.device(key)
    if d is None or KINDS[d.kind].submodule != "lighting":
        raise _bad("not_found", f"No light {key!r}.", 404)
    changes = body.model_dump(exclude_unset=True)
    eid = (changes.pop("entity_id", None) or d.entity_id).strip()
    color = changes.pop("color", None)
    color = (d.kind == "color_light") if color is None else color
    dimmable = changes.pop("dimmable", d.kind in ("dimmable_light", "color_light"))
    confirmed = changes.pop("confirm_switch_is_light", False)
    clear_fp = changes.pop("clear_floorplan", False)
    was_switch_light = eid == d.entity_id and entity_domain(d.entity_id) == "switch"
    kind = _light_kind(eid, dimmable, confirmed, was_switch_light, color=color)
    if eid != d.entity_id:
        used = _other_uses(s, reg, eid, key)
        if used and used.startswith("Compass"):
            raise _bad("duplicate", f"{eid} is already set up ({used}).", 409)
    update = {"entity_id": eid, "kind": kind, **{k: v for k, v in changes.items() if k in LIGHT_FIELDS}}
    if "floorplan" in update and update["floorplan"] is not None:
        update["floorplan"] = FloorplanPosition(**update["floorplan"])
    if clear_fp:
        update["floorplan"] = None
    try:
        new = DeviceConfig.model_validate({**d.model_dump(), **update})
    except ValueError as exc:
        raise _bad("invalid", _vmsg(exc)) from exc
    scenes = s.scenes
    if kind == "switched_light":  # an on/off light keeps its scene entries, without brightness
        scenes = [sc.model_copy(update={"actions": [a.model_copy(update={"brightness_pct": None}) if a.device == key else a
                                                    for a in sc.actions]}) for sc in s.scenes]
    await _save_devices(db, reg, user, [new if x.key == key else x for x in s.devices], scenes, "changed", key)
    return {"key": key}


@router.delete("/lighting/lights/{key}")
async def lighting_remove(key: str, request: Request, user: User = Depends(require_role(Role.admin)),
                          db: AsyncSession = Depends(get_db)) -> dict:
    """Remove a light from RV Central (and from any scene). The device and Home Assistant are not touched."""
    reg = request.app.state.registry
    s = settings_from(reg)
    d = s.device(key)
    if d is None or KINDS[d.kind].submodule != "lighting":
        raise _bad("not_found", f"No light {key!r}.", 404)
    scenes = [sc.model_copy(update={"actions": [a for a in sc.actions if a.device != key]}) for sc in s.scenes]
    await _save_devices(db, reg, user, [x for x in s.devices if x.key != key], scenes, "removed", key)
    _pending.pop(key, None)
    return {"removed": key}


# ---- color lights: presets, favorites, power-on color temperature ------------------------------------------------
class PresetIn(BaseModel):
    name: str = Field(min_length=1, max_length=30)
    kelvin: int | None = Field(None, ge=1000, le=10000)
    hs: tuple[float, float] | None = None
    brightness_pct: int | None = Field(None, ge=1, le=100)
    favorite: bool = True


class ScenesIn(BaseModel):
    scenes: list[Scene] = Field(default_factory=list, max_length=30)


@router.put("/scenes")
async def save_scenes(body: ScenesIn, request: Request, user: User = Depends(require_role(Role.admin)),
                      db: AsyncSession = Depends(get_db)) -> dict:
    """Replace the lighting scenes (Automations › Scenes). Only lights from the lighting registry."""
    reg = request.app.state.registry
    values = {"scenes": [sc.model_dump(mode="json") for sc in body.scenes]}
    try:
        CompassSettings.model_validate({**settings_from(reg).model_dump(mode="json"), **values})
    except ValueError as exc:
        raise _bad("invalid", _vmsg(exc)) from exc
    audit.record(db, "compass.scenes_saved", actor_id=user.id, target="scenes",
                 detail={"scenes": [sc.key for sc in body.scenes]})
    await reg.update_settings(db, MODULE, values, user.id)
    await _broadcast(ha_cache.now())
    return {"scenes": values["scenes"]}


@router.post("/lighting/presets", status_code=201)
async def add_preset(body: PresetIn, request: Request, user: User = Depends(require_role(Role.member)),
                     db: AsyncSession = Depends(get_db)) -> dict:
    """Save a color or white temperature as a preset (favorites show first on color lights)."""
    reg = request.app.state.registry
    s = settings_from(reg)
    base = "".join(ch if ch.isalnum() else "_" for ch in body.name.lower()).strip("_")[:24] or "preset"
    key, n, keys = base, 2, {p.key for p in s.light_presets}
    while key in keys:
        key, n = f"{base}_{n}", n + 1
    try:
        preset = LightPreset(key=key, **body.model_dump())
    except ValueError as exc:
        raise _bad("invalid", _vmsg(exc)) from exc
    presets = [*s.light_presets, preset]
    audit.record(db, "compass.preset_added", actor_id=user.id, target=key)
    await reg.update_settings(db, MODULE, {"light_presets": [p.model_dump(mode="json") for p in presets]}, user.id)
    await _broadcast(ha_cache.now())
    return preset.model_dump(mode="json")


@router.delete("/lighting/presets/{key}")
async def remove_preset(key: str, request: Request, user: User = Depends(require_role(Role.member)),
                        db: AsyncSession = Depends(get_db)) -> dict:
    reg = request.app.state.registry
    s = settings_from(reg)
    if not any(p.key == key for p in s.light_presets):
        raise _bad("not_found", f"No preset {key!r}.", 404)
    presets = [p for p in s.light_presets if p.key != key]
    audit.record(db, "compass.preset_removed", actor_id=user.id, target=key)
    await reg.update_settings(db, MODULE, {"light_presets": [p.model_dump(mode="json") for p in presets]}, user.id)
    await _broadcast(ha_cache.now())
    return {"removed": key}


class PowerOnIn(BaseModel):
    value: int = Field(ge=0, le=10000, description="Kelvin. 0 = previous (the color temperature it last had).")


@router.post("/devices/{key}/power-on")
async def set_power_on(key: str, body: PowerOnIn, request: Request, user: User = Depends(require_role(Role.admin)),
                       db: AsyncSession = Depends(get_db)) -> dict:
    """A color light's power-on color temperature (number.set_value on its power-on entity). Separate from the
    light's current color temperature. Admin only (advanced device settings)."""
    reg = request.app.state.registry
    s = settings_from(reg)
    d = s.device(key)
    if d is None or d.kind != "color_light" or not (d.power_on_entity or "").startswith("number."):
        raise _bad("not_supported", "This light has no power-on color temperature setting.", 409)
    row = await db.get(HAEntity, d.power_on_entity)
    if row is None or not row.present or (row.state or "").lower() in ha_cache.UNAVAILABLE:
        raise _bad("unavailable", f"{d.power_on_entity} is unavailable in Home Assistant.", 409)
    a = row.attributes or {}
    lo, hi = a.get("min"), a.get("max")
    if (isinstance(lo, (int, float)) and body.value < lo) or (isinstance(hi, (int, float)) and body.value > hi):
        raise _bad("out_of_range", f"Home Assistant accepts {lo}–{hi} K for this setting.", 409)
    audit.record(db, "compass.power_on_set", actor_id=user.id, target=d.power_on_entity, detail={"value": body.value})
    await db.commit()
    try:
        await ha.call_service(db, reg, "number", "set_value", {"entity_id": d.power_on_entity, "value": body.value})
    except (ha.NotAllowed, ha.NotSetUp, AdapterError) as exc:
        raise _http_error(exc) from exc
    await _broadcast(ha_cache.now())
    return (await _view_for(db, reg, user, key))[0] or {}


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
            text = v["fill_label"] if v["value"] is not None else "Unavailable"
            is_open = bool(v.get("valve_open"))  # worth a look before driving off
            items.append({"key": v["key"], "group": "tanks", "name": v["name"],
                          "text": f"{text}, valve left open" if is_open else text,
                          "available": v["value"] is not None,
                          "severity": v.get("severity") or ("warning" if is_open else None)})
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
    id=MODULE, name="Compass Connect", version="0.16.0",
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
