"""Home Assistant device discovery: which entities belong to one physical device, and what it can do.

First choice: Home Assistant's own device and entity registries (WebSocket config/device_registry/list,
config/entity_registry/list, config/area_registry/list), which say exactly which entities share a
device and which area it is in. If they cannot be read (older Home Assistant, a user without access,
the WebSocket down), entities are grouped by their entity id: the part before a role ending such as
_temperature, _humidity or _water_leak. Either way the result is only a suggestion; the admin confirms
or changes every association before a device is added. Nothing is ever added automatically.
"""

import logging
import time
from typing import Any

from .kinds import (ROLES, TYPES, classify, contact_type_for, looks_like_equipment, suggest_type)

log = logging.getLogger("rvcc.smart_devices.discovery")

PRIMARY_ROLES = ("temperature", "humidity", "leak", "contact", "battery", "battery_low")
_cache: dict[str, Any] = {"at": 0.0, "data": None, "error": None}
CACHE_SECONDS = 300


async def registries(session, registry, *, force: bool = False) -> tuple[dict | None, str | None]:
    """Home Assistant's device, entity and area registries (cached 5 minutes). (None, reason) if unreadable."""
    if not force and _cache["data"] is not None and time.monotonic() - _cache["at"] < CACHE_SECONDS:
        return _cache["data"], None
    from rvcc.adapters import AdapterError
    from rvcc.adapters import homeassistant_ws as hws
    from rvcc.modules.homeassistant import MODULE as HA, HASettings

    try:
        full = {**registry.settings_for(HA), **await registry.full_settings(session, HA)}
        s = HASettings.model_validate(full)
        token = s.token.get_secret_value().strip() if s.token else ""
        if not s.url or not token:
            return None, "Home Assistant is not set up."
        timeout = max(10.0, s.timeout_seconds * 2)
        devices = await hws.request(s.url, token, {"type": "config/device_registry/list"}, timeout=timeout)
        entities = await hws.request(s.url, token, {"type": "config/entity_registry/list"}, timeout=timeout)
        try:
            areas = await hws.request(s.url, token, {"type": "config/area_registry/list"}, timeout=timeout)
        except AdapterError:
            areas = []
    except AdapterError as exc:
        _cache["error"] = str(exc)
        return None, f"Home Assistant's device registry could not be read ({exc}). Grouping by entity id instead."
    except Exception as exc:  # noqa: BLE001
        log.warning("device registry read failed: %s", exc)
        return None, "Home Assistant's device registry could not be read. Grouping by entity id instead."
    data = {
        "devices": {d["id"]: d for d in devices or [] if isinstance(d, dict) and d.get("id")},
        "entities": {e["entity_id"]: e for e in entities or [] if isinstance(e, dict) and e.get("entity_id")},
        "areas": {a.get("area_id"): a.get("name") for a in areas or [] if isinstance(a, dict)},
    }
    _cache.update(at=time.monotonic(), data=data, error=None)
    return data, None


def _strip_role(obj: str) -> str:
    """The device part of an object id: without the longest role ending it has."""
    best = ""
    for r in ROLES.values():
        for suf in r.suffixes:
            if obj.endswith(suf) and len(suf) > len(best):
                best = suf
    return obj[: -len(best)] if best and len(obj) > len(best) else obj


def _ent_info(row) -> dict:
    return {"entity_id": row.entity_id, "name": row.friendly_name, "state": row.state, "unit": row.unit,
            "device_class": row.device_class}


def group(rows: list, reg: dict | None, used_by: dict[str, str], added: dict[str, str]) -> list[dict]:
    """Candidate devices from cached entities. rows are HAEntity rows (present only).

    used_by: entity id -> where else RV Central uses it (another module). added: entity id -> smart device key.
    """
    by_id = {r.entity_id: r for r in rows}
    roles: dict[str, str] = {}
    for r in rows:
        role = classify(r.entity_id, r.device_class, r.unit)
        if role:
            roles[r.entity_id] = role
    groups: dict[str, dict] = {}

    def add(gid: str, eid: str, role: str, meta: dict) -> None:
        g = groups.setdefault(gid, {"id": gid, "entities": {}, **meta})
        lst = g["entities"].setdefault(role, [])
        if eid not in lst:
            lst.append(eid)

    if reg is not None:
        ents, devs, areas = reg["entities"], reg["devices"], reg["areas"]
        for eid, role in roles.items():
            e = ents.get(eid) or {}
            dev_id = e.get("device_id")
            if not dev_id or e.get("disabled_by"):
                continue
            if role in ("temperature", "humidity") and e.get("entity_category") == "diagnostic":
                continue  # a device's own internal temperature, not the room's
            d = devs.get(dev_id) or {}
            area = areas.get(e.get("area_id") or d.get("area_id")) or ""
            add(f"ha:{dev_id}", eid, role, {
                "source": "registry", "ha_device_id": dev_id,
                "name": d.get("name_by_user") or d.get("name") or "", "manufacturer": d.get("manufacturer") or "",
                "model": d.get("model") or "", "area": area, "integration": e.get("platform") or "",
                "firmware_version": d.get("sw_version")})
    else:
        bases: dict[str, str] = {}
        for eid, role in roles.items():
            if role in PRIMARY_ROLES and role not in ("battery", "battery_low"):
                bases.setdefault(_strip_role(eid.split(".", 1)[1]), eid)
        for eid, role in roles.items():
            obj = eid.split(".", 1)[1]
            for base in sorted(bases, key=len, reverse=True):
                if obj == base or obj.startswith(base + "_") or _strip_role(obj) == base:
                    add(f"name:{base}", eid, role, {"source": "entity_id", "ha_device_id": None,
                                                     "name": "", "manufacturer": "", "model": "", "area": "",
                                                     "integration": "", "firmware_version": None})
                    break
        # Battery-only devices (no other primary role): one group per battery entity base.
        for eid, role in roles.items():
            if role == "battery" and not any(eid in lst for g in groups.values() for lst in g["entities"].values()):
                base = _strip_role(eid.split(".", 1)[1])
                add(f"name:{base}", eid, role, {"source": "entity_id", "ha_device_id": None, "name": "",
                                                 "manufacturer": "", "model": "", "area": "", "integration": "",
                                                 "firmware_version": None})

    out = []
    for g in groups.values():
        ent_roles = g["entities"]
        if not any(ent_roles.get(r) for r in PRIMARY_ROLES):
            continue
        all_ids = [e for lst in ent_roles.values() for e in lst]
        primary_rows = [by_id[e] for r in ("temperature", "humidity", "leak", "contact", "battery") for e in ent_roles.get(r, [])
                        if e in by_id]
        if not g["name"]:
            first = primary_rows[0] if primary_rows else by_id.get(all_ids[0])
            nm = (first.friendly_name or "") if first else ""
            for word in (" Temperature", " Humidity", " Water leak", " Battery", " Door", " Contact"):
                if nm.endswith(word):
                    nm = nm[: -len(word)]
            g["name"] = nm or g["id"].split(":", 1)[1].replace("_", " ").title()
        warnings: list[str] = []
        excluded = False
        for e in ent_roles.get("temperature", []):
            text = " ".join(filter(None, [e, by_id[e].friendly_name if e in by_id else "", g["name"], g["model"]]))
            word = looks_like_equipment(text)
            if word and not ent_roles.get("humidity"):
                warnings.append(f"{e} looks like an equipment temperature ({word}), not room air: "
                                "not suggested for indoor climate.")
                excluded = True
        elsewhere = sorted({used_by[e] for e in all_ids if e in used_by})
        if elsewhere and not any(ent_roles.get(r) for r in ("leak", "contact", "humidity")):
            warnings.append(f"Already used by {', '.join(elsewhere)}.")
            excluded = True
        stype = None if excluded else suggest_type(ent_roles)
        if stype == "door":
            c = ent_roles["contact"][0]
            stype = contact_type_for(by_id[c].device_class if c in by_id else None, f"{c} {g['name']} {g['area']}")
        added_as = sorted({added[e] for e in all_ids if e in added})
        out.append({
            **g, "suggested_type": stype, "capabilities": sorted(r for r in ent_roles if ent_roles[r]),
            "warnings": warnings, "excluded": excluded, "used_by": elsewhere, "added_as": added_as,
            "details": {e: _ent_info(by_id[e]) for e in all_ids if e in by_id},
        })
    out.sort(key=lambda c: (bool(c["added_as"]), c["excluded"], c["suggested_type"] is None, c["name"].lower()))
    return out


def matches(c: dict, q: str, device_type: str, capability: str) -> bool:
    if device_type and c["suggested_type"] != device_type:
        t = TYPES.get(device_type)
        if not t or not any(c["entities"].get(r) for r in t.required[0] if t.required):
            return False
    if capability and not c["entities"].get(capability):
        return False
    hay = " ".join([c["name"], c["area"], c["manufacturer"], c["model"], *c["details"]]).lower()
    return all(w in hay for w in q.lower().split())


def entities_used_elsewhere(registry, skip: tuple[str, ...] = ("smart_devices",)) -> dict[str, str]:
    """Entity id -> module name, for every entity id mentioned anywhere in another module's settings."""
    out: dict[str, str] = {}

    def walk(v, name: str) -> None:
        if isinstance(v, str):
            if "." in v and " " not in v and v.split(".", 1)[0].isidentifier() and len(v) < 255:
                out.setdefault(v, name)
        elif isinstance(v, dict):
            for x in v.values():
                walk(x, name)
        elif isinstance(v, list):
            for x in v:
                walk(x, name)

    if registry is None:
        return out
    for mid, m in registry.manifests.items():
        if mid in skip:
            continue
        walk(registry.settings_for(mid), m.name)
    return out
