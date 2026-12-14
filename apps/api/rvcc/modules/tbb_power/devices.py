"""TBB Power device kinds and the pure logic that turns cached Home Assistant values into device views.

A device kind lists the measurements that kind of device can report. A configured device (in the
module settings) is a kind plus a Home Assistant entity id for each measurement it has. Only the
SF100-50 MPPT solar charger exists today, with the entities TBB Power v0.1.0 provides.

To add a device kind (for example the NH2000L-LV-BYP inverter once its entities exist):
add a DeviceKind to KINDS with its measurements. Settings, the API, history and the settings
screen pick it up from here; the web app only needs a card or page section for the new kind.
Never add a measurement before the integration really provides an entity for it.
"""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Any


@dataclass(frozen=True)
class Measure:
    key: str
    label: str
    # Digits after the decimal point on screen. None shows the number as Home Assistant reports it.
    decimals: int | None
    # Expected unit, only as a hint in settings. The unit shown always comes from the entity's attributes.
    unit_hint: str
    # live: changes continuously, sampled for history. rating: a device setting or nameplate value.
    role: str = "live"
    chart: bool = False


@dataclass(frozen=True)
class DeviceKind:
    key: str
    label: str
    measures: tuple[Measure, ...]
    # Default entity ids for a new device of this kind, as {measure: entity id}. Never guessed.
    defaults: dict[str, str] = field(default_factory=dict)

    def measure(self, key: str) -> Measure | None:
        return next((m for m in self.measures if m.key == key), None)

    def public(self) -> dict:
        return {"key": self.key, "label": self.label, "measures": [asdict(m) for m in self.measures]}


_SF = "sensor.basement_tbb_solar_charger"

SOLAR_CHARGER = DeviceKind(
    key="solar_charger",
    label="Solar charge controller (MPPT)",
    measures=(
        Measure("output_power", "Solar output power", 0, "W", chart=True),
        Measure("pv_voltage", "PV voltage", 1, "V", chart=True),
        Measure("battery_voltage", "Battery voltage", 2, "V", chart=True),
        Measure("charging_current", "Battery charging current", 2, "A", chart=True),
        Measure("internal_temperature", "Internal temperature", 1, "°F"),
        Measure("max_charge_current", "Maximum charge current", None, "A", role="rating"),
        Measure("rated_battery_voltage", "Rated battery voltage", None, "V", role="rating"),
    ),
    defaults={
        "output_power": f"{_SF}_output_power",
        "pv_voltage": f"{_SF}_pv_voltage",
        "battery_voltage": f"{_SF}_battery_voltage",
        "charging_current": f"{_SF}_battery_charging_current",
        "internal_temperature": f"{_SF}_internal_temperature",
        "max_charge_current": f"{_SF}_maximum_charge_current",
        "rated_battery_voltage": f"{_SF}_rated_battery_voltage",
    },
)

KINDS: dict[str, DeviceKind] = {k.key: k for k in (SOLAR_CHARGER,)}


# ---- views ---------------------------------------------------------------------------------------
@dataclass
class Reading:
    """One measurement of one device as the cache has it (see homeassistant.cache.EntityValue)."""

    entity_id: str | None
    found: bool = False
    available: bool = False
    value: float | None = None
    state: str | None = None
    unit: str | None = None
    reported_at: datetime | None = None


def measure_view(m: Measure, r: Reading, now: datetime, stale_after: timedelta, ha_connected: bool) -> dict:
    """Status of one measurement. value is None unless Home Assistant gave a real number (never 0 instead).

    status: not_configured, not_found, unavailable (HA says unavailable/unknown or not a number),
    stale (no report for stale_after, or Home Assistant itself not reachable), ok.
    A stale value is still returned, marked stale, so screens can show the last known reading.
    """
    if not r.entity_id:
        status = "not_configured"
    elif not r.found:
        status = "not_found"
    elif not r.available or r.value is None:
        status = "unavailable"
    elif not ha_connected:
        status = "stale"
    elif m.role == "live" and (r.reported_at is None or now - r.reported_at > stale_after):
        status = "stale"
    else:
        status = "ok"
    value = r.value if status in ("ok", "stale") else None
    return {
        "key": m.key, "label": m.label, "decimals": m.decimals, "role": m.role, "chart": m.chart,
        "entity_id": r.entity_id, "status": status, "value": value, "unit": r.unit if r.found else None,
        "state": r.state, "reported_at": r.reported_at,
    }


def device_view(key: str, name: str, model: str, kind: DeviceKind, readings: dict[str, Reading], now: datetime,
                stale_after: timedelta, ha_state: str) -> dict:
    """A device with all its measurements and one overall status.

    status: disconnected (Home Assistant not reachable or not set up), offline (no live measurement
    usable: all unavailable or missing), stale (live values only old), partial (some live measurements
    missing), online.
    """
    connected = ha_state == "connected"
    measures = [measure_view(m, readings.get(m.key) or Reading(None), now, stale_after, connected) for m in kind.measures]
    live = [v for v in measures if v["role"] == "live" and v["status"] != "not_configured"]
    ok = [v for v in live if v["status"] == "ok"]
    if not connected:
        status = "disconnected"
    elif not live or all(v["status"] in ("unavailable", "not_found") for v in live):
        status = "offline"
    elif not ok:
        status = "stale"
    elif len(ok) < len(live):
        status = "partial"
    else:
        status = "online"
    times = [v["reported_at"] for v in measures if v["status"] in ("ok", "stale") and v["reported_at"]]
    return {
        "key": key, "name": name, "model": model, "kind": kind.key, "kind_label": kind.label, "status": status,
        "last_update": max(times) if times else None, "measures": measures,
    }


def sample_values(view: dict) -> tuple[dict[str, float], dict[str, str]]:
    """Values (and units) of a device view worth storing as history: current live measurements only."""
    vals: dict[str, float] = {}
    units: dict[str, str] = {}
    for m in view["measures"]:
        if m["role"] == "live" and m["status"] == "ok" and m["value"] is not None:
            vals[m["key"]] = m["value"]
            if m["unit"]:
                units[m["key"]] = m["unit"]
    return vals, units


def bucket_series(rows: list[tuple[datetime, dict[str, Any], dict[str, Any]]], measure: str, start: datetime,
                  end: datetime, buckets: int = 240) -> tuple[list[dict], str | None]:
    """Average, min and max of one measure per time bucket. Only samples in the newest unit are used,
    so a unit change in Home Assistant never mixes two units in one line. Missing values stay gaps."""
    unit = None
    for _, vals, units in reversed(rows):
        if measure in vals:
            unit = units.get(measure)
            break
    span = max(1.0, (end - start).total_seconds())
    width = span / buckets
    acc: dict[int, list[float]] = {}
    for at, vals, units in rows:
        v = vals.get(measure)
        if not isinstance(v, (int, float)) or units.get(measure) != unit:
            continue
        i = min(buckets - 1, max(0, int((at - start).total_seconds() // width)))
        acc.setdefault(i, []).append(float(v))
    out = []
    for i in sorted(acc):
        xs = acc[i]
        out.append({"t": (start + timedelta(seconds=(i + 0.5) * width)).isoformat(),
                    "avg": sum(xs) / len(xs), "min": min(xs), "max": max(xs)})
    return out, unit
