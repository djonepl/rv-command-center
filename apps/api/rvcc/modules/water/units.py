"""Unit conversion for the water meter. Everything is stored in US gallons and US gallons per minute.

The unit always comes from Home Assistant's unit_of_measurement for that reading, so a reading that
already is in gallons is never converted twice. A unit we do not know gives no value (never a guess).
"""

LITERS_PER_GALLON = 3.785411784

_VOLUME = {
    "gal": 1.0, "gallon": 1.0, "gallons": 1.0,
    "l": 1 / LITERS_PER_GALLON, "liter": 1 / LITERS_PER_GALLON, "liters": 1 / LITERS_PER_GALLON,
    "litre": 1 / LITERS_PER_GALLON, "litres": 1 / LITERS_PER_GALLON,
    "ml": 0.001 / LITERS_PER_GALLON,
    "m³": 1000 / LITERS_PER_GALLON, "m3": 1000 / LITERS_PER_GALLON,
    "ft³": 28.316846592 / LITERS_PER_GALLON, "ft3": 28.316846592 / LITERS_PER_GALLON,
}
_TIME = {"min": 1.0, "minute": 1.0, "m": 1.0, "h": 1 / 60, "hr": 1 / 60, "hour": 1 / 60, "s": 60.0, "sec": 60.0, "second": 60.0}


def _clean(unit: str | None) -> str:
    return (unit or "").strip().lower().replace(" ", "")


def volume_factor(unit: str | None) -> float | None:
    return _VOLUME.get(_clean(unit))


def flow_factor(unit: str | None) -> float | None:
    u = _clean(unit)
    if u == "gpm":
        return 1.0
    if u == "lpm":
        return 1 / LITERS_PER_GALLON
    volume, slash, per = u.partition("/")
    if not slash or volume not in _VOLUME or per not in _TIME:
        return None
    return _VOLUME[volume] * _TIME[per]


def to_gallons(value: float | None, unit: str | None) -> float | None:
    f = volume_factor(unit)
    return None if value is None or f is None else value * f


def to_gpm(value: float | None, unit: str | None) -> float | None:
    f = flow_factor(unit)
    return None if value is None or f is None else value * f
