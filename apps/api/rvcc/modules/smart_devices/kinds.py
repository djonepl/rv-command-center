"""Device types, entity roles and capability recognition for smart devices.

Nothing here knows a brand or a particular device. A device is a device type plus a set of Home
Assistant entities, each in a role (temperature, humidity, battery, leak, contact...). Roles are
recognised from what Home Assistant reports about an entity: its domain, device_class, unit and,
as a last hint, the end of its entity id. IKEA, Aqara, Eve or any other Matter, Thread, Zigbee or
Wi-Fi device that Home Assistant exposes the same way works the same.

To support a new kind of sensor later: add a role and/or a device type here. Settings, discovery,
the API and the screens pick it up from these tables.
"""

from dataclasses import asdict, dataclass, field


@dataclass(frozen=True)
class Role:
    key: str
    label: str
    domain: str
    device_classes: tuple[str, ...] = ()
    units: tuple[str, ...] = ()
    # Entity id endings that hint at this role when Home Assistant gives no device class.
    suffixes: tuple[str, ...] = ()
    multiple: bool = False  # identify buttons: a device can have several


ROLES: dict[str, Role] = {r.key: r for r in (
    Role("temperature", "Temperature", "sensor", ("temperature",), ("°F", "°C"), ("_temperature",)),
    Role("humidity", "Humidity", "sensor", ("humidity",), ("%",), ("_humidity",)),
    Role("leak", "Water leak", "binary_sensor", ("moisture",), (), ("_water_leak", "_leak", "_moisture", "_water")),
    Role("contact", "Open/closed contact", "binary_sensor", ("door", "window", "opening", "garage_door"), (),
         ("_contact", "_door", "_window", "_opening", "_hatch")),
    Role("battery", "Battery (%)", "sensor", ("battery",), ("%",), ("_battery", "_battery_level")),
    Role("battery_low", "Battery low warning", "binary_sensor", ("battery",), (), ("_battery", "_battery_low")),
    Role("battery_voltage", "Battery voltage", "sensor", ("voltage",), ("V", "mV"), ("_battery_voltage",)),
    Role("battery_type", "Battery type", "sensor", (), (), ("_battery_type", "_battery_replacement_description")),
    Role("battery_quantity", "Battery quantity", "sensor", (), (), ("_battery_quantity",)),
    Role("firmware", "Firmware", "update", ("firmware",), (), ("_firmware",)),
    Role("identify", "Identify button", "button", ("identify",), (), ("_identify", "_identify_1", "_identify_2"),
         multiple=True),
)}

# Roles that only describe the device (shown in details and the battery view, never the main reading).
DETAIL_ROLES = ("battery", "battery_low", "battery_voltage", "battery_type", "battery_quantity", "firmware", "identify")

CONTACT_TYPES = ("door", "window", "hatch", "compartment", "refrigerator")


@dataclass(frozen=True)
class DeviceType:
    key: str
    label: str
    # The entity that decides availability and is shown first.
    primary: str
    # Roles this type uses (the first ones are the main readings).
    roles: tuple[str, ...]
    icon: str
    # Roles that must be mapped (at least one of each inner tuple).
    required: tuple[tuple[str, ...], ...] = ()
    category: str = "sensor"  # climate, leak, contact, battery
    defaults: dict = field(default_factory=dict)

    def public(self) -> dict:
        return asdict(self)


_BATT = ("battery", "battery_low", "battery_voltage", "battery_type", "battery_quantity", "firmware", "identify")

TYPES: dict[str, DeviceType] = {t.key: t for t in (
    DeviceType("climate", "Temperature and humidity", "temperature", ("temperature", "humidity", *_BATT), "thermometer",
               (("temperature", "humidity"),), "climate"),
    DeviceType("temperature", "Temperature only", "temperature", ("temperature", *_BATT), "thermometer",
               (("temperature",),), "climate"),
    DeviceType("humidity", "Humidity only", "humidity", ("humidity", *_BATT), "droplet", (("humidity",),), "climate"),
    DeviceType("leak", "Water leak sensor", "leak", ("leak", *_BATT), "leak", (("leak",),), "leak",
               {"offline_alert": True, "announce": "default"}),
    DeviceType("door", "Door contact", "contact", ("contact", *_BATT), "door", (("contact",),), "contact",
               {"travel_readiness": True}),
    DeviceType("window", "Window contact", "contact", ("contact", *_BATT), "window", (("contact",),), "contact",
               {"travel_readiness": True}),
    DeviceType("hatch", "Exterior hatch / compartment", "contact", ("contact", *_BATT), "hatch", (("contact",),),
               "contact", {"travel_readiness": True, "left_open_minutes": 10}),
    DeviceType("compartment", "Storage compartment", "contact", ("contact", *_BATT), "hatch", (("contact",),),
               "contact", {"travel_readiness": True}),
    DeviceType("refrigerator", "Refrigerator door", "contact", ("contact", *_BATT), "fridge", (("contact",),),
               "contact", {"travel_readiness": False, "left_open_minutes": 2}),
    DeviceType("battery", "Battery sensor", "battery", _BATT, "battery", (("battery", "battery_low"),), "battery"),
)}

ICONS = ("thermometer", "droplet", "leak", "door", "window", "hatch", "fridge", "battery", "sensor", "bulb")

# A temperature entity whose id or name contains one of these is equipment, not the air in a room: it is never
# suggested for indoor climate (TBB charger internal temperature, Mopeka tank temperature, camera/Starlink/
# generator/CPU temperatures, Compass system temperature...). The admin can still map it by hand.
NOT_ROOM_CLIMATE = ("internal", "tank", "pro_check", "mopeka", "camera", "blink", "generator", "cpu", "processor",
                    "inverter", "charger", "tbb", "gd_compass", "starlink", "dish", "battery_temp", "chip", "board",
                    "engine", "coolant", "water_heater", "furnace_outlet", "propane", "system_temperature",
                    "router", "modem", "nas", "disk", "gpu", "outdoor", "outside", "weather",
                    "forecast", "dew_point", "apparent", "feels_like")


def classify(entity_id: str, device_class: str | None, unit: str | None) -> str | None:
    """The role an entity can play, from Home Assistant's own description of it. None = no role."""
    domain, _, obj = entity_id.partition(".")
    dc = (device_class or "").lower()
    for r in ROLES.values():
        if r.domain != domain:
            continue
        if dc and dc in r.device_classes:
            if r.key == "battery_voltage" and "battery" not in obj:
                continue  # a voltage sensor is only a battery voltage when it says so
            return r.key
    # No (matching) device class: fall back on the id ending, most specific first.
    best: tuple[int, str] | None = None
    for r in ROLES.values():
        if r.domain != domain:
            continue
        for suf in r.suffixes:
            if obj.endswith(suf) and (best is None or len(suf) > best[0]):
                if r.key in ("temperature", "humidity", "battery") and unit and r.units and unit not in r.units:
                    continue
                best = (len(suf), r.key)
    if best is not None:
        return best[1]
    if domain == "sensor" and unit in ("°F", "°C") and not dc:
        return "temperature"
    return None


def looks_like_equipment(text: str) -> str | None:
    """The word that marks a temperature as equipment rather than room air, or None."""
    t = text.lower()
    return next((w for w in NOT_ROOM_CLIMATE if w in t), None)


def suggest_type(roles: dict[str, list[str]]) -> str | None:
    """A device type from the roles found on one physical device."""
    if roles.get("leak"):
        return "leak"
    if roles.get("contact"):
        return "door"
    if roles.get("temperature") and roles.get("humidity"):
        return "climate"
    if roles.get("temperature"):
        return "temperature"
    if roles.get("humidity"):
        return "humidity"
    if roles.get("battery") or roles.get("battery_low"):
        return "battery"
    return None


def contact_type_for(device_class: str | None, text: str) -> str:
    t = text.lower()
    if "fridge" in t or "refrigerator" in t or "freezer" in t:
        return "refrigerator"
    if (device_class or "") == "window" or "window" in t:
        return "window"
    if any(w in t for w in ("hatch", "compartment", "bay", "storage", "outside", "exterior", "basement")):
        return "hatch"
    return "door"
