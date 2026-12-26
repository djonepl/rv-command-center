"""Smart devices: temperature/humidity, water leak, door/window/hatch and battery sensors from Home Assistant.

Capability-driven and brand-independent. A device is a device type (kinds.TYPES) plus Home Assistant
entities in roles (kinds.ROLES): temperature, humidity, leak, contact, battery, battery_low, battery
voltage/type/quantity, firmware and identify buttons. Devices are rows in smart_devices, added and
changed in the app (Settings › Smart devices, or Add device on the floor plan) with Home Assistant
discovery (discovery.py). No code change or rebuild is needed for a new sensor.

States come from the Home Assistant module's shared cache (live over its WebSocket, polling as the
fallback); this module never polls Home Assistant on its own. When one of its entities changes it:
- records leak and open/close transitions as events (smart_events),
- keeps a small runtime state per device (open since, leak active, last known readings), written only
  when something changes,
- writes temperature and humidity samples when the value changes (at most once a minute),
- tells screens (telemetry.updated).

Alerts (through the Alerts module): a leak is critical and stays while wet; it also stays when a wet
sensor goes offline, until a confirmed dry reading. Acknowledging never clears a leak. Leak sensors
going offline, doors left open, low batteries and temperature/humidity thresholds are warnings.
Spoken announcements: per device "default" (leaks only, through the destinations' filters), "on" (always,
with the device's own message, on chosen speakers, optionally repeated until acknowledged) or "off".

Commands: only Identify (button.press on the device's identify entities). Firmware is shown, never
installed. No water pump or valve automation here.
"""

import logging
import time
import uuid
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.adapters import AdapterError
from rvcc.core import audit
from rvcc.core.contract import AlertCondition, CardSpec, JobContext, JobSpec, ModuleManifest, NavEntry
from rvcc.core.deps import current_user, require_role
from rvcc.core.events import Event
from rvcc.core.models import ModuleState, Role, User
from rvcc.core.realtime import hub
from rvcc.db import db as database
from rvcc.db import get_db
from rvcc.modules import homeassistant as ha
from rvcc.modules.homeassistant import MODULE as HA
from rvcc.modules.homeassistant import cache as ha_cache
from rvcc.modules.homeassistant.models import HAEntity

from . import discovery
from . import logic as lg
from .kinds import CONTACT_TYPES, ICONS, ROLES, TYPES
from .models import SmartDevice, SmartEvent, SmartSample

log = logging.getLogger("rvcc.smart_devices")

MODULE = "smart_devices"
KEY = r"^[a-z0-9_-]+$"


# ---- settings -----------------------------------------------------------------------------------------------
class SmartSettings(BaseModel):
    battery_warning_pct: float = Field(30, ge=1, le=100, title="Battery getting low at or below (%)")
    battery_critical_pct: float = Field(15, ge=0, le=100, title="Battery critical at or below (%)")
    show_average: bool = Field(True, title="Show the average RV interior temperature and humidity")
    leak_message: str = Field("Warning. Water leak detected {location}.", min_length=3, max_length=200,
                              title="Spoken leak message", description="{name}, {room} and {location} are filled in.")
    open_message: str = Field("{name} has been open for {minutes} minutes.", min_length=3, max_length=200,
                              title="Spoken left-open message")
    offline_message: str = Field("{name} is offline.", min_length=3, max_length=200, title="Spoken offline message")
    keep_days: int = Field(400, ge=7, le=3650, title="Keep temperature and humidity history (days)")
    history_import_days: int = Field(10, ge=0, le=30, title="Import Home Assistant history when a sensor is added (days)")

    @model_validator(mode="after")
    def _check(self):
        if self.battery_critical_pct > self.battery_warning_pct:
            raise ValueError("Critical battery must be at or below the warning level.")
        return self


def settings_from(registry) -> SmartSettings:
    return SmartSettings.model_validate(registry.settings_for(MODULE) if registry is not None else {})


def imperial(registry) -> bool:
    return registry is None or registry.settings_for("control_center").get("units", "imperial") == "imperial"


class Display(BaseModel):
    size: Literal["s", "m", "l"] = "m"
    text_scale: float = Field(1.0, ge=0.6, le=2.0)
    mode: Literal["compact", "expanded"] = "compact"
    show_label: bool = False
    show_value: bool = True


class DeviceConfig(BaseModel):
    """Per-device options (smart_devices.config). Temperatures are stored in °C."""

    icon: str = Field("", max_length=32)
    dashboard: bool = True
    show_floorplan: bool = True
    alerts: bool = True
    # climate
    temperature_high: float | None = Field(None, ge=-60, le=90)
    temperature_low: float | None = Field(None, ge=-60, le=90)
    humidity_high: float | None = Field(None, ge=0, le=100)
    humidity_low: float | None = Field(None, ge=0, le=100)
    show_comfort: bool = True
    comfort_temp_low: float = Field(18.3, ge=-20, le=50)
    comfort_temp_high: float = Field(25.6, ge=-20, le=50)
    comfort_humidity_low: float = Field(30, ge=0, le=100)
    comfort_humidity_high: float = Field(60, ge=0, le=100)
    include_in_average: bool = True
    threshold_minutes: float = Field(5, ge=0, le=1440)
    # leak / contact / battery
    offline_alert: bool = False
    battery_alerts: bool = True
    left_open_minutes: float | None = Field(None, ge=0, le=1440)
    travel_readiness: bool = False
    spoken_location: str = Field("", max_length=80)
    # announcements: default = leaks only (speakers' own filters); on = always here, with this message; off = never
    announce: Literal["default", "on", "off"] = "default"
    announce_destinations: list[str] = Field(default_factory=list, max_length=20)
    announce_message: str = Field("", max_length=200)
    announce_repeat_minutes: int = Field(0, ge=0, le=240)
    announce_max_repeats: int = Field(5, ge=1, le=50)
    display: Display = Field(default_factory=Display)


def config_for(d: SmartDevice) -> DeviceConfig:
    t = TYPES.get(d.device_type)
    return DeviceConfig.model_validate({**(t.defaults if t else {}), **(d.config or {})})


# ---- entity helpers -----------------------------------------------------------------------------------------
def entity_ids(entities: dict) -> list[str]:
    out: list[str] = []
    for v in (entities or {}).values():
        out.extend([v] if isinstance(v, str) else [x for x in v or [] if isinstance(x, str)])
    return [e for e in out if e]


def first(entities: dict, role: str) -> str | None:
    v = (entities or {}).get(role)
    if isinstance(v, list):
        return v[0] if v else None
    return v or None


def validate_entities(device_type: str, entities: dict) -> dict:
    """Clean and check a role -> entity mapping against the device type. Raises ValueError."""
    t = TYPES.get(device_type)
    if t is None:
        raise ValueError(f"Unknown device type {device_type!r}.")
    out: dict = {}
    for role, v in (entities or {}).items():
        r = ROLES.get(role)
        if r is None:
            raise ValueError(f"Unknown role {role!r}.")
        if role not in t.roles:
            raise ValueError(f"A {t.label.lower()} has no {r.label.lower()}.")
        ids = [v] if isinstance(v, str) else list(v or [])
        ids = [str(x).strip() for x in ids if str(x or "").strip()]
        for e in ids:
            if not e.startswith(r.domain + ".") or " " in e or len(e) > 255:
                raise ValueError(f"{r.label} needs a {r.domain}.… entity, not {e!r}.")
        if not ids:
            continue
        if not r.multiple and len(ids) > 1:
            raise ValueError(f"{r.label}: choose one entity.")
        out[role] = ids if r.multiple else ids[0]
    for need in t.required:
        if not any(out.get(r) for r in need):
            raise ValueError(f"A {t.label.lower()} needs {' or '.join(ROLES[r].label.lower() for r in need)}.")
    return out


async def _ents(session: AsyncSession, ids: list[str]) -> dict[str, lg.Ent]:
    rows = await ha_cache.get_states(session, ids)
    out = {}
    for e in ids:
        r = rows.get(e)
        if r is None or not r.present:
            out[e] = lg.Ent(e, False, None, {}, r.unit if r else None, None)
        else:
            out[e] = lg.Ent(e, True, r.state, r.attributes or {}, r.unit,
                            r.last_reported or r.last_updated or r.last_changed)
    return out


def _parse(v) -> datetime | None:
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v))
    except ValueError:
        return None


# ---- views --------------------------------------------------------------------------------------------------
def device_view(d: SmartDevice, ents: dict[str, lg.Ent], s: SmartSettings, imp: bool, now: datetime,
                admin: bool = False) -> dict:
    t = TYPES.get(d.device_type) or TYPES["battery"]
    cfg = config_for(d)
    en = d.entities or {}
    rt = d.runtime or {}

    def ent(role: str) -> lg.Ent:
        eid = first(en, role)
        return ents.get(eid, lg.MISSING) if eid else lg.MISSING

    primary = ent(t.primary)
    view: dict = {
        "key": d.key, "name": d.name, "room": d.room, "device_type": d.device_type, "type_label": t.label,
        "category": t.category, "icon": cfg.icon or t.icon, "enabled": d.enabled, "order": d.position,
        "manufacturer": d.manufacturer, "model": d.model, "integration": d.integration,
        "entities": en, "floorplan": d.floorplan, "show_floorplan": cfg.show_floorplan, "dashboard": cfg.dashboard,
        "display": cfg.display.model_dump(), "travel_readiness": cfg.travel_readiness,
        "availability": primary.availability if first(en, t.primary) else "missing",
        "last_reported": primary.reported_at, "capabilities": sorted(r for r in en if en.get(r)),
        "missing_entities": [e for e in entity_ids(en) if not ents.get(e, lg.MISSING).found],
        "announce": cfg.announce,
    }
    # Readings. Temperatures are kept in °C and shown in the RV's units.
    if "temperature" in en or "humidity" in en:
        te, he = ent("temperature"), ent("humidity")
        known = rt.get("last_known") or {}
        temp_c = lg.to_c(lg.number(te.state), te.unit) if te.available else None
        hum = lg.number(he.state) if he.available else None
        lk_t, lk_h = known.get("temperature") or {}, known.get("humidity") or {}
        view["climate"] = {
            "unit": "°F" if imp else "°C",
            "temperature": lg.c_to_display(temp_c, imp),
            "humidity": round(hum, 1) if hum is not None else None,
            "temperature_available": te.available if "temperature" in en else None,
            "humidity_available": he.available if "humidity" in en else None,
            "temperature_reported": te.reported_at, "humidity_reported": he.reported_at,
            # The last good reading, shown dimmed and labelled while the sensor is unavailable. Never a fresh value.
            "last_known_temperature": lg.c_to_display(lk_t.get("value"), imp) if temp_c is None and lk_t else None,
            "last_known_temperature_at": lk_t.get("at") if temp_c is None and lk_t else None,
            "last_known_humidity": lk_h.get("value") if hum is None and lk_h else None,
            "last_known_humidity_at": lk_h.get("at") if hum is None and lk_h else None,
            "comfort": lg.comfort(temp_c, hum, cfg.comfort_temp_low, cfg.comfort_temp_high, cfg.comfort_humidity_low,
                                  cfg.comfort_humidity_high) if cfg.show_comfort else None,
            "thresholds": {"temperature_high": lg.c_to_display(cfg.temperature_high, imp),
                           "temperature_low": lg.c_to_display(cfg.temperature_low, imp),
                           "humidity_high": cfg.humidity_high, "humidity_low": cfg.humidity_low},
            "include_in_average": cfg.include_in_average,
            "_temp_c": temp_c,
        }
    if "leak" in en:
        state = lg.leak_state(ent("leak"))
        lr = rt.get("leak") or {}
        active = bool(lr.get("active"))
        since = _parse(lr.get("since")) if active else None
        view["leak"] = {
            "state": state, "label": lg.LEAK_LABEL[state], "active": active,
            # A wet sensor that dropped off keeps the leak until it reports dry again.
            "latched_offline": active and state in ("offline", "unknown"),
            "since": since, "duration_seconds": (now - since).total_seconds() if since else None,
            "last_detected_at": lr.get("last_detected_at"), "ended_at": lr.get("ended_at"),
        }
    if "contact" in en:
        state = lg.contact_state(ent("contact"))
        cr = rt.get("contact") or {}
        since = _parse(cr.get("open_since")) if state == "open" else None
        view["contact"] = {
            "state": state, "label": lg.CONTACT_LABEL[state], "open_since": since,
            "open_seconds": (now - since).total_seconds() if since else None,
            "last_opened_at": cr.get("last_opened_at"), "last_closed_at": cr.get("last_closed_at"),
            "readiness": lg.readiness(state), "left_open_minutes": cfg.left_open_minutes,
            "device_class": ent("contact").attributes.get("device_class"),
        }
    if "battery" in en or "battery_low" in en:
        be, le = ent("battery"), ent("battery_low")
        pct = lg.number(be.state) if be.available else None
        low = lg.binary(le) if "battery_low" in en else None
        status = lg.battery_status(pct, low, "battery_low" in en, s.battery_warning_pct, s.battery_critical_pct)
        ve = ent("battery_voltage")
        vt = lg.number(ve.state) if ve.available else None
        if vt is not None and ve.unit == "mV":
            vt = vt / 1000
        view["battery"] = {
            "percent": pct, "low": low, "status": status, "label": lg.BATTERY_LABEL[status],
            "voltage": round(vt, 3) if vt is not None else None,
            "type": ent("battery_type").state if ent("battery_type").available else None,
            "quantity": (int(q) if (q := lg.number(ent("battery_quantity").state)) is not None and q.is_integer() else q)
            if ent("battery_quantity").available else None,
            "reported_at": be.reported_at or le.reported_at,
        }
    if "firmware" in en:
        fe = ent("firmware")
        a = fe.attributes
        view["firmware"] = {
            "entity_id": first(en, "firmware"), "available": fe.available,
            "installed_version": a.get("installed_version") if fe.available else None,
            "latest_version": a.get("latest_version") if fe.available else None,
            "update_available": (fe.state or "").lower() == "on" if fe.available else None,
            "release_url": a.get("release_url") if fe.available else None,
        }
    ids = en.get("identify") or []
    # A button's state is the time it was last pressed ("unknown" until then); only "unavailable" means unusable.
    view["identify"] = [e for e in (ids if isinstance(ids, list) else [ids])
                        if ents.get(e, lg.MISSING).availability in ("online", "unknown")]
    view["status"] = overall_status(view)
    if admin:
        view["config"] = config_out(cfg, imp)
    return view


def overall_status(v: dict) -> str:
    """One word for colouring: critical, warning, offline, ok."""
    if v.get("leak", {}).get("active"):
        return "critical"
    if v["availability"] in ("missing", "unavailable", "unknown"):
        return "offline"
    if v.get("contact", {}).get("state") == "open":
        return "warning"
    b = v.get("battery", {}).get("status")
    if b in ("critical", "low"):
        return "warning"
    return "ok"


def config_out(cfg: DeviceConfig, imp: bool) -> dict:
    out = cfg.model_dump()
    for k in ("temperature_high", "temperature_low", "comfort_temp_low", "comfort_temp_high"):
        out[k] = lg.c_to_display(out[k], imp)
    out["temperature_unit"] = "°F" if imp else "°C"
    return out


def config_in(values: dict, imp: bool) -> dict:
    out = dict(values)
    for k in ("temperature_high", "temperature_low", "comfort_temp_low", "comfort_temp_high"):
        if out.get(k) is not None:
            out[k] = round(lg.display_to_c(float(out[k]), imp), 2)
    out.pop("temperature_unit", None)
    return out


async def all_devices(session: AsyncSession, include_disabled: bool = True) -> list[SmartDevice]:
    q = select(SmartDevice).order_by(SmartDevice.position, SmartDevice.name)
    if not include_disabled:
        q = q.where(SmartDevice.enabled.is_(True))
    return list((await session.execute(q)).scalars())


async def snapshot(session: AsyncSession, registry, *, admin: bool = False) -> dict:
    s = settings_from(registry)
    imp = imperial(registry)
    now = ha_cache.now()
    devices = await all_devices(session, include_disabled=admin)
    ents = await _ents(session, sorted({e for d in devices for e in entity_ids(d.entities)}))
    views = [device_view(d, ents, s, imp, now, admin) for d in devices]
    climate = [v["climate"] for v in views if v.get("climate") and v["enabled"] and v["climate"]["include_in_average"]]
    avg_t = lg.average([c["_temp_c"] for c in climate])
    avg_h = lg.average([c["humidity"] for c in climate])
    for v in views:
        if v.get("climate"):
            v["climate"].pop("_temp_c", None)
    ready = [v["contact"]["readiness"] for v in views if v.get("contact") and v["travel_readiness"] and v["enabled"]]
    leaks = [v for v in views if v.get("leak") and v["enabled"]]
    conn = await ha.connection_info(session, registry)
    from rvcc.modules.compass.models import CompassFloorplan

    plan = (await session.execute(select(CompassFloorplan.width, CompassFloorplan.height, CompassFloorplan.version)
                                  .where(CompassFloorplan.id == 1))).first()
    return {
        "at": now, "units": "imperial" if imp else "metric", "ha": conn["state"],
        "devices": views,
        "average": {"temperature": lg.c_to_display(avg_t, imp), "humidity": round(avg_h, 1) if avg_h is not None else None,
                    "unit": "°F" if imp else "°C", "count": len(climate),
                    "used": sum(1 for c in climate if c["temperature"] is not None or c["humidity"] is not None)}
        if s.show_average else None,
        "readiness": {"status": lg.overall_readiness(ready), "count": len(ready)},
        "leaks": {"count": len(leaks), "active": [v["key"] for v in leaks if v["leak"]["active"]],
                  "offline": [v["key"] for v in leaks if v["leak"]["state"] in ("offline", "unknown")]},
        "battery_thresholds": {"warning": s.battery_warning_pct, "critical": s.battery_critical_pct},
        "floorplan": {"width": plan[0], "height": plan[1], "version": plan[2]} if plan else None,
    }


# ---- live processing ----------------------------------------------------------------------------------------
_sample_last: dict[tuple[uuid.UUID, str], tuple[datetime, float]] = {}


async def _broadcast() -> None:
    try:
        await hub.broadcast(Event(id=uuid.uuid4(), type="telemetry.updated", payload={"module": MODULE},
                                  created_at=ha_cache.now()))
    except Exception:  # noqa: BLE001
        log.debug("broadcast failed", exc_info=True)


async def process(session: AsyncSession, registry, only: set[str] | None = None, now: datetime | None = None) -> int:
    """Look at the devices that use the changed entities: transitions, events, runtime state, samples.

    Writes only what changed. Returns the number of devices whose runtime changed."""
    now = now or ha_cache.now()
    devices = [d for d in await all_devices(session, include_disabled=False)
               if only is None or set(entity_ids(d.entities)) & only]
    if not devices:
        return 0
    ents = await _ents(session, sorted({e for d in devices for e in entity_ids(d.entities)}))
    changed = 0
    for d in devices:
        en = d.entities or {}
        rt = dict(d.runtime or {})
        before = dict(rt)
        if first(en, "leak"):
            e = ents.get(first(en, "leak"), lg.MISSING)
            new, event = lg.leak_transition(rt.get("leak") or {}, lg.leak_state(e), e.reported_at or now)
            rt["leak"] = new
            if event == "started":
                session.add(SmartEvent(device_id=d.id, kind="leak", started_at=e.reported_at or now))
            elif event == "ended":
                await _end_event(session, d.id, "leak", e.reported_at or now, "Confirmed dry")
        if first(en, "contact"):
            e = ents.get(first(en, "contact"), lg.MISSING)
            new, event = lg.contact_transition(rt.get("contact") or {}, lg.contact_state(e), e.reported_at or now)
            rt["contact"] = new
            if event == "opened":
                session.add(SmartEvent(device_id=d.id, kind="open", started_at=e.reported_at or now))
            elif event == "closed":
                await _end_event(session, d.id, "open", e.reported_at or now, "Closed")
        known = dict(rt.get("last_known") or {})
        for role in ("temperature", "humidity"):
            eid = first(en, role)
            if not eid:
                continue
            e = ents.get(eid, lg.MISSING)
            v = lg.number(e.state) if e.available else None
            if v is None:
                continue
            if role == "temperature":
                v = lg.to_c(v, e.unit)
            v = round(v, 2)
            at = e.reported_at or now
            if (known.get(role) or {}).get("value") != v:
                known[role] = {"value": v, "at": at.isoformat()}
            last = _sample_last.get((d.id, role))
            if last is None:
                row = (await session.execute(select(SmartSample.at, SmartSample.value).where(
                    SmartSample.device_id == d.id, SmartSample.metric == role).order_by(SmartSample.at.desc()).limit(1))).first()
                last = (row[0], row[1]) if row else None
            if lg.should_sample(last, v, at):
                await session.execute(insert(SmartSample).values(device_id=d.id, metric=role, at=at, value=v)
                                      .on_conflict_do_nothing())
                _sample_last[(d.id, role)] = (at, v)
        if known:
            rt["last_known"] = known
        if rt != before:
            d.runtime = rt
            changed += 1
    await session.commit()
    return changed


async def _end_event(session: AsyncSession, device_id: uuid.UUID, kind: str, at: datetime, note: str) -> None:
    ev = (await session.execute(select(SmartEvent).where(SmartEvent.device_id == device_id, SmartEvent.kind == kind,
                                                         SmartEvent.ended_at.is_(None))
                                .order_by(SmartEvent.started_at.desc()).limit(1))).scalar_one_or_none()
    if ev is not None:
        ev.ended_at, ev.note = max(at, ev.started_at), note


_watched_ids: dict = {"ids": [], "at": 0.0}


def _watched(registry) -> list[str]:
    """Primary entities (leak, contact, temperature, humidity) for the fast watch while the WebSocket is down."""
    return list(_watched_ids["ids"])


async def _refresh_watch_list(session: AsyncSession) -> None:
    devices = await all_devices(session, include_disabled=False)
    _watched_ids["ids"] = sorted({e for d in devices for r in ("leak", "contact", "temperature", "humidity")
                                  if (e := first(d.entities, r))})
    _watched_ids["at"] = time.monotonic()


async def _on_ha_update(session: AsyncSession, changed: set[str], registry) -> None:
    if time.monotonic() - _watched_ids["at"] > 300:
        await _refresh_watch_list(session)
    ours = await process(session, registry, changed or None) if changed else 0
    rows = await all_devices(session, include_disabled=False)
    mine = {e for d in rows for e in entity_ids(d.entities)}
    if not changed or changed & mine or ours:
        await _broadcast()


ha_cache.watch(MODULE, _watched)
ha_cache.on_update(MODULE, _on_ha_update)


# ---- alerts -------------------------------------------------------------------------------------------------
def alert_key(kind: str, key: str) -> str:
    return f"smart:{kind}:{key}"


_threshold_since: dict[str, datetime] = {}


async def alert_conditions(session: AsyncSession, registry) -> list[AlertCondition]:
    snap = await snapshot(session, registry, admin=True)
    if registry is not None and not registry.is_enabled(HA):
        return []
    now = ha_cache.now()
    out: list[AlertCondition] = []
    seen_thresholds: set[str] = set()
    for v in snap["devices"]:
        cfg = v["config"]
        if not v["enabled"] or not cfg["alerts"]:
            continue
        name, room = v["name"], v["room"]
        where = f" ({room})" if room and room.lower() not in name.lower() else ""
        if v.get("leak"):
            lk = v["leak"]
            if lk["active"]:
                detail = f"Water detected at {name}{where}."
                if lk["latched_offline"]:
                    detail += " The sensor is offline now; the warning stays until it reports dry."
                out.append(AlertCondition(alert_key("leak", v["key"]), "critical", f"Water leak: {name}", detail,
                                          MODULE, first(v["entities"], "leak")))
            elif lk["state"] in ("offline", "unknown") and cfg["offline_alert"]:
                out.append(AlertCondition(alert_key("offline", v["key"]), "warning", f"Leak sensor offline: {name}",
                                          "Unable to verify this spot is dry until the sensor reports again.",
                                          MODULE, first(v["entities"], "leak")))
        if v.get("contact"):
            c = v["contact"]
            lim = cfg["left_open_minutes"]
            if c["state"] == "open" and lim is not None and c["open_seconds"] is not None and c["open_seconds"] >= lim * 60:
                mins = int(c["open_seconds"] // 60)
                out.append(AlertCondition(alert_key("open", v["key"]), "warning", f"{name} is open",
                                          f"Open for {mins} min{'' if mins == 1 else 's'}.", MODULE,
                                          first(v["entities"], "contact")))
            elif c["state"] in ("offline", "unknown") and cfg["offline_alert"]:
                out.append(AlertCondition(alert_key("offline", v["key"]), "warning", f"Sensor offline: {name}",
                                          "Unable to verify whether it is closed.", MODULE, first(v["entities"], "contact")))
        if v.get("battery") and cfg["battery_alerts"]:
            b = v["battery"]
            if b["status"] in ("low", "critical", "warning"):
                pct = f"{b['percent']:.0f}%" if b["percent"] is not None else "low"
                sev = "info" if b["status"] == "warning" else "warning"
                out.append(AlertCondition(alert_key("battery", v["key"]), sev, f"Battery {pct}: {name}",
                                          ("Home Assistant reports a low battery. " if b["low"] else "")
                                          + (f"{b['type']}." if b["type"] else "Replace the battery soon."),
                                          MODULE, first(v["entities"], "battery") or first(v["entities"], "battery_low")))
        cl = v.get("climate")
        if cl:
            temp_c = lg.display_to_c(cl["temperature"], snap["units"] == "imperial")
            raw_cfg = config_in(cfg, snap["units"] == "imperial")
            for metric, direction, value, limit in lg.threshold_hits(temp_c, cl["humidity"], raw_cfg):
                k = alert_key(f"{metric}_{direction}", v["key"])
                seen_thresholds.add(k)
                since = _threshold_since.setdefault(k, now)
                if now - since < timedelta(minutes=cfg["threshold_minutes"]):
                    continue
                if metric == "temperature":
                    shown, lim = cl["temperature"], lg.c_to_display(limit, snap["units"] == "imperial")
                    text = f"{shown:.1f}{cl['unit']} is {direction} {lim:.1f}{cl['unit']}"
                else:
                    text = f"{value:.1f}% RH is {direction} {limit:.0f}%"
                out.append(AlertCondition(k, "warning", f"{name}: {'too ' + ('warm' if direction == 'above' else 'cold') if metric == 'temperature' else ('humid' if direction == 'above' else 'dry')}",
                                          text, MODULE, first(v["entities"], metric)))
    for k in list(_threshold_since):
        if k not in seen_thresholds:
            _threshold_since.pop(k, None)
    return out


# ---- spoken announcements -----------------------------------------------------------------------------------
async def _device_for_alert(session: AsyncSession, key: str) -> tuple[str, SmartDevice] | None:
    parts = key.split(":", 2)
    if len(parts) != 3 or parts[0] != "smart":
        return None
    d = (await session.execute(select(SmartDevice).where(SmartDevice.key == parts[2]))).scalar_one_or_none()
    return (parts[1], d) if d is not None else None


async def _spoken_text(session: AsyncSession, kind: str, d: SmartDevice, alert) -> str:
    row = await session.get(ModuleState, MODULE)
    s = SmartSettings.model_validate((row.settings if row else None) or {})
    cfg = config_for(d)
    location = cfg.spoken_location or f"at the {d.name}"
    values = {"name": d.name, "room": d.room, "location": location, "title": alert.title, "detail": alert.detail}
    if kind == "open":
        values["minutes"] = str(int(cfg.left_open_minutes or 0))
    if cfg.announce_message:
        return lg.render(cfg.announce_message, values)
    if kind == "leak":
        return lg.render(s.leak_message, values)
    if kind == "open":
        return lg.render(s.open_message, values)
    if kind == "offline":
        return lg.render(s.offline_message, values)
    return f"{alert.title}. {alert.detail}"


async def _authored(session: AsyncSession, kind: str, d: SmartDevice) -> bool:
    """Whether a person wrote what this device says (its own message, or a changed standard message)."""
    if config_for(d).announce_message:
        return True
    row = await session.get(ModuleState, MODULE)
    field = {"leak": "leak_message", "open": "open_message", "offline": "offline_message"}.get(kind)
    return bool(field and row and (row.settings or {}).get(field) not in (None, SmartSettings.model_fields[field].default))


async def announcement_override(session: AsyncSession, alert):
    """How a smart-device alert is spoken: by default only leaks (through the destinations' filters), always
    with the device's own message on its speakers (on), or never (off)."""
    from rvcc.modules.announcements import Override

    found = await _device_for_alert(session, alert.key or "")
    if found is None:
        return None
    kind, d = found
    cfg = config_for(d)
    if cfg.announce == "off":
        return Override("skip")
    if cfg.announce == "on":
        return Override("custom", text=await _spoken_text(session, kind, d, alert),
                        destinations=cfg.announce_destinations or None, authored=await _authored(session, kind, d))
    if kind == "leak":  # default: only a leak is spoken (the destinations decide), with the device's wording
        return Override("text", text=await _spoken_text(session, kind, d, alert))
    # Lukas, 2026-12-19: doors, hatches, offline sensors and batteries are not announced by themselves. To hear
    # about them, set the device to "Always" or make a custom alert rule with "Say it on the speakers".
    return Override("skip")


async def repeat_announcements(session: AsyncSession, registry, now: datetime) -> int:
    """Repeat a device's announcement every N minutes while its alert is active and nobody acknowledged it."""
    if registry is None or not registry.is_enabled("announcements"):
        return 0
    from rvcc.modules import announcements as ann
    from rvcc.modules.control_center.models import Alert

    alerts = (await session.execute(select(Alert).where(Alert.cleared_at.is_(None), Alert.acknowledged_at.is_(None),
                                                        Alert.key.like("smart:%")))).scalars().all()
    n = 0
    for a in alerts:
        found = await _device_for_alert(session, a.key)
        if found is None:
            continue
        kind, d = found
        cfg = config_for(d)
        if cfg.announce != "on" or not cfg.announce_repeat_minutes:
            continue
        rt = dict(d.runtime or {})
        rep = rt.get("repeat") or {}
        if rep.get("alert_id") != str(a.id):
            rep = {"alert_id": str(a.id), "count": 0, "last_at": a.raised_at.isoformat()}
        last = _parse(rep.get("last_at")) or a.raised_at
        if rep["count"] >= cfg.announce_max_repeats or now - last < timedelta(minutes=cfg.announce_repeat_minutes):
            if rt.get("repeat") != rep:
                rt["repeat"] = rep
                d.runtime = rt
            continue
        text = await _spoken_text(session, kind, d, a)
        await ann.queue_text(session, text, cfg.announce_destinations or None, kind="repeat", alert=a, now=now,
                             authored=await _authored(session, kind, d))
        rep.update(count=rep["count"] + 1, last_at=now.isoformat())
        rt["repeat"] = rep
        d.runtime = rt
        n += 1
    await session.commit()
    return n


def _register_override() -> None:
    try:
        from rvcc.modules.announcements import register_override

        register_override(announcement_override)
    except Exception:  # noqa: BLE001
        log.exception("could not register the announcement override")


_register_override()


# ---- background job -----------------------------------------------------------------------------------------
_import_tried: set[uuid.UUID] = set()
_pruned = {"at": 0.0}


async def import_history(session: AsyncSession, registry, d: SmartDevice, days: int) -> int:
    """Copy Home Assistant's recorded temperature/humidity for a newly added sensor (real readings only)."""
    ids = {r: first(d.entities, r) for r in ("temperature", "humidity") if first(d.entities, r)}
    if not ids or days <= 0:
        return 0
    start = ha_cache.now() - timedelta(days=days)
    try:
        series = await ha.history_points(session, registry, list(ids.values()), start)
    except (ha.NotSetUp, AdapterError) as exc:
        log.info("history import for %s skipped: %s", d.key, exc)
        return 0
    units = {r.entity_id: r.unit for r in (await ha_cache.get_states(session, list(ids.values()))).values()}
    n = 0
    for role, eid in ids.items():
        last: tuple[datetime, float] | None = None
        for at, state in series.get(eid, []):
            v = lg.number(state)
            if v is None:
                continue
            if role == "temperature":
                v = lg.to_c(v, units.get(eid))
            v = round(v, 2)
            if not lg.should_sample(last, v, at):
                continue
            await session.execute(insert(SmartSample).values(device_id=d.id, metric=role, at=at, value=v)
                                  .on_conflict_do_nothing())
            last = (at, v)
            n += 1
    await session.commit()
    return n


async def job(ctx: JobContext) -> None:
    """Every minute: catch any change the live hook missed, repeat announcements, prune old samples hourly,
    and import Home Assistant history once for newly added climate sensors."""
    async with database.session() as session:
        reg = ctx.registry
        if reg is not None and not reg.is_enabled(HA):
            return
        await _refresh_watch_list(session)
        if await process(session, reg):
            await _broadcast()
        await repeat_announcements(session, reg, ha_cache.now())
        s = settings_from(reg)
        for d in await all_devices(session, include_disabled=False):
            if d.id in _import_tried or not (first(d.entities, "temperature") or first(d.entities, "humidity")):
                continue
            _import_tried.add(d.id)
            has = await session.scalar(select(func.count()).select_from(SmartSample).where(SmartSample.device_id == d.id))
            if (has or 0) <= 2:
                await import_history(session, reg, d, s.history_import_days)
        if time.monotonic() - _pruned["at"] > 3600:
            _pruned["at"] = time.monotonic()
            await session.execute(delete(SmartSample).where(SmartSample.at < ha_cache.now() - timedelta(days=s.keep_days)))
            await session.commit()


# ---- API ----------------------------------------------------------------------------------------------------
router = APIRouter(prefix="/api/smart-devices", tags=["smart_devices"])
Admin = Depends(require_role(Role.admin))


def _bad(code: str, message: str, status: int = 422) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})


async def _get(db: AsyncSession, key: str) -> SmartDevice:
    d = (await db.execute(select(SmartDevice).where(SmartDevice.key == key))).scalar_one_or_none()
    if d is None:
        raise _bad("not_found", f"No smart device {key!r}.", 404)
    return d


@router.get("/types")
async def types(_: User = Depends(current_user)) -> dict:
    return {"types": [t.public() for t in TYPES.values()],
            "roles": [{"key": r.key, "label": r.label, "domain": r.domain, "multiple": r.multiple} for r in ROLES.values()],
            "icons": list(ICONS), "contact_types": list(CONTACT_TYPES)}


@router.get("/current")
async def current(request: Request, include_disabled: bool = False, user: User = Depends(current_user),
                  db: AsyncSession = Depends(get_db)) -> dict:
    """Every device with its readings, battery and status, the interior average, leaks and travel readiness."""
    admin = include_disabled and user.role == Role.admin
    snap = await snapshot(db, request.app.state.registry, admin=admin)
    if not admin:
        snap["devices"] = [v for v in snap["devices"] if v["enabled"]]
    return snap


class DeviceIn(BaseModel):
    key: str | None = Field(None, min_length=1, max_length=40, pattern=KEY)
    name: str = Field(min_length=1, max_length=60)
    room: str = Field("", max_length=40)
    device_type: str
    enabled: bool = True
    order: int | None = Field(None, ge=0, le=100000)
    manufacturer: str = Field("", max_length=40)
    model: str = Field("", max_length=60)
    integration: str = Field("", max_length=40)
    ha_device_id: str | None = Field(None, max_length=64)
    entities: dict[str, str | list[str]] = Field(default_factory=dict)
    config: dict = Field(default_factory=dict)
    floorplan: dict | None = None

    @field_validator("name", "room", "manufacturer", "model", "integration")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()


class DevicePatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=60)
    room: str | None = Field(None, max_length=40)
    device_type: str | None = None
    enabled: bool | None = None
    order: int | None = Field(None, ge=0, le=100000)
    manufacturer: str | None = Field(None, max_length=40)
    model: str | None = Field(None, max_length=60)
    integration: str | None = Field(None, max_length=40)
    entities: dict[str, str | list[str]] | None = None
    config: dict | None = None
    floorplan: dict | None = None
    clear_floorplan: bool = False


class Position(BaseModel):
    x: float = Field(ge=0, le=100, title="Across the floor plan image (%)")
    y: float = Field(ge=0, le=100, title="Down the floor plan image (%)")


def _floorplan(v: dict | None) -> dict | None:
    if v is None:
        return None
    p = Position.model_validate(v)
    return {"x": round(p.x, 2), "y": round(p.y, 2)}


def _config(device_type: str, values: dict, imp: bool) -> dict:
    try:
        cfg = DeviceConfig.model_validate({**(TYPES[device_type].defaults), **config_in(values, imp)})
    except ValueError as exc:
        raise _bad("invalid", _vmsg(exc)) from exc
    return cfg.model_dump()


def _vmsg(exc: ValueError) -> str:
    errors = getattr(exc, "errors", None)
    if callable(errors) and errors():
        e = errors()[0]
        loc = ".".join(str(x) for x in e.get("loc", ()))
        return (f"{loc}: " if loc else "") + str(e.get("msg", exc)).removeprefix("Value error, ")[:300]
    return str(exc)[:300]


async def _unique_entities(db: AsyncSession, entities: dict, skip: uuid.UUID | None) -> None:
    """A leak, contact, temperature or humidity entity belongs to one device (battery and firmware may repeat)."""
    mine = {first(entities, r) for r in ("leak", "contact", "temperature", "humidity")} - {None}
    for d in await all_devices(db):
        if d.id == skip:
            continue
        other = {first(d.entities, r) for r in ("leak", "contact", "temperature", "humidity")} - {None}
        dup = mine & other
        if dup:
            raise _bad("duplicate", f"{', '.join(sorted(dup))} is already the device {d.name}.", 409)


def _new_key(existing: set[str], name: str) -> str:
    base = "".join(ch if ch.isalnum() else "_" for ch in name.lower()).strip("_")[:34] or "device"
    while "__" in base:
        base = base.replace("__", "_")
    key, n = base, 2
    while key in existing:
        key, n = f"{base[:34]}_{n}", n + 1
    return key


@router.post("/devices", status_code=201)
async def add_device(body: DeviceIn, request: Request, user: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    """Add a device from Home Assistant entities. Takes effect at once (no restart, no rebuild)."""
    reg = request.app.state.registry
    if body.device_type not in TYPES:
        raise _bad("invalid", f"Unknown device type {body.device_type!r}.")
    try:
        entities = validate_entities(body.device_type, body.entities)
    except ValueError as exc:
        raise _bad("invalid", str(exc)) from exc
    await _unique_entities(db, entities, None)
    existing = {d.key for d in await all_devices(db)}
    key = body.key or _new_key(existing, body.name)
    if key in existing:
        raise _bad("duplicate_key", f"The short id {key!r} is taken.", 409)
    order = body.order if body.order is not None else (max([0, *[d.position for d in await all_devices(db)]]) + 10)
    d = SmartDevice(id=uuid.uuid4(), key=key, name=body.name, room=body.room, device_type=body.device_type,
                    enabled=body.enabled, position=order, manufacturer=body.manufacturer, model=body.model,
                    integration=body.integration, ha_device_id=body.ha_device_id, entities=entities,
                    config=_config(body.device_type, body.config, imperial(reg)), floorplan=_floorplan(body.floorplan),
                    runtime={})
    db.add(d)
    audit.record(db, "smart_devices.added", actor_id=user.id, target=key, detail={"type": body.device_type,
                                                                                    "entities": entity_ids(entities)})
    await db.commit()
    await _refresh_watch_list(db)
    await process(db, reg, set(entity_ids(entities)))
    await _broadcast()
    return {"key": key}


@router.get("/devices/{key}")
async def get_device(key: str, request: Request, _: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    reg = request.app.state.registry
    d = await _get(db, key)
    ents = await _ents(db, entity_ids(d.entities))
    return device_view(d, ents, settings_from(reg), imperial(reg), ha_cache.now(), admin=True) | {
        "ha_device_id": d.ha_device_id}


@router.patch("/devices/{key}")
async def edit_device(key: str, body: DevicePatch, request: Request, user: User = Admin,
                      db: AsyncSession = Depends(get_db)) -> dict:
    """Change a device: name, room, type, entity associations, options, display, floor plan position."""
    reg = request.app.state.registry
    d = await _get(db, key)
    ch = body.model_dump(exclude_unset=True)
    dtype = ch.get("device_type") or d.device_type
    if dtype not in TYPES:
        raise _bad("invalid", f"Unknown device type {dtype!r}.")
    entities = ch["entities"] if "entities" in ch else d.entities
    try:
        entities = validate_entities(dtype, entities)
    except ValueError as exc:
        raise _bad("invalid", str(exc)) from exc
    await _unique_entities(db, entities, d.id)
    imp = imperial(reg)
    if "config" in ch or "device_type" in ch:
        merged = {**config_out(config_for(d), imp), **(ch.get("config") or {})}
        d.config = _config(dtype, merged, imp)
    for f in ("name", "room", "enabled", "manufacturer", "model", "integration"):
        if f in ch and ch[f] is not None:
            setattr(d, f, ch[f].strip() if isinstance(ch[f], str) else ch[f])
    if ch.get("order") is not None:
        d.position = ch["order"]
    if "floorplan" in ch and ch["floorplan"] is not None:
        d.floorplan = _floorplan(ch["floorplan"])
    if body.clear_floorplan:
        d.floorplan = None
    if entities != d.entities:
        d.runtime = {}  # different sensors: start their transitions afresh
        _import_tried.discard(d.id)
    d.device_type, d.entities = dtype, entities
    audit.record(db, "smart_devices.changed", actor_id=user.id, target=key, detail={"fields": sorted(ch)})
    await db.commit()
    await _refresh_watch_list(db)
    await process(db, reg, set(entity_ids(entities)))
    await _broadcast()
    return {"key": key}


@router.delete("/devices/{key}")
async def remove_device(key: str, user: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    """Remove a device from RV Central (its placement, events and history too). Home Assistant is not touched."""
    d = await _get(db, key)
    audit.record(db, "smart_devices.removed", actor_id=user.id, target=key)
    await db.delete(d)
    await db.commit()
    await _refresh_watch_list(db)
    await _broadcast()
    return {"removed": key}


class Positions(BaseModel):
    positions: dict[str, Position | None]


@router.put("/positions")
async def set_positions(body: Positions, user: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    """Place, move or remove (null) device markers on the floor plan. Positions are % of the floor plan image."""
    devices = {d.key: d for d in await all_devices(db)}
    unknown = sorted(set(body.positions) - set(devices))
    if unknown:
        raise _bad("not_found", f"No smart device {', '.join(unknown)}.", 404)
    for k, p in body.positions.items():
        devices[k].floorplan = {"x": round(p.x, 2), "y": round(p.y, 2)} if p else None
    audit.record(db, "smart_devices.positions", actor_id=user.id, detail={"devices": sorted(body.positions)})
    await db.commit()
    await _broadcast()
    return {"positions": {k: devices[k].floorplan for k in body.positions}}


RANGES = {"1h": timedelta(hours=1), "6h": timedelta(hours=6), "24h": timedelta(hours=24), "7d": timedelta(days=7),
          "30d": timedelta(days=30)}


@router.get("/devices/{key}/history")
async def history(key: str, request: Request, range: Literal["1h", "6h", "24h", "7d", "30d"] = "24h",
                  _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Recorded temperature and humidity (as reported; nothing filled in), with min, max and average."""
    reg = request.app.state.registry
    imp = imperial(reg)
    d = await _get(db, key)
    end = ha_cache.now()
    start = end - RANGES[range]
    out: dict = {}
    for metric in ("temperature", "humidity"):
        if not first(d.entities, metric):
            continue
        rows = (await db.execute(select(SmartSample.at, SmartSample.value).where(
            SmartSample.device_id == d.id, SmartSample.metric == metric, SmartSample.at >= start)
            .order_by(SmartSample.at))).all()
        # The reading in force at the start of the range, so the line does not begin with a gap.
        before = (await db.execute(select(SmartSample.at, SmartSample.value).where(
            SmartSample.device_id == d.id, SmartSample.metric == metric, SmartSample.at < start)
            .order_by(SmartSample.at.desc()).limit(1))).first()
        conv = (lambda v: lg.c_to_display(v, imp)) if metric == "temperature" else (lambda v: round(v, 1))
        pts = [[at.isoformat(), conv(v)] for at, v in rows]
        st = lg.stats([conv(v) for _, v in rows])
        out[metric] = {"unit": ("°F" if imp else "°C") if metric == "temperature" else "%", "points": pts,
                       "previous": [before[0].isoformat(), conv(before[1])] if before else None,
                       **{k: (round(v, 1) if isinstance(v, float) else v) for k, v in st.items()}}
    first_at = await db.scalar(select(func.min(SmartSample.at)).where(SmartSample.device_id == d.id))
    return {"range": range, "start": start, "end": end, "series": out, "recorded_since": first_at}


@router.get("/devices/{key}/events")
async def events(key: str, limit: int = Query(50, ge=1, le=500), _: User = Depends(current_user),
                 db: AsyncSession = Depends(get_db)) -> dict:
    """Leak and open/close history, newest first."""
    d = await _get(db, key)
    rows = (await db.execute(select(SmartEvent).where(SmartEvent.device_id == d.id)
                             .order_by(SmartEvent.started_at.desc()).limit(limit))).scalars().all()
    now = ha_cache.now()
    return {"events": [{"id": e.id, "kind": e.kind, "started_at": e.started_at, "ended_at": e.ended_at,
                        "duration_seconds": ((e.ended_at or now) - e.started_at).total_seconds(), "ongoing": e.ended_at is None,
                        "note": e.note} for e in rows]}


@router.post("/devices/{key}/identify")
async def identify(key: str, request: Request, user: User = Depends(require_role(Role.member)),
                   db: AsyncSession = Depends(get_db)) -> dict:
    """Make the device blink or beep (button.press on its identify entities). Nothing else is changed."""
    reg = request.app.state.registry
    d = await _get(db, key)
    ids = d.entities.get("identify") or []
    ids = ids if isinstance(ids, list) else [ids]
    if not ids:
        raise _bad("no_identify", f"{d.name} has no identify button.", 409)
    pressed, errors = [], []
    for eid in ids:
        try:
            await ha.call_service(db, reg, "button", "press", {"entity_id": eid})
            pressed.append(eid)
        except (ha.NotAllowed, ha.NotSetUp, AdapterError) as exc:
            errors.append(f"{eid}: {str(exc)[:160]}")
    audit.record(db, "smart_devices.identify", actor_id=user.id, target=key, detail={"pressed": pressed})
    await db.commit()
    if not pressed:
        raise _bad("homeassistant_error", "; ".join(errors), 502)
    return {"pressed": pressed, "errors": errors}


@router.get("/devices/{key}/diagnostics")
async def diagnostics(key: str, _: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    """Every associated entity exactly as Home Assistant reports it (states and attributes)."""
    d = await _get(db, key)
    ids = entity_ids(d.entities)
    rows = await ha_cache.get_states(db, ids)
    role_of = {e: r for r, v in (d.entities or {}).items() for e in ([v] if isinstance(v, str) else v)}
    return {"key": key, "runtime": d.runtime, "ha_device_id": d.ha_device_id, "entities": [
        {"role": role_of.get(e), "entity_id": e, "found": e in rows and rows[e].present,
         "state": rows[e].state if e in rows else None, "unit": rows[e].unit if e in rows else None,
         "device_class": rows[e].device_class if e in rows else None,
         "attributes": rows[e].attributes if e in rows else None,
         "last_changed": rows[e].last_changed if e in rows else None,
         "last_reported": rows[e].last_reported if e in rows else None,
         "fetched_at": rows[e].fetched_at if e in rows else None} for e in ids],
        "note": "last_reported is when Home Assistant last received a report, not necessarily the last radio contact."}


@router.get("/discover")
async def discover(request: Request, q: str = "", device_type: str = "", capability: str = "", include_all: bool = False,
                   _: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    """Home Assistant devices that could be added, with their entities grouped by role. Adds nothing."""
    reg = request.app.state.registry
    rows = (await db.execute(select(HAEntity).where(HAEntity.present.is_(True)))).scalars().all()
    registries, note = await discovery.registries(db, reg)
    devices = await all_devices(db)
    added = {e: d.key for d in devices for e in entity_ids(d.entities)}
    cands = discovery.group(rows, registries, discovery.entities_used_elsewhere(reg), added)
    shown = [c for c in cands if (include_all or not c["excluded"]) and discovery.matches(c, q, device_type, capability)]
    return {"candidates": shown[:300], "total": len(shown), "hidden": sum(1 for c in cands if c["excluded"]) if not include_all else 0,
            "source": "registry" if registries is not None else "entity_id", "note": note}


@router.get("/entities")
async def entities(request: Request, role: str, q: str = "", _: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    """Entities that fit one role (for overriding an association by hand). Matching device class first."""
    r = ROLES.get(role)
    if r is None:
        raise _bad("invalid", f"Unknown role {role!r}.")
    query = select(HAEntity).where(HAEntity.present.is_(True), HAEntity.domain == r.domain)
    for w in q.lower().split():
        like = f"%{w}%"
        query = query.where(func.lower(HAEntity.entity_id).like(like) | func.lower(HAEntity.friendly_name).like(like))
    rows = (await db.execute(query.order_by(HAEntity.entity_id).limit(400))).scalars().all()
    from .kinds import classify

    items = [{"entity_id": x.entity_id, "name": x.friendly_name, "state": x.state, "unit": x.unit,
              "device_class": x.device_class, "fits": classify(x.entity_id, x.device_class, x.unit) == role} for x in rows]
    items.sort(key=lambda i: (not i["fits"], i["entity_id"]))
    return {"entities": items[:200]}


@router.get("/batteries")
async def batteries(request: Request, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Every battery-powered device RV Central knows: smart devices and the propane tank sensors."""
    reg = request.app.state.registry
    snap = await snapshot(db, reg)
    rank = {"low": 0, "critical": 0, "warning": 1, "unknown": 2, "normal": 3}
    items = []
    for v in snap["devices"]:
        if not v.get("battery") or not v["enabled"]:
            continue
        b = v["battery"]
        items.append({"source": MODULE, "key": v["key"], "name": v["name"], "room": v["room"],
                      "device_type": v["device_type"], "type_label": v["type_label"], **{f"battery_{k}": x for k, x in b.items()},
                      "firmware": v.get("firmware"), "availability": v["availability"], "last_reported": v["last_reported"],
                      "manufacturer": v["manufacturer"], "model": v["model"]})
    if reg.is_enabled("propane"):
        s = settings_from(reg)
        for t in reg.settings_for("propane").get("tanks") or []:
            eid = t.get("battery_entity") if isinstance(t, dict) else None
            if not eid:
                continue
            e = (await _ents(db, [eid]))[eid]
            pct = lg.number(e.state) if e.available else None
            status = lg.battery_status(pct, None, False, s.battery_warning_pct, s.battery_critical_pct)
            items.append({"source": "propane", "key": f"propane:{t.get('key')}", "name": f"{t.get('name') or 'Propane'} sensor",
                          "room": "Propane", "device_type": "propane", "type_label": "Propane tank sensor",
                          "battery_percent": pct, "battery_low": None, "battery_status": status,
                          "battery_label": lg.BATTERY_LABEL[status], "battery_voltage": None, "battery_type": None,
                          "battery_quantity": None, "battery_reported_at": e.reported_at, "firmware": None,
                          "availability": e.availability, "last_reported": e.reported_at, "manufacturer": "Mopeka",
                          "model": ""})
    items.sort(key=lambda i: (rank.get(i["battery_status"], 2), i["battery_percent"] if i["battery_percent"] is not None else 999,
                              i["name"]))
    return {"items": items, "thresholds": snap["battery_thresholds"],
            "note": "Last report is when Home Assistant last received a report; battery sensors may report rarely."}


@router.get("/readiness")
async def travel_readiness(request: Request, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Doors, windows and hatches for travel: closed = confirmed, open = warning, offline/unknown = cannot verify."""
    snap = await snapshot(db, request.app.state.registry)
    items = [{"key": v["key"], "name": v["name"], "room": v["room"], "state": v["contact"]["state"],
              "label": v["contact"]["label"], "readiness": v["contact"]["readiness"],
              "open_since": v["contact"]["open_since"]}
             for v in snap["devices"] if v.get("contact") and v["travel_readiness"] and v["enabled"]]
    return {"status": snap["readiness"]["status"], "items": items}


manifest = ModuleManifest(
    id=MODULE, name="Smart devices", version="0.27.0",
    description="Temperature and humidity, water leak, door/window/hatch and battery sensors of any brand through "
                "Home Assistant (Matter, Thread, Zigbee...). Add devices in the app; leak alerts, travel readiness, "
                "battery health, history and floor plan markers. Only command: Identify.",
    depends_on=("control_center", HA), settings_model=SmartSettings,
    nav=[NavEntry(id="smart_devices.sensors", label="Sensors", path="/sensors", icon="thermometer"),
         NavEntry(id="smart_devices.health", label="Device health", path="/device-health", icon="battery")],
    cards=[CardSpec(id="smart_devices.climate", title="Climate", default_order=6),
           CardSpec(id="smart_devices.safety", title="Leaks & hatches", default_order=4)],
    router=router, alert_conditions=alert_conditions,
    jobs=[JobSpec(name="process", interval_seconds=60, run=job)],
)
