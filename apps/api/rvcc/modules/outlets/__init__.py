"""Smart Outlets: Wi-Fi and smart plugs of any make, through Home Assistant.

RV Central never talks to a plug maker's cloud. Each physical device (a plug) and its outlets are
mapped to Home Assistant entities in this module's settings, so another plug of any brand is added
by configuration, not code. Only switches listed here are outlets: nothing is imported from Home
Assistant automatically, so Compass Connect switches, pumps, heaters and camera controls stay in
their own modules.

States come from the Home Assistant module's shared cache, which its WebSocket subscription keeps
current (changes from Home Assistant or the maker's app show within about a second). Commands are
explicit switch.turn_on / switch.turn_off calls, never toggle. A command stays "pending" until Home
Assistant reports the requested state; if it does not within command_timeout_seconds, or Home
Assistant refuses, the outlet shows the failure and its real state, never a made-up success.

Energy sensors belong to the physical device, never to one outlet, and are never split between
outlets. Live watts, amps and volts are shown only when such entities are configured. History comes
from Home Assistant's long-term statistics (resets handled by Home Assistant), with a reset-aware
calculation from its recorder history as the fallback. The energy-counter reset button is hidden
unless an admin turns it on, and then needs explicit confirmation.

Schedules (fixed times, sunrise/sunset from the RV's GPS position and local time zone), countdown
timers and groups run on the RV Central server and are stored in the database, so they work with no
screen open and survive restarts. None are created or enabled on installation. A non-admin Home
Assistant user (rvcontrol) cannot create Home Assistant automations, which is why they run here.

Departure checklist: outlets can be listed on the travel checklist. Automatic turn-off at a
checklist stage happens only for outlets where it is explicitly enabled. "Off" never means
unplugged or stored.
"""

import asyncio
import logging
import time as _time
import uuid
from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters import AdapterError
from rvcc.core import audit
from rvcc.core.contract import CardSpec, JobContext, JobSpec, ModuleManifest, NavEntry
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
from .models import OutletRun, OutletTimer

log = logging.getLogger("rvcc.outlets")

MODULE = "outlets"
RoleName = Literal["viewer", "member", "adult", "admin"]
KEY = r"^[a-z0-9_-]+$"
ICONS = ("plug", "fan", "wind", "string_lights", "bulb", "tree", "snowflake", "heater", "pump", "tv", "coffee", "fridge",
         "speaker", "router")
OFF_NOTE = "An outlet reporting off does not mean it has been unplugged or stored. Check it yourself."


def _entity(prefix: str):
    def check(v: str | None) -> str | None:
        v = (v or "").strip() or None
        if v is None:
            return None
        if not v.startswith(prefix) or " " in v or "/" in v or "?" in v:
            raise ValueError(f"{v!r} is not a {prefix}… entity.")
        return v
    return check


class FloorplanPosition(BaseModel):
    x: float = Field(ge=0, le=100, title="Across the floorplan (%)")
    y: float = Field(ge=0, le=100, title="Down the floorplan (%)")


class OutletConfig(BaseModel):
    key: str = Field(min_length=1, max_length=32, pattern=KEY, title="Short id")
    name: str = Field(min_length=1, max_length=60, title="Name")
    entity_id: str = Field(min_length=8, max_length=255, title="Home Assistant switch")
    icon: str = Field("plug", title="Icon")
    enabled: bool = Field(True, title="Shown in RV Central")
    dashboard: bool = Field(True, title="On the dashboard widget")
    order: int = Field(100, ge=0, le=100000, title="Order")
    control_role: RoleName | None = Field(None, title="Who can switch it (empty = module default)")
    critical: bool = Field(False, title="Powers critical equipment",
                           description="Never part of group or checklist actions; turning it off asks for confirmation.")
    checklist: bool = Field(False, title="Show on the departure checklist")
    checklist_note: str = Field("", max_length=120, title="Checklist reminder",
                                description="For example: Disconnect and store the outdoor plug.")
    auto_off: bool = Field(False, title="Turn off automatically at the checklist stage",
                           description="Only when explicitly turned on for this outlet.")
    floorplan: FloorplanPosition | None = Field(None, title="Floorplan position")

    @field_validator("entity_id")
    @classmethod
    def _switch(cls, v: str) -> str:
        return _entity("switch.")(v)  # type: ignore[return-value]

    @field_validator("icon")
    @classmethod
    def _icon(cls, v: str) -> str:
        if v not in ICONS:
            raise ValueError(f"Unknown icon {v!r}. Use one of: {', '.join(ICONS)}.")
        return v

    @model_validator(mode="after")
    def _safe(self):
        if self.critical and self.auto_off:
            raise ValueError(f"{self.name}: an outlet that powers critical equipment cannot be turned off automatically.")
        return self


class EnergyConfig(BaseModel):
    """Sensors of the whole physical device. All optional: not every plug has them."""

    daily_entity: str | None = Field(None, title="Energy today (kWh, resets daily)")
    total_entity: str | None = Field(None, title="Total energy (kWh)")
    power_entity: str | None = Field(None, title="Power now (W)")
    current_entity: str | None = Field(None, title="Current (A)")
    voltage_entity: str | None = Field(None, title="Voltage (V)")
    reset_button: str | None = Field(None, title="Energy counter reset button")

    @field_validator("daily_entity", "total_entity", "power_entity", "current_entity", "voltage_entity")
    @classmethod
    def _sensor(cls, v: str | None) -> str | None:
        return _entity("sensor.")(v)

    @field_validator("reset_button")
    @classmethod
    def _button(cls, v: str | None) -> str | None:
        return _entity("button.")(v)


class DiagnosticsConfig(BaseModel):
    """Where a device's network details are, if it has any. The attributes are read from one entity."""

    entity_id: str | None = Field(None, title="Entity with the network attributes (empty = the first outlet)")
    ip_attribute: str | None = Field("IP", max_length=40, title="IP address attribute")
    rssi_attribute: str | None = Field("RSSI", max_length=40, title="Wi-Fi signal (RSSI) attribute")
    ssid_attribute: str | None = Field("SSID", max_length=40, title="Wi-Fi network (SSID) attribute")
    rssi_entity: str | None = Field(None, title="Or a signal-strength sensor (dBm)")

    @field_validator("entity_id", "ip_attribute", "rssi_attribute", "ssid_attribute")
    @classmethod
    def _blank(cls, v: str | None) -> str | None:
        return (v or "").strip() or None

    @field_validator("rssi_entity")
    @classmethod
    def _rssi(cls, v: str | None) -> str | None:
        return _entity("sensor.")(v)


class DeviceConfig(BaseModel):
    key: str = Field(min_length=1, max_length=32, pattern=KEY, title="Short id")
    name: str = Field(min_length=1, max_length=60, title="Device name")
    manufacturer: str = Field("", max_length=60, title="Manufacturer")
    model: str = Field("", max_length=60, title="Model")
    identifier: str = Field("", max_length=60, title="Device identifier (MAC or serial)")
    enabled: bool = Field(True, title="Shown in RV Central")
    order: int = Field(100, ge=0, le=100000, title="Order")
    outlets: list[OutletConfig] = Field(default_factory=list, max_length=16, title="Outlets")
    energy: EnergyConfig = Field(default_factory=EnergyConfig, title="Energy sensors")
    diagnostics: DiagnosticsConfig = Field(default_factory=DiagnosticsConfig, title="Network diagnostics")
    show_energy_chart: bool = Field(True, title="Show the energy history chart")


class GroupConfig(BaseModel):
    key: str = Field(min_length=1, max_length=32, pattern=KEY, title="Short id")
    name: str = Field(min_length=1, max_length=60, title="Name")
    outlets: list[str] = Field(default_factory=list, max_length=64, title="Outlets")


class ScheduleConfig(BaseModel):
    key: str = Field(min_length=1, max_length=32, pattern=KEY, title="Short id")
    name: str = Field(min_length=1, max_length=60, title="Name")
    enabled: bool = Field(False, title="Active")
    action: Literal["on", "off"] = Field("on", title="Turn")
    outlets: list[str] = Field(default_factory=list, max_length=64, title="Outlets")
    groups: list[str] = Field(default_factory=list, max_length=16, title="Groups")
    trigger: Literal["time", "sunrise", "sunset"] = Field("time", title="When")
    at: str | None = Field(None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$", title="Time (HH:MM, local)")
    offset_minutes: int = Field(0, ge=-240, le=240, title="Minutes after (negative: before) sunrise/sunset")
    days: list[int] = Field(default_factory=lambda: list(range(7)), title="Days (0 = Monday)")

    @field_validator("days")
    @classmethod
    def _days(cls, v: list[int]) -> list[int]:
        if not v or any(d < 0 or d > 6 for d in v):
            raise ValueError("Pick at least one day (0 = Monday … 6 = Sunday).")
        return sorted(set(v))

    @model_validator(mode="after")
    def _when(self):
        if self.trigger == "time" and not self.at:
            raise ValueError(f"Schedule {self.name}: enter a time.")
        if not self.outlets and not self.groups:
            raise ValueError(f"Schedule {self.name}: pick at least one outlet or group.")
        return self


def default_devices() -> list[DeviceConfig]:
    """The Wyze Outdoor Plug (WLPPO) set up through Home Assistant's WyzeAPI integration. Editable in settings."""
    return [DeviceConfig(
        key="outdoor_plug", name="Outdoor Plug", manufacturer="Wyze", model="Outdoor Plug (WLPPO)",
        identifier="7c78b22624c8", order=10,
        outlets=[
            OutletConfig(key="blowups", name="Blowups", entity_id="switch.outdoor_plug_7c78b22624c8_blowups",
                         icon="fan", order=10),
            OutletConfig(key="holiday_lights", name="Holiday Lights", icon="string_lights", order=20,
                         entity_id="switch.outdoor_plug_7c78b22624c8_holiday_lights"),
        ],
        energy=EnergyConfig(daily_entity="sensor.wyze_plug_outdoor_daily_energy_usage",
                            total_entity="sensor.wyze_plug_outdoor_total_energy_usage",
                            reset_button="button.wyze_plug_outdoor_energy_usage_reset"),
    )]


class OutletsSettings(BaseModel):
    devices: list[DeviceConfig] = Field(default_factory=default_devices, max_length=40, title="Devices")
    groups: list[GroupConfig] = Field(default_factory=list, max_length=20, title="Groups")
    schedules: list[ScheduleConfig] = Field(default_factory=list, max_length=40, title="Schedules")
    view_role: RoleName = Field("viewer", title="Who can see the outlets")
    control_role: RoleName = Field("member", title="Who can switch outlets (unless an outlet says otherwise)")
    schedule_role: RoleName = Field("adult", title="Who can set timers")
    command_timeout_seconds: int = Field(15, ge=3, le=120, title="Wait for Home Assistant to confirm a command (seconds)",
                                         description="After this the command is shown as not confirmed and the real state is shown.")
    schedule_grace_minutes: int = Field(10, ge=1, le=120, title="Run a missed schedule up to (minutes) late",
                                        description="After a restart, schedules more than this late are skipped, not run.")
    checklist_stage: str = Field("Breakdown", max_length=120, title="Checklist stage for automatic turn-off",
                                 description="Stage name or id. Only outlets with automatic turn-off enabled are switched.")
    show_energy_reset: bool = Field(False, title="Advanced: show the energy counter reset button",
                                    description="Resets the plug's energy counters. Needs confirmation; admins only.")
    history_days: int = Field(90, ge=7, le=730, title="Energy history to show (days)")

    @model_validator(mode="after")
    def _unique(self):
        dkeys = [d.key for d in self.devices]
        if len(dkeys) != len(set(dkeys)):
            raise ValueError("Each device needs its own short id.")
        okeys = [o.key for d in self.devices for o in d.outlets]
        if len(okeys) != len(set(okeys)):
            raise ValueError("Each outlet needs its own short id (across all devices).")
        ents = [o.entity_id for d in self.devices for o in d.outlets]
        if len(ents) != len(set(ents)):
            raise ValueError("Each switch entity can be one outlet only.")
        known = set(okeys)
        gkeys = [g.key for g in self.groups]
        if len(gkeys) != len(set(gkeys)):
            raise ValueError("Each group needs its own short id.")
        for g in self.groups:
            bad = [k for k in g.outlets if k not in known]
            if bad:
                raise ValueError(f"Group {g.name}: unknown outlet {', '.join(bad)}.")
        skeys = [s.key for s in self.schedules]
        if len(skeys) != len(set(skeys)):
            raise ValueError("Each schedule needs its own short id.")
        for s in self.schedules:
            bad = [k for k in s.outlets if k not in known] + [k for k in s.groups if k not in set(gkeys)]
            if bad:
                raise ValueError(f"Schedule {s.name}: unknown outlet or group {', '.join(bad)}.")
        return self

    def outlet(self, key: str) -> tuple[DeviceConfig, OutletConfig] | None:
        for d in self.devices:
            for o in d.outlets:
                if o.key == key:
                    return d, o
        return None

    def device(self, key: str) -> DeviceConfig | None:
        return next((d for d in self.devices if d.key == key), None)


def settings_from(registry) -> OutletsSettings:
    return OutletsSettings.model_validate(registry.settings_for(MODULE) if registry is not None else {})


def entity_ids(s: OutletsSettings) -> set[str]:
    """Every Home Assistant entity this module reads."""
    out: set[str] = set()
    for d in s.devices:
        if not d.enabled:
            continue
        out |= {o.entity_id for o in d.outlets}
        e = d.energy
        out |= {x for x in (e.daily_entity, e.total_entity, e.power_entity, e.current_entity, e.voltage_entity,
                            e.reset_button, d.diagnostics.entity_id, d.diagnostics.rssi_entity) if x}
    return out


async def _broadcast() -> None:
    await hub.broadcast(Event(id=uuid.uuid4(), type="telemetry.updated", payload={"module": MODULE},
                              created_at=ha_cache.now()))


async def _on_ha_update(session: AsyncSession, changed: set[str], registry) -> None:
    """Home Assistant reported a change (WebSocket, or the polls while it is down): refresh screens if it is ours."""
    if changed and not changed & entity_ids(settings_from(registry)):
        return
    await _broadcast()


ha_cache.on_update(MODULE, _on_ha_update)
# While the WebSocket is down, the Home Assistant module reads outlet switches every few seconds.
ha_cache.watch(MODULE, lambda reg: sorted(o.entity_id for d in settings_from(reg).devices if d.enabled for o in d.outlets))


# ---- pending commands --------------------------------------------------------------------------------------
# outlet key -> {"action", "sent_at", "status": sent | failed | unconfirmed, "error", "source"}
_pending: dict[str, dict] = {}
_last_command: dict[str, float] = {}
SHOW_RESULT_S = 60


def _reconcile(key: str, state: str, timeout: int, now: datetime) -> dict | None:
    p = _pending.get(key)
    if p is None:
        return None
    age = (now - p["sent_at"]).total_seconds()
    if p["status"] == "sent" and state == p["action"]:
        _pending.pop(key, None)  # Home Assistant reports the requested state: confirmed
        return None
    if p["status"] == "sent" and age > timeout:
        p["status"] = "unconfirmed"
        p["error"] = f"Home Assistant did not report the outlet {p['action']} within {timeout} s."
        log.info("outlet %s: turn_%s not confirmed within %d s (state %s)", key, p["action"], timeout, state)
    if p["status"] != "sent" and age > timeout + SHOW_RESULT_S:
        _pending.pop(key, None)
        return None
    return {k: p.get(k) for k in ("action", "sent_at", "status", "error", "source")}


# ---- views -------------------------------------------------------------------------------------------------
def _role_ok(user_role: str | None, need: str) -> bool:
    return user_role is not None and role_at_least(user_role, Role(need))


def outlet_view(s: OutletsSettings, d: DeviceConfig, o: OutletConfig, r: HAEntity | None, role: str | None,
                ha_state: str, now: datetime) -> dict:
    present = bool(r and r.present)
    state = logic.outlet_state(present, r.state if r else None)
    pending = _reconcile(o.key, state, s.command_timeout_seconds, now)
    need = o.control_role or s.control_role
    blocked = None
    if not _role_ok(role, need):
        blocked = f"Needs the {need} role."
    elif ha_state in ("disabled", "not_set_up"):
        blocked = "Home Assistant is not set up."
    elif state in ("unavailable", "missing"):
        blocked = f"{o.name} is unavailable in Home Assistant." if state == "unavailable" else f"{o.entity_id} is not in Home Assistant."
    elif pending and pending["status"] == "sent":
        blocked = "Waiting for Home Assistant to confirm the last command."
    return {
        "key": o.key, "device": d.key, "name": o.name, "icon": o.icon, "entity_id": o.entity_id, "order": o.order,
        "dashboard": o.dashboard, "critical": o.critical, "checklist": o.checklist, "checklist_note": o.checklist_note,
        "auto_off": o.auto_off, "state": state, "present": present, "available": state in ("on", "off", "unknown"),
        "friendly_name": r.friendly_name if present else None,
        "last_changed": r.last_changed if present else None, "last_updated": r.last_updated if present else None,
        "pending": pending, "can_control": blocked is None, "control_blocked": blocked, "control_role": need,
        "floorplan": o.floorplan.model_dump() if o.floorplan else None,
    }


def _num(r: HAEntity | None) -> dict | None:
    """A configured sensor's value: None when not configured. Unavailable is value None, never 0."""
    if r is None:
        return {"value": None, "unit": None, "available": False, "present": False, "last_changed": None}
    v = ha_cache.to_number(r.state) if r.present else None
    return {"value": v, "unit": r.unit, "available": v is not None, "present": bool(r.present),
            "last_changed": r.last_changed if r.present else None}


def device_view(s: OutletsSettings, d: DeviceConfig, rows: dict[str, HAEntity], role: str | None, ha_state: str,
                now: datetime, admin: bool) -> dict:
    outlets = [outlet_view(s, d, o, rows.get(o.entity_id), role, ha_state, now)
               for o in sorted((o for o in d.outlets if o.enabled), key=lambda o: (o.order, o.name.lower()))]
    avail = [o for o in outlets if o["state"] not in ("unavailable", "missing")]
    status = ("no_outlets" if not outlets else "online" if len(avail) == len(outlets)
              else "offline" if not avail else "partial")
    e = d.energy

    def sensor(eid: str | None) -> dict | None:
        return None if not eid else _num(rows.get(eid))

    # Network attributes are the same on every outlet of a device: read them once, from one entity.
    dg = d.diagnostics
    diag_eid = dg.entity_id or (d.outlets[0].entity_id if d.outlets else None)
    dr = rows.get(diag_eid) if diag_eid else None
    rssi_row = rows.get(dg.rssi_entity) if dg.rssi_entity else None
    diag = logic.diagnostics((dr.attributes or {}) if dr and dr.present else {}, ip_attr=dg.ip_attribute,
                             rssi_attr=dg.rssi_attribute, ssid_attr=dg.ssid_attribute,
                             rssi_state=(rssi_row.state if rssi_row and rssi_row.present else None) if dg.rssi_entity else None)
    has_diag = any(diag[k] is not None for k in ("ip", "ssid", "rssi_dbm"))
    energy = {
        "today": sensor(e.daily_entity), "total": sensor(e.total_entity),
        # Live readings only when such entities exist; never derived or estimated.
        "power": sensor(e.power_entity), "current": sensor(e.current_entity), "voltage": sensor(e.voltage_entity),
        "configured": bool(e.daily_entity or e.total_entity),
        "can_reset": bool(admin and s.show_energy_reset and e.reset_button),
    }
    return {
        "key": d.key, "name": d.name, "manufacturer": d.manufacturer, "model": d.model, "identifier": d.identifier,
        "order": d.order, "status": status, "outlets": outlets, "energy": energy,
        "show_energy_chart": d.show_energy_chart and energy["configured"],
        "network": diag | {"available": has_diag, "source_entity": diag_eid if has_diag else None,
                           "last_updated": dr.last_updated if dr and dr.present else None},
    }


async def snapshot(session: AsyncSession, registry, user: User | None) -> dict:
    s = settings_from(registry)
    rows = await ha_cache.get_states(session, sorted(entity_ids(s)))
    conn = await connection_info(session, registry)
    now = ha_cache.now()
    role = user.role if user else None
    admin = bool(user and role_at_least(user.role, Role.admin))
    devices = [device_view(s, d, rows, role, conn["state"], now, admin)
               for d in sorted((d for d in s.devices if d.enabled), key=lambda d: (d.order, d.name.lower()))]
    outlets = [o for d in devices for o in d["outlets"]]
    timers = (await session.execute(select(OutletTimer).where(OutletTimer.status == "pending")
                                    .order_by(OutletTimer.due_at))).scalars().all()
    runs = {r.key: r for r in (await session.execute(select(OutletRun))).scalars()}
    tz, pos, _ = await local_context(session, registry)
    return {
        "at": now, "devices": devices,
        "summary": {"outlets": len(outlets), "on": sum(o["state"] == "on" for o in outlets),
                    "unavailable": sum(o["state"] in ("unavailable", "missing") for o in outlets)},
        "groups": [{"key": g.key, "name": g.name, "outlets": g.outlets} for g in s.groups],
        "timers": [{"id": str(t.id), "outlet": t.outlet_key, "action": t.action, "due_at": t.due_at} for t in timers],
        "schedules": [schedule_view(sc, runs.get(f"schedule:{sc.key}"), tz, pos, now) for sc in s.schedules],
        "ha": {"state": conn["state"], "live": conn["live"]["state"]},
        "settings": {"command_timeout_seconds": s.command_timeout_seconds,
                     "can_schedule": _role_ok(role, s.schedule_role), "schedule_role": s.schedule_role,
                     "timezone": str(tz), "has_position": pos is not None},
        "floorplan": await _floorplan(registry),
        "off_note": OFF_NOTE,
    }


async def _floorplan(registry) -> dict | None:
    if registry is None or not registry.is_enabled("compass"):
        return None
    from rvcc.modules.compass.models import CompassFloorplan  # the RV floorplan is shared with Compass Connect

    async with database.session() as session:
        row = await session.get(CompassFloorplan, 1)
        return {"width": row.width, "height": row.height, "version": row.version} if row else None


# ---- commands ------------------------------------------------------------------------------------------------
class CommandError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code = status, code


async def send(session: AsyncSession, registry, key: str, action: str, *, user: User | None, source: str,
               confirm_critical: bool = False) -> dict:
    """Turn one outlet on or off with an explicit service call; the outlet is pending until Home Assistant confirms.

    user None = the server itself (schedule, timer, checklist), which skips role checks but not availability.
    Raises CommandError. Never retried: a command that timed out may still have been carried out.
    """
    s = settings_from(registry)
    found = s.outlet(key)
    if found is None or not found[0].enabled or not found[1].enabled:
        raise CommandError(404, "not_found", f"No outlet {key!r}.")
    d, o = found
    need = o.control_role or s.control_role
    if user is not None and not role_at_least(user.role, Role(need)):
        raise CommandError(403, "forbidden", f"Switching {o.name} needs the {need} role.")
    if action == "off" and o.critical and user is not None and not confirm_critical:
        raise CommandError(409, "confirm_critical", f"{o.name} powers critical equipment. Confirm to turn it off.")
    row = (await ha_cache.get_states(session, [o.entity_id])).get(o.entity_id)
    state = logic.outlet_state(bool(row and row.present), row.state if row else None)
    if state == "missing":
        raise CommandError(409, "unavailable", f"{o.entity_id} is not in Home Assistant.")
    if state == "unavailable":
        raise CommandError(409, "unavailable", f"{o.name} is unavailable in Home Assistant.")
    p = _pending.get(key)
    if p and p["status"] == "sent" and (ha_cache.now() - p["sent_at"]).total_seconds() <= s.command_timeout_seconds:
        if p["action"] == action:
            return {"status": "pending", "outlet": key}  # a double tap: the first command is still on its way
    now_m = _time.monotonic()
    if user is not None and now_m - _last_command.get(key, 0.0) < 0.5:
        raise CommandError(429, "too_fast", "Commands are coming too fast.")
    _last_command[key] = now_m
    _pending[key] = {"action": action, "sent_at": ha_cache.now(), "status": "sent", "error": None, "source": source}
    audit.record(session, "outlets.command", actor_id=user.id if user else None, target=o.entity_id,
                 detail={"outlet": key, "service": f"switch.turn_{action}", "source": source})
    await session.commit()
    log.info("outlet %s (%s): switch.turn_%s requested by %s", key, o.entity_id, action, source)
    try:
        await ha.call_service(session, registry, "switch", f"turn_{action}", {"entity_id": o.entity_id})
    except (ha.NotAllowed, ha.NotSetUp, AdapterError) as exc:
        _pending[key].update(status="failed", error=str(exc)[:300])
        log.info("outlet %s: switch.turn_%s failed: %s", key, action, exc)
        await _broadcast()
        code = "ha_unavailable" if isinstance(exc, ha.NotSetUp) else "homeassistant_error"
        raise CommandError(502 if code == "homeassistant_error" else 409, code, str(exc)) from exc
    await _broadcast()
    return {"status": "pending", "outlet": key}


async def send_many(session: AsyncSession, registry, keys: list[str], action: str, *, user: User | None,
                    source: str) -> dict:
    """Group action: each outlet gets its own call, so one unavailable plug does not stop the others.
    Critical outlets are always skipped by group actions."""
    s = settings_from(registry)
    done, skipped = [], []
    for k in dict.fromkeys(keys):
        f = s.outlet(k)
        if f and f[1].critical:
            skipped.append({"key": k, "reason": "powers critical equipment"})
            continue
        try:
            await send(session, registry, k, action, user=user, source=source)
            done.append(k)
        except CommandError as exc:
            skipped.append({"key": k, "reason": str(exc)})
    return {"sent": done, "skipped": skipped}


def group_outlets(s: OutletsSettings, group_keys: list[str], outlet_keys: list[str]) -> list[str]:
    out = list(outlet_keys)
    for g in s.groups:
        if g.key in group_keys:
            out += g.outlets
    return list(dict.fromkeys(out))


# ---- local time and position (for schedules) ------------------------------------------------------------------
async def local_context(session: AsyncSession, registry) -> tuple[ZoneInfo, tuple[float, float] | None, str]:
    """The RV's time zone and GPS position (from the Location module), with where the time zone came from."""
    pos, tzname, source = None, None, "default"
    try:
        from rvcc.modules.control_center import telemetry

        v = telemetry.view("location.fix", (await telemetry.latest(session, ["location.fix"])).get("location.fix"))
        fix = v.value if isinstance(v.value, dict) else None
        if fix and fix.get("latitude") is not None and fix.get("longitude") is not None:
            pos = (float(fix["latitude"]), float(fix["longitude"]))
        if fix and fix.get("timezone"):
            tzname, source = fix["timezone"], "location"
    except Exception:  # noqa: BLE001  (no location module or no fix yet)
        log.debug("no location fix", exc_info=True)
    if tzname is None and registry is not None:
        tzname = registry.settings_for("location").get("timezone")
        source = "location settings" if tzname else "default"
    try:
        return ZoneInfo(tzname or "America/Chicago"), pos, source
    except Exception:  # noqa: BLE001
        return ZoneInfo("UTC"), pos, "default"


def schedule_view(sc: ScheduleConfig, run: OutletRun | None, tz: ZoneInfo, pos, now: datetime) -> dict:
    """The schedule with its next run time (in the RV's local time) and its last result."""
    nxt, reason = None, None
    local_today = now.astimezone(tz).date()
    for i in range(8):
        day = local_today + timedelta(days=i)
        if day.weekday() not in sc.days:
            continue
        at, reason = logic.fire_time(sc.trigger, sc.at, sc.offset_minutes, day, tz, pos)
        if at is not None and at > now and not (run and run.last_run_on == day):
            nxt, reason = at, None
            break
    return {**sc.model_dump(), "next_run": nxt if sc.enabled else None, "problem": reason if sc.enabled else None,
            "last_run_at": run.last_run_at if run else None, "last_result": run.last_result if run else None}


# ---- server-side scheduler (schedules and countdown timers) -------------------------------------------------------
_registry_ref: dict = {}


async def _run(session: AsyncSession, key: str, day: date | None, result: str) -> None:
    row = await session.get(OutletRun, key)
    if row is None:
        row = OutletRun(key=key)
        session.add(row)
    row.last_run_on, row.last_run_at, row.last_result = day, ha_cache.now(), result[:300]
    await session.commit()


def _summary(r: dict) -> str:
    parts = [f"{len(r['sent'])} sent"]
    if r["skipped"]:
        parts.append("skipped " + ", ".join(f"{x['key']} ({x['reason']})" for x in r["skipped"]))
    return "; ".join(parts)


async def run_due(session: AsyncSession, registry, now: datetime | None = None) -> list[str]:
    """Carry out due countdown timers and schedules. Returns what ran (for logs and tests).

    While the RV is moving, schedules and timers that switch on are skipped for good. A timer that switches off runs."""
    from rvcc.modules.location import motion

    now = now or ha_cache.now()
    paused = await motion.hold(session, registry, now)
    s = settings_from(registry)
    ran: list[str] = []
    timers = (await session.execute(select(OutletTimer).where(OutletTimer.status == "pending", OutletTimer.due_at <= now)
                                    .order_by(OutletTimer.due_at))).scalars().all()
    for t in timers:
        late = (now - t.due_at).total_seconds()
        if late > s.schedule_grace_minutes * 60:
            t.status, t.result, t.finished_at = "expired", f"Skipped: the server was not running at {t.due_at:%H:%M} UTC.", now
            await session.commit()
            continue
        if paused is not None and t.action != "off":
            t.status, t.result, t.finished_at = "expired", f"Skipped: {paused.reason}.", now
            await session.commit()
            continue
        try:
            await send(session, registry, t.outlet_key, t.action, user=None, source="timer")
            t.status, t.result = "done", "Command sent"
        except CommandError as exc:
            t.status, t.result = "failed", str(exc)[:300]
        t.finished_at = ha_cache.now()
        await session.commit()
        ran.append(f"timer:{t.id}")
    if s.schedules:
        tz, pos, _ = await local_context(session, registry)
        today = now.astimezone(tz).date()
        runs = {r.key: r for r in (await session.execute(select(OutletRun))).scalars()}
        for sc in s.schedules:
            if not sc.enabled or today.weekday() not in sc.days:
                continue
            at, _reason = logic.fire_time(sc.trigger, sc.at, sc.offset_minutes, today, tz, pos)
            run = runs.get(f"schedule:{sc.key}")
            if not logic.is_due(at, now, run.last_run_on if run else None, today, s.schedule_grace_minutes):
                continue
            if paused is not None:
                await _run(session, f"schedule:{sc.key}", today, f"Skipped: {paused.reason}")
                continue
            await _run(session, f"schedule:{sc.key}", today, "Running")  # once per day even if a command hangs
            r = await send_many(session, registry, group_outlets(s, sc.groups, sc.outlets), sc.action, user=None,
                                source=f"schedule {sc.name}")
            await _run(session, f"schedule:{sc.key}", today, _summary(r))
            log.info("outlet schedule %s ran: %s", sc.key, _summary(r))
            ran.append(f"schedule:{sc.key}")
    return ran


async def scheduler_job(ctx: JobContext) -> None:
    _registry_ref["registry"] = ctx.registry
    reg = ctx.registry
    if reg is None or not reg.is_enabled(HA):
        return
    async with database.session() as session:
        if await run_due(session, reg):
            await _broadcast()


# ---- departure checklist -------------------------------------------------------------------------------------------
async def _current_stage(session: AsyncSession) -> tuple[uuid.UUID | None, dict | None]:
    from rvcc.modules.checklist.models import Cycle, StageInstance

    cycle = (await session.execute(select(Cycle).where(Cycle.status == "active"))).scalars().first()
    if cycle is None:
        return None, None
    stage = (await session.execute(select(StageInstance).where(StageInstance.cycle_id == cycle.id,
                                                               StageInstance.position == cycle.current_stage))).scalars().first()
    return cycle.id, ({"id": stage.stage_def_id, "name": stage.name} if stage else None)


def _stage_matches(stage: dict | None, wanted: str) -> bool:
    w = wanted.strip().lower()
    return bool(stage and w and (stage["id"].lower() == w or stage["name"].strip().lower() == w))


async def checklist_auto_off(session: AsyncSession, registry) -> dict | None:
    """When the travel checklist reaches the configured stage, turn off the outlets with auto_off (once per cycle)."""
    if registry is None or not registry.is_enabled(MODULE) or not registry.is_enabled("checklist"):
        return None
    s = settings_from(registry)
    keys = [o.key for d in s.devices if d.enabled for o in d.outlets if o.enabled and o.auto_off and not o.critical]
    if not keys:
        return None
    cycle_id, stage = await _current_stage(session)
    if cycle_id is None or not _stage_matches(stage, s.checklist_stage):
        return None
    run_key = f"checklist:{cycle_id}"
    if await session.get(OutletRun, run_key) is not None:
        return None  # already done for this trip (events can be redelivered)
    await _run(session, run_key, None, "Running")
    r = await send_many(session, registry, keys, "off", user=None, source=f"checklist stage {stage['name']}")
    await _run(session, run_key, None, _summary(r))
    log.info("checklist stage %s: automatic outlet turn-off: %s", stage["name"], _summary(r))
    return r


async def _on_checklist_event(event: Event, session: AsyncSession) -> None:
    await checklist_auto_off(session, _registry_ref.get("registry"))


async def checklist_view(session: AsyncSession, registry, user: User) -> dict:
    s = settings_from(registry)
    snap = await snapshot(session, registry, user)
    outlets = [o for d in snap["devices"] for o in d["outlets"] if o["checklist"]]
    cycle_id, stage = await _current_stage(session) if registry.is_enabled("checklist") else (None, None)
    run = None
    if cycle_id is not None:
        run = await session.get(OutletRun, f"checklist:{cycle_id}")
    return {"outlets": outlets, "stage": stage, "auto_off_stage": s.checklist_stage,
            "auto_off_outlets": [o["key"] for o in outlets if o["auto_off"]],
            "at_auto_off_stage": _stage_matches(stage, s.checklist_stage),
            "auto_off_result": run.last_result if run else None, "off_note": OFF_NOTE}


# ---- energy history ---------------------------------------------------------------------------------------------------
_energy_cache: dict[tuple, tuple[float, dict]] = {}
ENERGY_CACHE_S = 600


async def energy_history(session: AsyncSession, registry, d: DeviceConfig, days: int) -> dict:
    """Daily, weekly and monthly kWh for a device from Home Assistant: long-term statistics first, recorder
    history (reset-aware) as the fallback. Cached for 10 minutes."""
    eid = d.energy.total_entity or d.energy.daily_entity
    if not eid:
        return {"source": "none", "entity_id": None, "note": "No energy sensor configured.", **logic.aggregate({}, date.today())}
    ck = (d.key, eid, days)
    hit = _energy_cache.get(ck)
    if hit and _time.monotonic() - hit[0] < ENERGY_CACHE_S:
        return hit[1]
    tz, _, _ = await local_context(session, registry)
    now = ha_cache.now()
    today = now.astimezone(tz).date()
    start = datetime.combine(today - timedelta(days=days - 1), datetime.min.time(), tz)
    source, note, per_day = "statistics", None, {}
    try:
        stats = await ha.statistics(session, registry, [eid], start, now, period="day", types=("change",),
                                    units={"energy": "kWh"})
        per_day = logic.daily_from_statistics(stats.get(eid) or [], tz)
        if not per_day:
            raise AdapterError("no long-term statistics yet")
    except (AdapterError, ha.NotSetUp) as exc:
        log.info("outlets %s: statistics unavailable (%s); using recorder history", d.key, exc)
        source = "history"
        try:
            hist = await ha.history_points(session, registry, [eid], max(start, now - timedelta(days=10)), now)
            pts = [(t, ha_cache.to_number(v)) for t, v in hist.get(eid, [])]
            per_day = logic.daily_from_points(pts, tz)
            note = "From Home Assistant's recorder history (about 10 days). Long-term statistics were not available."
        except (AdapterError, ha.NotSetUp) as exc2:
            source, note = "none", f"Energy history unavailable: {exc2}"
    out = {"source": source, "entity_id": eid, "note": note, "timezone": str(tz), **logic.aggregate(per_day, today)}
    if source != "none":
        _energy_cache[ck] = (_time.monotonic(), out)
    return out


# ---- API ---------------------------------------------------------------------------------------------------------------
router = APIRouter(prefix="/api/outlets", tags=["outlets"])


def _viewer(request: Request, user: User) -> OutletsSettings:
    s = settings_from(request.app.state.registry)
    if not role_at_least(user.role, Role(s.view_role)):
        raise HTTPException(403, detail={"code": "forbidden", "required_role": s.view_role})
    return s


def _http(exc: CommandError) -> HTTPException:
    return HTTPException(exc.status, detail={"code": exc.code, "message": str(exc)})


@router.get("/current")
async def current(request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    _viewer(request, user)
    _registry_ref["registry"] = request.app.state.registry
    return await snapshot(db, request.app.state.registry, user)


class Command(BaseModel):
    action: Literal["on", "off"]
    confirm_critical: bool = False


@router.post("/outlets/{key}/command", status_code=202)
async def command(key: str, body: Command, request: Request, user: User = Depends(current_user),
                  db: AsyncSession = Depends(get_db)) -> dict:
    """Turn an outlet on or off. Answers at once; the outlet shows pending until Home Assistant reports the new state."""
    _viewer(request, user)
    try:
        return await send(db, request.app.state.registry, key, body.action, user=user, source="user",
                          confirm_critical=body.confirm_critical)
    except CommandError as exc:
        raise _http(exc) from exc


class GroupCommand(BaseModel):
    action: Literal["on", "off"]
    outlets: list[str] = Field(default_factory=list, max_length=64)


@router.post("/groups/{key}/command", status_code=202)
async def group_command(key: str, body: GroupCommand, request: Request, user: User = Depends(current_user),
                        db: AsyncSession = Depends(get_db)) -> dict:
    """A group's outlets on or off (critical outlets are skipped). Key "_checklist" = the outlets on the checklist."""
    s = _viewer(request, user)
    if key == "_checklist":
        keys = [o.key for d in s.devices if d.enabled for o in d.outlets if o.enabled and o.checklist]
    else:
        g = next((g for g in s.groups if g.key == key), None)
        if g is None:
            raise HTTPException(404, detail={"code": "not_found", "message": f"No group {key!r}."})
        keys = g.outlets
    return await send_many(db, request.app.state.registry, keys, body.action, user=user, source=f"group {key}")


class TimerIn(BaseModel):
    action: Literal["on", "off"]
    minutes: int = Field(ge=1, le=24 * 60)


@router.post("/outlets/{key}/timers", status_code=201)
async def add_timer(key: str, body: TimerIn, request: Request, user: User = Depends(current_user),
                    db: AsyncSession = Depends(get_db)) -> dict:
    """Countdown: switch the outlet after N minutes. Runs on the server; replaces the outlet's earlier countdown."""
    s = _viewer(request, user)
    if not role_at_least(user.role, Role(s.schedule_role)):
        raise HTTPException(403, detail={"code": "forbidden", "required_role": s.schedule_role})
    found = s.outlet(key)
    if found is None:
        raise HTTPException(404, detail={"code": "not_found", "message": f"No outlet {key!r}."})
    d, o = found
    need = o.control_role or s.control_role
    if not role_at_least(user.role, Role(need)):
        raise HTTPException(403, detail={"code": "forbidden", "required_role": need})
    if o.critical and body.action == "off":
        raise HTTPException(409, detail={"code": "critical", "message": f"{o.name} powers critical equipment; no automatic turn-off."})
    now = ha_cache.now()
    for t in (await db.execute(select(OutletTimer).where(OutletTimer.outlet_key == key, OutletTimer.status == "pending"))).scalars():
        t.status, t.result, t.finished_at = "cancelled", "Replaced by a new countdown", now
    t = OutletTimer(outlet_key=key, action=body.action, due_at=now + timedelta(minutes=body.minutes), status="pending",
                    created_by=user.id, created_at=now)
    db.add(t)
    audit.record(db, "outlets.timer_set", actor_id=user.id, target=o.entity_id,
                 detail={"outlet": key, "action": body.action, "minutes": body.minutes})
    await db.commit()
    await _broadcast()
    return {"id": str(t.id), "outlet": key, "action": t.action, "due_at": t.due_at}


@router.delete("/timers/{timer_id}", status_code=204)
async def cancel_timer(timer_id: uuid.UUID, request: Request, user: User = Depends(current_user),
                       db: AsyncSession = Depends(get_db)) -> None:
    s = _viewer(request, user)
    if not role_at_least(user.role, Role(s.schedule_role)):
        raise HTTPException(403, detail={"code": "forbidden", "required_role": s.schedule_role})
    t = await db.get(OutletTimer, timer_id)
    if t is None or t.status != "pending":
        raise HTTPException(404, detail={"code": "not_found", "message": "No such countdown."})
    t.status, t.result, t.finished_at = "cancelled", "Cancelled", ha_cache.now()
    audit.record(db, "outlets.timer_cancelled", actor_id=user.id, target=t.outlet_key)
    await db.commit()
    await _broadcast()


@router.get("/devices/{key}/energy")
async def energy(key: str, request: Request, days: int | None = Query(None, ge=7, le=730),
                 user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """The device's energy history from Home Assistant (once per physical device, never per outlet)."""
    s = _viewer(request, user)
    d = s.device(key)
    if d is None or not d.enabled:
        raise HTTPException(404, detail={"code": "not_found", "message": f"No device {key!r}."})
    return await energy_history(db, request.app.state.registry, d, days or s.history_days)


class ResetIn(BaseModel):
    confirm: str = Field(description='Must be "RESET".')


@router.post("/devices/{key}/energy-reset")
async def energy_reset(key: str, body: ResetIn, request: Request, user: User = Depends(require_role(Role.admin)),
                       db: AsyncSession = Depends(get_db)) -> dict:
    """Press the plug's energy counter reset button. Advanced setting, admins only, explicit confirmation."""
    reg = request.app.state.registry
    s = settings_from(reg)
    d = s.device(key)
    if d is None or not d.energy.reset_button:
        raise HTTPException(404, detail={"code": "not_found", "message": "This device has no reset button configured."})
    if not s.show_energy_reset:
        raise HTTPException(403, detail={"code": "reset_hidden", "message": "Turn on the energy reset button in advanced settings first."})
    if body.confirm != "RESET":
        raise HTTPException(400, detail={"code": "confirm", "message": 'Type RESET to confirm.'})
    audit.record(db, "outlets.energy_reset", actor_id=user.id, target=d.energy.reset_button, detail={"device": key})
    await db.commit()
    try:
        await ha.call_service(db, reg, "button", "press", {"entity_id": d.energy.reset_button})
    except (ha.NotAllowed, ha.NotSetUp, AdapterError) as exc:
        raise HTTPException(502, detail={"code": "homeassistant_error", "message": str(exc)}) from exc
    _energy_cache.clear()
    await _broadcast()
    return {"status": "pressed"}


@router.get("/checklist")
async def checklist(request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Outlets listed on the departure checklist, for the panel on the checklist's Today page."""
    _viewer(request, user)
    _registry_ref["registry"] = request.app.state.registry
    return await checklist_view(db, request.app.state.registry, user)


class Positions(BaseModel):
    positions: dict[str, FloorplanPosition | None]


@router.put("/positions")
async def set_positions(body: Positions, request: Request, user: User = Depends(require_role(Role.admin)),
                        db: AsyncSession = Depends(get_db)) -> dict:
    """Place (or remove, with null) outlet icons on the RV floorplan. Positions are percentages."""
    reg = request.app.state.registry
    s = settings_from(reg)
    unknown = [k for k in body.positions if s.outlet(k) is None]
    if unknown:
        raise HTTPException(404, detail={"code": "not_found", "message": f"No outlet {', '.join(unknown)}."})
    devices = []
    for d in s.devices:
        outs = [o.model_copy(update={"floorplan": body.positions[o.key]}) if o.key in body.positions else o for o in d.outlets]
        devices.append(d.model_copy(update={"outlets": outs}))
    await reg.update_settings(db, MODULE, {"devices": [d.model_dump(mode="json") for d in devices]}, user.id)
    await _broadcast()
    return {"positions": {o.key: o.floorplan.model_dump() for d in devices for o in d.outlets if o.floorplan}}


@router.get("/discovered")
async def discovered(request: Request, _: User = Depends(require_role(Role.admin)), db: AsyncSession = Depends(get_db)) -> dict:
    """For settings: candidate entities to map by hand. Nothing is added automatically. Switches already used
    by Compass Connect or listed here are marked, so they are not mapped twice."""
    reg = request.app.state.registry
    s = settings_from(reg)
    mine = {o.entity_id for d in s.devices for o in d.outlets}
    compass = {d.get("entity_id") for d in reg.settings_for("compass").get("devices", []) if isinstance(d, dict)}
    rows = (await db.execute(select(HAEntity).where(HAEntity.domain.in_(["switch", "sensor", "button"]),
                                                    HAEntity.present.is_(True)).order_by(HAEntity.entity_id))).scalars()
    out = []
    for r in rows:
        if r.domain == "sensor" and r.device_class not in ("energy", "power", "current", "voltage", "signal_strength"):
            continue
        used = "outlets" if r.entity_id in mine else "compass" if r.entity_id in compass else None
        out.append({"entity_id": r.entity_id, "name": r.friendly_name, "domain": r.domain, "state": r.state,
                    "device_class": r.device_class, "unit": r.unit, "used_by": used,
                    "attributes": sorted(k for k in (r.attributes or {}) if isinstance(k, str))[:30]})
    return {"entities": out, "icons": list(ICONS)}


manifest = ModuleManifest(
    id=MODULE, name="Smart Outlets", version="0.1.0",
    description="Smart plugs of any make through Home Assistant: individual outlet control with confirmed state, "
                "shared energy statistics per device, Wi-Fi diagnostics, floorplan icons, timers, schedules and "
                "departure-checklist reminders. Nothing is imported or scheduled automatically.",
    depends_on=("control_center", HA), settings_model=OutletsSettings,
    nav=[NavEntry(id="outlets.page", label="Outlets", path="/outlets", icon="plug")],
    cards=[CardSpec(id="outlets.card", title="Smart Outlets", default_order=33)],
    router=router,
    jobs=[JobSpec(name="scheduler", interval_seconds=15, run=scheduler_job)],
    event_handlers={"checklist.stage.completed": _on_checklist_event, "checklist.cycle.started": _on_checklist_event},
)


def _reset() -> None:
    """Tests: forget in-memory state."""
    _pending.clear()
    _last_command.clear()
    _energy_cache.clear()
