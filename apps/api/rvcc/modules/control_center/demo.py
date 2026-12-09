"""Sample equipment for demo mode. Generic names; edit or delete them in Equipment settings."""

DEMO_EQUIPMENT = [
    {"id": "house-battery", "name": "House battery", "kind": "battery", "config": {"warn_below": 30, "critical_below": 15}},
    {"id": "solar", "name": "Solar", "kind": "power", "config": {"role": "solar"}},
    {"id": "shore-power", "name": "Shore power", "kind": "power", "config": {"role": "shore"}},
    {"id": "ac-loads", "name": "AC loads", "kind": "power", "config": {"role": "load"}},
    {"id": "inverter-state", "name": "Inverter", "kind": "status", "module": "power", "config": {}},
    {"id": "fresh-water", "name": "Fresh water", "kind": "tank",
     "config": {"tank_type": "fresh", "capacity": 80, "capacity_unit": "gal", "warn_below": 20}},
    {"id": "gray-water", "name": "Gray water", "kind": "tank",
     "config": {"tank_type": "gray", "capacity": 70, "capacity_unit": "gal", "warn_above": 80}},
    {"id": "black-water", "name": "Black water", "kind": "tank",
     "config": {"tank_type": "black", "capacity": 45, "capacity_unit": "gal", "warn_above": 75, "critical_above": 90}},
    {"id": "propane", "name": "Propane", "kind": "tank",
     "config": {"tank_type": "propane", "warn_below": 25}},
    {"id": "indoor-temp", "name": "Indoor", "kind": "temperature", "config": {"place": "Indoor", "warn_above": 32}},
    {"id": "indoor-humidity", "name": "Indoor humidity", "kind": "humidity", "config": {"place": "Indoor", "warn_above": 65}},
    {"id": "fridge-temp", "name": "Fridge", "kind": "temperature", "config": {"place": "Fridge", "warn_above": 5}},
    {"id": "water-leak", "name": "Water leak (under sink)", "kind": "leak", "config": {"alert_when": True}},
    {"id": "entry-door", "name": "Entry door", "kind": "door", "config": {"alert_when": True}},
]
