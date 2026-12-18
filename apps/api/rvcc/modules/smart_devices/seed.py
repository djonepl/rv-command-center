"""The devices Lukas installed on 2026-12-18 (Matter over Thread through a Home Assistant Connect ZBT-2).

Only the starting configuration: every one of them can be edited or removed in the app, and more
devices of any brand are added there (Settings › Smart devices or the floor plan's Add device).
None is placed on the floor plan: positions are only set by a person.
"""

IKEA = {"manufacturer": "IKEA", "integration": "Matter"}


def _climate(key: str, name: str, room: str, base: str) -> dict:
    return {
        "key": key, "name": name, "room": room, "device_type": "climate", "model": "TIMMERFLOTTE", **IKEA,
        "entities": {
            "temperature": f"sensor.{base}_temperature", "humidity": f"sensor.{base}_humidity",
            "battery": f"sensor.{base}_battery", "battery_low": f"binary_sensor.{base}_battery",
            "battery_voltage": f"sensor.{base}_battery_voltage", "battery_type": f"sensor.{base}_battery_type",
            "battery_quantity": f"sensor.{base}_battery_quantity", "firmware": f"update.{base}_firmware",
            "identify": [f"button.{base}_identify_1", f"button.{base}_identify_2"],
        },
    }


def _battery(base: str) -> dict:
    return {"battery": f"sensor.{base}_battery", "battery_low": f"binary_sensor.{base}_battery"}


INITIAL_DEVICES: list[dict] = [
    _climate("master_bedroom_climate", "Master Bedroom", "Master Bedroom", "bedroom_master_bedroom_temperature"),
    _climate("bunk_room_climate", "Bunk Room", "Bunk Room", "bunk_room_bunk_room_temperature"),
    {"key": "kitchen_cabinet_leak", "name": "Kitchen Cabinet", "room": "Kitchen", "device_type": "leak", "model": "",
     **IKEA, "entities": {"leak": "binary_sensor.kitchen_kitchen_cabinet_water_leak", **_battery("kitchen_kitchen_cabinet")},
     "config": {"spoken_location": "under the kitchen cabinet"}},
    {"key": "master_bathroom_sink_leak", "name": "Master Bathroom Sink", "room": "Master Bathroom", "device_type": "leak",
     "model": "", **IKEA,
     "entities": {"leak": "binary_sensor.master_bathroom_master_bathroom_sink_water_leak",
                  **_battery("master_bathroom_master_bathroom_sink")},
     "config": {"spoken_location": "under the master bathroom sink"}},
    {"key": "outside_kitchen_hatch", "name": "Outside Kitchen Hatch", "room": "Exterior", "device_type": "hatch",
     "model": "", **IKEA, "entities": {"contact": "binary_sensor.outside_outside_kitchen", **_battery("outside_outside_kitchen")}},
]

# The KAJPLATS RGB desk lamp joins the lighting registry (Compass module settings) as a color light.
DESK_LAMP = {
    "key": "desk_lamp", "kind": "color_light", "entity_id": "light.bedroom_desk_lamp", "name": "Desk Lamp",
    "room": "Master Bedroom", "source": "ha", "manufacturer": "IKEA", "model": "KAJPLATS RGB", "integration": "Matter",
    "icon": "bulb", "power_on_entity": "number.bedroom_desk_lamp_power_on_color_temperature",
}
