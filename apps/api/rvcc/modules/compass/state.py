"""Pure logic: cached Home Assistant states -> Compass device views, tank levels and gateway health.

Rules that hold everywhere here:
- An unavailable, unknown or missing value is reported as such. It never becomes 0 or "off".
- Tank sensors are stepped (empty, 1/3, 2/3, full); labels say "about" and never imply precision.
- The integration's health entities decide the connection status. A value is never called stale
  just because its last_changed is old (an unchanged reading is still current).
- The relay "DTC" attributes are kept raw and marked unverified (they may be measurements, not
  fault codes). Nothing here raises an alert from them.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from rvcc.modules.homeassistant.cache import UNAVAILABLE, to_number

from .kinds import GATEWAY, HEALTH_ATTRIBUTES, KINDS

DTC_ATTRIBUTES = ("dtc_code", "dtc_name", "dtc_fault")


@dataclass
class Cached:
    """What the compass module needs from one ha_entities row."""

    found: bool
    state: str | None
    attributes: dict[str, Any]
    unit: str | None
    last_changed: datetime | None
    reported_at: datetime | None

    @property
    def available(self) -> bool:
        return self.found and (self.state or "").strip().lower() not in UNAVAILABLE


MISSING = Cached(False, None, {}, None, None, None)


def on_off(c: Cached) -> bool | None:
    if not c.available:
        return None
    s = (c.state or "").lower()
    return True if s == "on" else False if s == "off" else None


def brightness_pct(c: Cached) -> int | None:
    """Home Assistant brightness 0-255 -> 0-100 %, like Math.round(b / 255 * 100). None when absent."""
    b = to_number(str(c.attributes.get("brightness"))) if c.attributes.get("brightness") is not None else None
    if b is None:
        return None
    return max(0, min(100, round(b / 255 * 100)))


def fill_label(pct: float | None) -> str | None:
    if pct is None:
        return None
    if pct <= 1:
        return "Empty"
    if pct >= 99:
        return "Full"
    if abs(pct - 100 / 3) <= 4:
        return "About 1/3 full"
    if abs(pct - 200 / 3) <= 4:
        return "About 2/3 full"
    return f"About {round(pct)}% full"


def tank_alert(tank_type: str | None, pct: float | None, low_pct: float | None, approaching_pct: float | None,
               full_pct: float | None) -> tuple[str | None, str | None]:
    """(level, severity). level: ok, low, approaching, full. severity: None, warning, critical."""
    if pct is None:
        return None, None
    if tank_type == "fresh":
        if low_pct is not None and pct <= low_pct:
            return "low", "warning"
        return "ok", None
    if full_pct is not None and pct >= full_pct:
        return "full", "critical"
    if approaching_pct is not None and pct >= approaching_pct:
        return "approaching", "warning"
    return "ok", None


def raw_diagnostics(c: Cached) -> dict | None:
    """The relay status 'DTC' attributes exactly as the integration reports them, flagged unverified."""
    found = {k: c.attributes[k] for k in DTC_ATTRIBUTES if k in c.attributes}
    if not found:
        return None
    return found | {"verified": False,
                    "note": "The integration decodes these bytes as a fault code; they may be a measurement "
                            "(possibly output current). Not verified, not a confirmed fault or amperage."}


def device_view(d: Any, c: Cached, *, last_brightness: int | None = None) -> dict:
    """One configured device with its current state. d is a DeviceConfig."""
    kind = KINDS[d.kind]
    view: dict[str, Any] = {
        "key": d.key, "kind": d.kind, "kind_label": kind.label, "submodule": kind.submodule, "name": d.name,
        "room": d.room, "icon": d.icon or kind.icon, "order": d.order, "installed": d.installed,
        "enabled": d.enabled, "dashboard": d.dashboard, "floorplan": d.floorplan.model_dump() if d.floorplan else None,
        "entity_id": d.entity_id, "found": c.found, "available": c.available,
        "state": c.state, "unit": c.unit, "last_changed": c.last_changed, "reported_at": c.reported_at,
        "controls": list(kind.controls), "raw_diagnostics": raw_diagnostics(c),
        # Lighting registry: where the light comes from and where it shows up.
        "source": d.source, "manufacturer": d.manufacturer, "model": d.model, "integration": d.integration,
        "show_floorplan": d.show_floorplan, "show_controls": d.show_controls, "include_in_all": d.include_in_all,
    }
    if kind.domain in ("light", "switch", "binary_sensor"):
        view["is_on"] = on_off(c)
    if d.kind in ("dimmable_light", "color_light"):
        b = brightness_pct(c) if view["is_on"] else None
        view["brightness_pct"] = b
        view["last_brightness_pct"] = b if b is not None else last_brightness
        view["effect"] = c.attributes.get("effect") if view["is_on"] else None
        effects = c.attributes.get("effect_list")
        view["effect_list"] = [str(e) for e in effects] if isinstance(effects, list) else []
    if d.kind == "color_light":
        view["color"] = color_view(c, view["is_on"])
    if kind.domain == "sensor":
        view["value"] = to_number(c.state) if c.available else None
    if d.kind == "holding_tank":
        pct = view["value"]
        if pct is not None:
            pct = max(0.0, min(100.0, pct))
        level, severity = tank_alert(d.tank_type, pct, d.low_pct, d.approaching_pct, d.full_pct)
        view.update({
            "value": pct, "tank_type": d.tank_type, "fill_label": fill_label(pct), "level": level,
            "severity": severity, "capacity_gal": d.capacity_gal,
            "thresholds": {"low_pct": d.low_pct, "approaching_pct": d.approaching_pct, "full_pct": d.full_pct},
            # Only with a configured capacity, and always called an estimate (stepped sensors).
            "estimated_gal": round(d.capacity_gal * pct / 100, 1) if d.capacity_gal and pct is not None else None,
        })
    return view


COLOR_MODES = ("hs", "xy", "rgb", "rgbw", "rgbww")
TRANSITION_FEATURE = 32  # LightEntityFeature.TRANSITION


def _pair(v: Any) -> list[float] | None:
    if isinstance(v, (list, tuple)) and len(v) >= 2 and all(isinstance(x, (int, float)) for x in v[:2]):
        return [round(float(v[0]), 2), round(float(v[1]), 2)]
    return None


def color_view(c: Cached, is_on: bool | None) -> dict:
    """What a color light can do and shows now, from Home Assistant's attributes only (never assumed).

    Capabilities (supported modes, kelvin range, transitions) are reported while the light is off too;
    the current color only while it is on."""
    a = c.attributes
    modes = [str(m) for m in a.get("supported_color_modes") or []]
    lo, hi = a.get("min_color_temp_kelvin"), a.get("max_color_temp_kelvin")
    feats = a.get("supported_features")
    on = bool(is_on)
    rgb = a.get("rgb_color") if on else None
    return {
        "supported_modes": modes,
        "supports_color": any(m in COLOR_MODES for m in modes),
        "supports_color_temp": "color_temp" in modes,
        "min_kelvin": int(lo) if isinstance(lo, (int, float)) else None,
        "max_kelvin": int(hi) if isinstance(hi, (int, float)) else None,
        "supports_transition": isinstance(feats, int) and bool(feats & TRANSITION_FEATURE),
        "mode": a.get("color_mode") if on else None,
        "hs_color": _pair(a.get("hs_color")) if on else None,
        "rgb_color": [int(x) for x in rgb[:3]] if isinstance(rgb, (list, tuple)) and len(rgb) >= 3 else None,
        "color_temp_kelvin": int(a["color_temp_kelvin"]) if on and isinstance(a.get("color_temp_kelvin"), (int, float)) else None,
    }


HEALTH_LABEL = {
    "healthy": "Connected and healthy",
    "degraded": "Connected but degraded",
    "disconnected": "Disconnected",
    "auth_problem": "Authentication problem",
    "ha_unavailable": "Home Assistant unavailable",
    "not_configured": "Not set up",
}


def gateway_health(entities: dict[str, str | None], cached: dict[str, Cached], ha_state: str) -> dict:
    """Overall Compass connection status from the integration's own health entities."""
    values: dict[str, Any] = {}
    for role, (label, domain) in GATEWAY.items():
        eid = entities.get(role)
        c = cached.get(eid or "", MISSING) if eid else MISSING
        if domain == "binary_sensor":
            v: Any = on_off(c)
        else:
            v = (to_number(c.state) if c.available and to_number(c.state) is not None else c.state) if c.available else None
            if isinstance(v, float) and v.is_integer():
                v = int(v)
        values[role] = {"label": label, "entity_id": eid, "value": v, "available": c.available, "found": c.found,
                        "state": c.state, "reported_at": c.reported_at}
    dh_eid = entities.get("data_healthy")
    dh = cached.get(dh_eid or "", MISSING)
    attrs = {k: dh.attributes.get(k) for k in HEALTH_ATTRIBUTES if k in dh.attributes}

    connected = values["connected"]["value"]
    authenticated = values["authenticated"]["value"]
    healthy = values["data_healthy"]["value"]
    core = ("connected", "authenticated", "data_healthy")
    if not any(entities.get(r) for r in core):
        status, detail = "not_configured", "Set the gateway health entities in the Compass settings."
    elif ha_state != "connected":
        status, detail = "ha_unavailable", "RV Central cannot read Home Assistant right now."
    elif not any(values[r]["found"] for r in core if entities.get(r)):
        status = "not_configured"
        detail = "The gateway health entities are not in Home Assistant. Is the OneControl integration installed?"
    elif entities.get("connected") and connected is not True:
        status = "disconnected"
        detail = ("The integration reports the gateway as disconnected." if connected is False
                  else "Gateway connection state is unavailable in Home Assistant.")
    elif entities.get("authenticated") and authenticated is False:
        status, detail = "auth_problem", "The gateway is connected but not authenticated."
    elif entities.get("data_healthy") and healthy is not True:
        status = "degraded"
        age = attrs.get("last_event_age_seconds")
        detail = ("The integration reports data as unhealthy" + (f" (last event {age} s ago)." if age is not None else ".")
                  if healthy is False else "Data health is unavailable in Home Assistant.")
    elif entities.get("authenticated") and authenticated is None:
        status, detail = "degraded", "Authentication state is unavailable in Home Assistant."
    else:
        status, detail = "healthy", None
    return {"status": status, "label": HEALTH_LABEL[status], "detail": detail, "values": values,
            "data_healthy_attributes": attrs, "in_motion_lockout": values["in_motion_lockout"]["value"]}


def device_info(firmware: Cached | None, firmware_entity: str | None, power_on: Cached | None,
                power_on_entity: str | None) -> dict:
    """Read-only device details for settings: firmware (an update.* entity) and the relay's power-on
    behaviour (a select.* entity). Shown only; RV Central never installs updates or changes the option."""
    out: dict[str, Any] = {}
    if firmware_entity:
        f = firmware or MISSING
        a = f.attributes
        out["firmware"] = {
            "entity_id": firmware_entity, "found": f.found, "available": f.available,
            "installed_version": a.get("installed_version") if f.available else None,
            "latest_version": a.get("latest_version") if f.available else None,
            "update_available": (f.state or "").lower() == "on" if f.available else None,
            "title": a.get("title") if f.available else None,
        }
    if power_on_entity and power_on_entity.startswith("number."):
        # A color light's power-on color temperature (Matter StartUpColorTemperature, in kelvin). Home Assistant's
        # Matter integration uses 0 for "previous": the light comes back at the color temperature it last had.
        p = power_on or MISSING
        a = p.attributes
        val = to_number(p.state) if p.available else None
        out["power_on"] = {
            "entity_id": power_on_entity, "found": p.found, "available": p.available, "kind": "color_temperature",
            "value": int(val) if val is not None and val.is_integer() else val,
            "min": a.get("min"), "max": a.get("max"), "step": a.get("step"), "unit": a.get("unit_of_measurement") or "K",
            "zero_means": "previous", "options": [], "option": None,
        }
        return out
    if power_on_entity:
        p = power_on or MISSING
        opts = p.attributes.get("options")
        out["power_on"] = {
            "entity_id": power_on_entity, "found": p.found, "available": p.available,
            "option": p.state if p.available else None,
            "options": [str(o) for o in opts] if isinstance(opts, list) else [],
        }
    return out
