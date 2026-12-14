"""TBB Power device kinds and the pure logic that turns cached Home Assistant values into device views.

A device kind lists the measurements that kind of device can report. A configured device (in the
module settings) is a kind plus a Home Assistant entity id for each measurement it has. The kinds
and entities below are the ones TBB Power v0.2.3 provides: the SF100-50 MPPT solar charger and the
NH2000L-LV-BYP inverter, each with six communication diagnostics.

To support a later integration release (solar energy harvest, charging stage, inverter operating
mode, shore power detection...): add a Measure to the kind, with value "number", "text" (such as
a charging stage or operating mode) or "timestamp", and its default entity suffix. Settings, the
API, history and the settings screen pick it up from here; the web cards show the measurements
they know about and the page lists every measurement. Never add a measurement before the
integration really provides an entity for it.
"""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Any

from rvcc.adapters.homeassistant import parse_time


@dataclass(frozen=True)
class Measure:
    key: str
    label: str
    # Digits after the decimal point on screen. None shows the value as Home Assistant reports it.
    decimals: int | None
    # Expected unit, only as a hint in settings. The unit shown always comes from the entity's attributes.
    unit_hint: str
    # live: electrical telemetry, sampled for history. rating: a device setting or nameplate value.
    # diagnostic: about the link to the device, not the device's electrical state.
    role: str = "live"
    chart: bool = False
    # number, text or timestamp (an ISO 8601 state, such as last_successful_communication).
    value: str = "number"
    group: str = ""


@dataclass(frozen=True)
class DeviceKind:
    key: str
    label: str
    measures: tuple[Measure, ...]
    # Default entity ids for a new device of this kind, as {measure: entity id}. Never guessed.
    defaults: dict[str, str] = field(default_factory=dict)
    # Card id on the dashboard for this kind (web app).
    card: str = ""

    def measure(self, key: str) -> Measure | None:
        return next((m for m in self.measures if m.key == key), None)

    def public(self) -> dict:
        return {"key": self.key, "label": self.label, "card": self.card, "measures": [asdict(m) for m in self.measures],
                "defaults": self.defaults}


# The measurement keys the communication-based status uses.
LAST_COMM = "last_successful_communication"
CONSECUTIVE_FAILURES = "consecutive_communication_failures"

COMM_DIAGNOSTICS = (
    Measure(LAST_COMM, "Last successful communication", None, "", role="diagnostic", value="timestamp", group="comm"),
    Measure("bluetooth_signal_strength_at_connection", "Signal strength at connection", 0, "dBm", role="diagnostic", group="comm"),
    Measure("session_uptime", "Session uptime", 0, "s", role="diagnostic", group="comm"),
    Measure("reconnect_cycles", "Reconnect cycles", 0, "", role="diagnostic", group="comm"),
    Measure("communication_failures", "Communication failures (total)", 0, "", role="diagnostic", group="comm"),
    Measure(CONSECUTIVE_FAILURES, "Consecutive communication failures", 0, "", role="diagnostic", group="comm"),
)
_COMM_SUFFIX = {
    LAST_COMM: "last_successful_communication",
    "bluetooth_signal_strength_at_connection": "bluetooth_signal_strength_at_connection",
    "session_uptime": "session_uptime",
    "reconnect_cycles": "reconnect_cycles",
    "communication_failures": "communication_failures",
    CONSECUTIVE_FAILURES: "consecutive_communication_failures",
}


def _defaults(prefix: str, suffixes: dict[str, str]) -> dict[str, str]:
    return {k: f"{prefix}_{s}" for k, s in (suffixes | _COMM_SUFFIX).items()}


SOLAR_CHARGER = DeviceKind(
    key="solar_charger",
    label="Solar charge controller (MPPT)",
    card="tbb_power.solar",
    measures=(
        Measure("output_power", "Solar output power", 0, "W", chart=True, group="solar"),
        Measure("pv_voltage", "PV voltage", 1, "V", chart=True, group="solar"),
        Measure("battery_voltage", "Battery voltage", 2, "V", chart=True, group="battery"),
        Measure("charging_current", "Battery charging current", 2, "A", chart=True, group="battery"),
        Measure("internal_temperature", "Internal temperature", 1, "°F", group="device"),
        Measure("max_charge_current", "Maximum charge current", 0, "A", role="rating", group="rating"),
        Measure("rated_battery_voltage", "Rated battery voltage", 0, "V", role="rating", group="rating"),
        *COMM_DIAGNOSTICS,
    ),
    defaults=_defaults("sensor.basement_tbb_solar_charger", {
        "output_power": "output_power", "pv_voltage": "pv_voltage", "battery_voltage": "battery_voltage",
        "charging_current": "battery_charging_current", "internal_temperature": "internal_temperature",
        "max_charge_current": "maximum_charge_current", "rated_battery_voltage": "rated_battery_voltage",
    }),
)

INVERTER = DeviceKind(
    key="inverter",
    label="Inverter / charger",
    card="tbb_power.inverter",
    measures=(
        Measure("ac_input_voltage", "AC input voltage", 1, "V", chart=True, group="ac_in"),
        Measure("ac_input_frequency", "AC input frequency", 2, "Hz", chart=True, group="ac_in"),
        Measure("ac_output_voltage", "AC output voltage", 1, "V", chart=True, group="ac_out"),
        Measure("ac_output_frequency", "AC output frequency", 2, "Hz", chart=True, group="ac_out"),
        Measure("battery_voltage", "Battery voltage", 2, "V", chart=True, group="battery"),
        *COMM_DIAGNOSTICS,
    ),
    defaults=_defaults("sensor.basement_tbb_inverter", {
        k: k for k in ("ac_input_voltage", "ac_input_frequency", "ac_output_voltage", "ac_output_frequency",
                       "battery_voltage")
    }),
)

KINDS: dict[str, DeviceKind] = {k.key: k for k in (SOLAR_CHARGER, INVERTER)}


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


@dataclass(frozen=True)
class Freshness:
    online_seconds: float = 15  # communication younger than this: online
    stale_seconds: float = 45  # older than this: stale (in between: degraded)
    # Only for devices without a last-communication entity: a live reading older than this is stale.
    fallback_seconds: float = 60


def _typed(m: Measure, r: Reading) -> Any:
    """The measurement's value from the reading, or None when Home Assistant has none (never 0)."""
    if not r.found or not r.available:
        return None
    if m.value == "number":
        return r.value
    if m.value == "timestamp":
        t = parse_time(r.state)
        return t.isoformat() if t else None
    return r.state


def _status(r: Reading, value: Any) -> str:
    if not r.entity_id:
        return "not_configured"
    if not r.found:
        return "not_found"
    if value is None:
        return "unavailable"
    return "ok"


def device_view(key: str, name: str, model: str, kind: DeviceKind, readings: dict[str, Reading], now: datetime,
                fresh: Freshness, ha_state: str, extra: dict | None = None) -> dict:
    """A device with all its measurements, its communication state and one overall status.

    Device status, from the integration's last_successful_communication timestamp:
      online (communication within online_seconds and no current consecutive failures),
      degraded (communication between online_seconds and stale_seconds ago, or consecutive failures > 0),
      stale (no valid communication for more than stale_seconds),
      offline (no valid communication timestamp: unavailable, unknown or not found),
      disconnected (Home Assistant itself is not reachable or not set up).
    While the device communicates, an unchanged measurement is not stale. Measurements that are
    unavailable or unknown are reported per measurement. When the device is stale or disconnected,
    its last values are kept and marked stale. Total communication failures are only diagnostics.

    A device without a last-communication entity falls back to each live reading's report time.
    """
    connected = ha_state == "connected"
    rows: list[dict] = []
    for m in kind.measures:
        r = readings.get(m.key) or Reading(None)
        value = _typed(m, r)
        rows.append({
            "key": m.key, "label": m.label, "decimals": m.decimals, "role": m.role, "chart": m.chart,
            "value_type": m.value, "group": m.group, "entity_id": r.entity_id, "status": _status(r, value),
            "value": value, "unit": r.unit if r.found else None, "state": r.state, "reported_at": r.reported_at,
        })
    by_key = {v["key"]: v for v in rows}
    comm_row = by_key.get(LAST_COMM)
    fails_row = by_key.get(CONSECUTIVE_FAILURES)
    comm_mapped = comm_row is not None and comm_row["status"] != "not_configured"
    last_comm = parse_time(comm_row["value"]) if comm_mapped and comm_row["value"] else None
    age = max(0.0, (now - last_comm).total_seconds()) if last_comm else None
    failing = fails_row is not None and isinstance(fails_row["value"], (int, float)) and fails_row["value"] > 0
    live = [v for v in rows if v["role"] == "live" and v["status"] != "not_configured"]

    if not connected:
        status = "disconnected"
    elif comm_mapped:
        if age is None:
            status = "offline"
        elif age > fresh.stale_seconds:
            status = "stale"
        elif age > fresh.online_seconds or failing:
            status = "degraded"
        else:
            status = "online"
    else:  # fallback: freshness of the live readings themselves
        limit = timedelta(seconds=fresh.fallback_seconds)
        ok = [v for v in live if v["status"] == "ok" and v["reported_at"] and now - v["reported_at"] <= limit]
        if not live or all(v["status"] in ("unavailable", "not_found") for v in live):
            status = "offline"
        elif not ok:
            status = "stale"
        else:
            status = "online"
        for v in live:
            if v["status"] == "ok" and v not in ok:
                v["status"] = "stale"
    if status in ("stale", "disconnected", "offline"):
        for v in rows:
            if v["status"] == "ok" and v["role"] != "rating":
                v["status"] = "stale"  # last known value, kept and marked
    if status == "disconnected":
        for v in rows:
            if v["status"] == "ok":
                v["status"] = "stale"

    times = [v["reported_at"] for v in rows if v["status"] in ("ok", "stale") and v["reported_at"]]
    return {
        "key": key, "name": name, "model": model, "kind": kind.key, "kind_label": kind.label, "card": kind.card,
        "status": status, "communication": {
            "source": "integration" if comm_mapped else "report_time",
            "last_at": last_comm.isoformat() if last_comm else None, "age_seconds": age,
            "consecutive_failures": fails_row["value"] if fails_row else None,
        },
        "last_update": last_comm or (max(times) if times else None),
        "measures": rows, **(extra or {}),
    }


def sample_values(view: dict) -> tuple[dict[str, float], dict[str, str]]:
    """Values (and units) of a device view worth storing as history: current numeric live measurements."""
    vals: dict[str, float] = {}
    units: dict[str, str] = {}
    if view["status"] not in ("online", "degraded"):
        return vals, units
    for m in view["measures"]:
        if m["role"] == "live" and m["status"] == "ok" and isinstance(m["value"], (int, float)):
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
