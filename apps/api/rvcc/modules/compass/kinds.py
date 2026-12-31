"""Compass Connect submodules, equipment kinds and the default entity mapping.

The Lippert controller advertises equipment that may not be installed in this RV, so every
device is configurable (installed / not installed / unverified, shown or hidden) and nothing is
assumed from discovery alone. A device is a kind plus one Home Assistant entity.

A kind says which submodule the device belongs to, which Home Assistant domain its entity must
be in, and which commands (if any) RV Central may send for it. Only lights, the water pump and
the tank heater can be controlled. Slides, awnings, leveling and the generator are monitoring
only, whatever the settings say: there is no command for them here.

To add Compass equipment later: add a kind (or reuse one) and a default device below. Settings,
validation and the API pick it up from here.
"""

from dataclasses import asdict, dataclass

SUBMODULES: dict[str, str] = {
    "lighting": "Lighting",
    "tanks": "Holding tanks",
    "water": "Water and utilities",
    "electrical": "Electrical monitoring",
    "slides": "Slides and awnings",
    "leveling": "Leveling system",
    "generator": "Generator",
    "gateway": "Gateway diagnostics",
}
# The generator is advertised by the controller but not confirmed to be installed.
SUBMODULES_OFF_BY_DEFAULT = {"generator"}

ROLES = ("viewer", "member", "adult", "admin")


@dataclass(frozen=True)
class Kind:
    key: str
    label: str
    submodule: str
    domain: str
    # Commands RV Central may send: "on", "off", "brightness". Empty = monitoring only.
    controls: tuple[str, ...] = ()
    icon: str = "square"
    default_control_role: str = "none"
    # Hide while Home Assistant reports the entity unavailable (sensors that often have no data).
    hide_when_unavailable: bool = False
    # Other entity domains accepted besides `domain`. An on/off light can be a light.* or a switch.*
    # entity (a relay such as a SONOFF MINI-D shows up in Home Assistant as a switch, often an "outlet").
    also_domains: tuple[str, ...] = ()

    @property
    def domains(self) -> tuple[str, ...]:
        return (self.domain, *self.also_domains)

    def public(self) -> dict:
        return asdict(self) | {"submodule_label": SUBMODULES[self.submodule], "domains": list(self.domains)}


KINDS: dict[str, Kind] = {k.key: k for k in (
    Kind("dimmable_light", "Dimmable light", "lighting", "light", ("on", "off", "brightness"), "bulb", "member"),
    # Color and/or white-tunable lights (RGB bulbs, KAJPLATS...). Which of color and white temperature a light
    # really supports, and its kelvin range, come from Home Assistant's attributes, never from here.
    Kind("color_light", "Color / white-tunable light", "lighting", "light",
         ("on", "off", "brightness", "color", "color_temp"), "bulb", "member"),
    Kind("switched_light", "On/off light", "lighting", "switch", ("on", "off"), "bulb", "member",
         also_domains=("light",)),
    Kind("holding_tank", "Holding tank", "tanks", "sensor", (), "tank"),
    Kind("water_pump", "Water pump", "water", "switch", ("on", "off"), "pump", "adult"),
    Kind("tank_heater", "Tank heater", "water", "switch", ("on", "off"), "heater", "adult"),
    Kind("dc_voltage", "DC voltage", "electrical", "sensor", (), "bolt"),
    Kind("ac_voltage", "AC voltage", "electrical", "sensor", (), "bolt", hide_when_unavailable=True),
    Kind("temperature", "Temperature", "electrical", "sensor", (), "thermometer", hide_when_unavailable=True),
    Kind("slide", "Slide (movement status)", "slides", "sensor", (), "slide"),
    Kind("awning", "Awning (movement status)", "slides", "sensor", (), "awning"),
    Kind("leveler", "Leveler", "leveling", "sensor", (), "level"),
    Kind("generator", "Generator (monitoring only)", "generator", "switch", (), "generator"),
    Kind("generator_quiet_hours", "Generator quiet hours", "generator", "binary_sensor", (), "moon"),
)}

LIGHT_KINDS = {k for k, v in KINDS.items() if v.submodule == "lighting"}

# Where a light's hardware is reached. "compass": through the Lippert controller and the OneControl gateway,
# so commands wait for a healthy gateway. "ha": any other Home Assistant device (SONOFF/Matter relays, Zigbee
# bulbs...), which does not depend on the Compass gateway.
LIGHT_SOURCES = {"compass": "Compass Connect (Lippert)", "ha": "Other Home Assistant device"}


def entity_domain(entity_id: str) -> str:
    """The Home Assistant domain of an entity id: what decides the service to call (switch.turn_on, light.turn_on)."""
    return entity_id.split(".", 1)[0]

TANK_TYPES = ("fresh", "grey", "black")

# Gateway health: role -> (label, domain). Values come from the integration and are the primary
# source of truth for the connection; RV Central never marks a value stale only because it has not changed.
GATEWAY: dict[str, tuple[str, str]] = {
    "connected": ("Gateway connected", "binary_sensor"),
    "authenticated": ("Gateway authenticated", "binary_sensor"),
    "data_healthy": ("Data healthy", "binary_sensor"),
    "in_motion_lockout": ("In-motion lockout", "binary_sensor"),
    "device_count": ("Discovered devices", "sensor"),
    "table_id": ("Device table ID", "sensor"),
    "protocol_version": ("Protocol version", "sensor"),
    "bonded_adapter": ("Bonded Bluetooth adapter", "sensor"),
}
DEFAULT_GATEWAY = {
    "connected": "binary_sensor.gd_compass_gateway_connected",
    "authenticated": "binary_sensor.gd_compass_gateway_authenticated",
    "data_healthy": "binary_sensor.gd_compass_data_healthy",
    "in_motion_lockout": "binary_sensor.gd_compass_in_motion_lockout",
    "device_count": "sensor.gd_compass_device_count",
    "table_id": "sensor.gd_compass_table_id",
    "protocol_version": "sensor.gd_compass_protocol_version",
    "bonded_adapter": "sensor.gd_compass_bonded_adapter",
}
# Attributes of data_healthy shown in diagnostics.
HEALTH_ATTRIBUTES = ("transport", "raw_gateway_connected", "raw_gateway_authenticated", "last_event_age_seconds")


# The first light outside Compass (2026-12-16): a SONOFF MINI-D dry-contact relay behind the master bathroom's
# wall switch, in Home Assistant through Matter over Wi-Fi. Home Assistant calls it an outlet; RV Central
# treats it as a light. Its relay settings (power-on behaviour) are shown read-only and never changed here.
# Placed in the master bathroom next to the master bedroom (not the bunkhouse bathroom); x/y are % of the plan.
MASTER_BATHROOM_LIGHT = {
    "key": "master_bathroom_light", "kind": "switched_light",
    "entity": "switch.master_bathroom_master_bathroom_light", "name": "Master Bathroom Light",
    "room": "Master Bathroom", "source": "ha", "manufacturer": "SONOFF", "model": "MINI-D", "integration": "Matter",
    "icon": "bulb", "floorplan": {"x": 65.0, "y": 34.0},
    "firmware_entity": "update.master_bathroom_master_bathroom_light_firmware",
    "power_on_entity": "select.master_bathroom_master_bathroom_light_power_on_behavior",
}


# Lukas's starting set of color presets (editable in the app). kelvin = white temperature; hs = hue/saturation.
DEFAULT_LIGHT_PRESETS = [
    {"key": "candlelight", "name": "Candlelight", "kelvin": 1801}, {"key": "relax", "name": "Relax", "kelvin": 2200},
    {"key": "warm_white", "name": "Warm White", "kelvin": 2700}, {"key": "soft_white", "name": "Soft White", "kelvin": 3000},
    {"key": "neutral_white", "name": "Neutral White", "kelvin": 4000}, {"key": "daylight", "name": "Daylight", "kelvin": 5000},
    {"key": "cool_white", "name": "Cool White", "kelvin": 6500},
    {"key": "red", "name": "Red", "hs": [0, 100]}, {"key": "green", "name": "Green", "hs": [120, 100]},
    {"key": "blue", "name": "Blue", "hs": [240, 100]}, {"key": "purple", "name": "Purple", "hs": [280, 100]},
    {"key": "amber", "name": "Amber", "hs": [38, 100]},
]


def default_devices() -> list[dict]:
    """The equipment found on the 2027 Influence 3904BH (ha-onecontrol 1.0.62), as plain dicts."""
    d: list[dict] = []

    def add(key, kind, entity, name, room="", **extra):
        if kind in LIGHT_KINDS and "source" not in extra:
            extra |= {"source": "compass", "manufacturer": "Lippert", "integration": "OneControl"}
        d.append({"key": key, "kind": kind, "entity_id": entity, "name": name, "room": room,
                  "order": (len(d) + 1) * 10, **extra})

    add("bedroom", "dimmable_light", "light.gd_compass_bedroom_light", "Bedroom", "Bedroom")
    add("bunk_room", "dimmable_light", "light.gd_compass_bunk_room_light", "Bunk Room", "Bunk room")
    add("kitchen_ceiling", "dimmable_light", "light.gd_compass_kitchen_ceiling_light", "Kitchen Ceiling", "Kitchen")
    add("kitchen_accent", "dimmable_light", "light.gd_compass_kitchen_accent_light", "Kitchen Accent", "Kitchen")
    add("awning_light", "switched_light", "switch.gd_compass_awning_light", "Awning Light", "Outside")
    add("porch_light", "switched_light", "switch.gd_compass_porch_light", "Porch Light", "Outside")
    add("overhead_light", "switched_light", "switch.gd_compass_overhead_light", "Overhead Light", "Living")
    # Not known to correspond to a real light yet: hidden until its physical function is identified.
    add("slide_ceiling_light", "switched_light", "switch.gd_compass_slide_ceiling_light", "Slide Ceiling Light",
        "Living", installed="unverified", enabled=False, dashboard=False)
    add(**MASTER_BATHROOM_LIGHT)
    from rvcc.modules.smart_devices.seed import DESK_LAMP

    add(**{k: v for k, v in DESK_LAMP.items() if k != "entity_id"}, entity=DESK_LAMP["entity_id"])
    from .stairs import STAIR_LIGHTS

    add(**STAIR_LIGHTS)
    # Which numbered grey/black tank is which bathroom or kitchen is not known yet. No capacities:
    # individual capacities are unverified and must not be guessed.
    add("fresh", "holding_tank", "sensor.gd_compass_fresh_tank_level", "Fresh Water", tank_type="fresh")
    add("grey_1", "holding_tank", "sensor.gd_compass_grey_tank_1_level", "Grey Tank 1", tank_type="grey")
    add("grey_2", "holding_tank", "sensor.gd_compass_grey_tank_2_level", "Grey Tank 2", tank_type="grey")
    add("black_1", "holding_tank", "sensor.gd_compass_black_tank_1_level", "Black Tank 1", tank_type="black")
    add("black_2", "holding_tank", "sensor.gd_compass_black_tank_2_level", "Black Tank 2", tank_type="black")
    add("water_pump", "water_pump", "switch.gd_compass_water_pump", "Water Pump")
    add("tank_heater", "tank_heater", "switch.gd_compass_tank_heater", "Tank Heater")
    add("system_voltage", "dc_voltage", "sensor.gd_compass_system_voltage", "Compass DC voltage")
    add("ac_voltage", "ac_voltage", "sensor.gd_compass_ac_voltage", "Compass AC voltage")
    add("system_temperature", "temperature", "sensor.gd_compass_system_temperature", "Compass system temperature")
    for n in range(1, 5):
        add(f"slide_{n}", "slide", f"sensor.gd_compass_slide_{n}", f"Slide {n}")
    add("front_awning", "awning", "sensor.gd_compass_front_awning", "Front Awning", "Outside")
    add("rear_awning", "awning", "sensor.gd_compass_rear_awning", "Rear Awning", "Outside")
    add("leveler", "leveler", "sensor.gd_compass_fifth_wheel_leveler_position", "Fifth Wheel Leveler")
    add("generator", "generator", "switch.gd_compass_generator", "Generator", installed="unverified")
    add("generator_quiet_hours", "generator_quiet_hours", "binary_sensor.gd_compass_generator_quiet_hours",
        "Generator quiet hours", installed="unverified")
    return d
