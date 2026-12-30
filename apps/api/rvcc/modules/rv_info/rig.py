"""What a scale weighing says about the ratings. Pure functions, pounds.

Rules:
- Something that is not known is None, with the reason in words. Never 0.
- The pin weight is only calculated from a truck-only weight that somebody confirmed was taken with the same load.
- Nothing here ever says that the rig is safe. It says which entered ratings are exceeded and what could not be checked.
"""

from dataclasses import dataclass
from typing import Any

from .specs import RvInfoSettings, TruckSpecs

WATER_LB_PER_GAL = 8.34
CLOSE_PCT = 95  # from here on a rating is nearly used up
FUEL_APART = 10  # percentage points of fuel between two weighings that make them a different load
ROUNDING_LB = 60  # scales print each figure rounded to 20 lb


@dataclass(frozen=True)
class Ratings:
    truck: TruckSpecs
    sources: dict[str, str]
    rv: RvInfoSettings

    def of(self, key: str) -> tuple[float | None, str | None]:
        if key.startswith("rv."):
            return getattr(self.rv, key[3:]) or None, "label" if self.rv.ratings_from_label else "published" if key == "rv.gvwr_lb" else None
        return getattr(self.truck, key), self.sources.get(key)


# key, label, which weight, which rating, what the rating is called when it is missing
CHECKS = (
    ("truck_gvwr", "Truck GVWR", "truck", "gvwr_lb", "the truck's GVWR"),
    ("front_axle", "Front axle", "steer", "gawr_front_lb", "the front GAWR"),
    ("rear_axle", "Rear axle", "drive", "gawr_rear_lb", "the rear GAWR"),
    ("gcwr", "Combined weight (GCWR)", "gross", "gcwr_lb", "the truck's GCWR"),
    ("trailer_gvwr", "Trailer GVWR", "trailer", "rv.gvwr_lb", "the RV's GVWR"),
    ("trailer_axles", "Trailer axles", "trailer_axles", "rv.axle_rating_lb", "the RV's axle rating"),
    ("towing", "Truck's fifth-wheel towing capacity", "trailer", "max_fifth_wheel_lb", "the truck's fifth-wheel towing capacity"),
    ("hitch", "Hitch weight rating", "trailer", "hitch_rating_lb", "the hitch weight rating"),
    ("hitch_vertical", "Hitch vertical load", "pin", "hitch_vertical_lb", "the hitch's maximum vertical load"),
)
TRUCK_CHECKS = ("truck_gvwr", "front_axle", "rear_axle")
_MISSING = {"truck": "the steer and drive axle weights", "steer": "the steer axle weight", "drive": "the drive axle weight",
            "gross": "the combined weight", "trailer_axles": "the trailer axle weight", "trailer": "a truck-only weight with the same load",
            "pin": "a truck-only weight with the same load"}


def _value(lb: float | None, source: str) -> dict | None:
    return None if lb is None else {"lb": round(lb), "source": source}


def analyse(w: Any, other: Any | None, r: Ratings) -> dict[str, Any]:
    """w: the weighing. other: the truck-only weighing it is compared with, if any."""
    notes: list[str] = []
    axles = [x for x in (w.steer_lb, w.drive_lb, w.trailer_lb) if x is not None]
    truck_only = w.kind == "truck_only"
    complete = len(axles) == (2 if truck_only else 3)
    total = _value(w.gross_lb, "measured") or (_value(sum(axles), "calculated") if complete else None)
    if w.gross_lb is not None and axles and (sum(axles) > w.gross_lb + ROUNDING_LB or complete and sum(axles) < w.gross_lb - ROUNDING_LB):
        notes.append(f"The axles add up to {sum(axles):,} lb, but the total says {w.gross_lb:,} lb. Check the ticket.")
    both = w.steer_lb is not None and w.drive_lb is not None
    truck = _value(w.steer_lb + w.drive_lb, "calculated") if both else total if truck_only else None
    pin = trailer = alone = None
    problem = None
    if truck_only:
        alone = total or truck
    else:
        alone_lb, problem, more = _truck_only(w, other)
        notes += more
        alone = _value(alone_lb, "measured")
        if problem is None and alone_lb is not None:
            if truck is None:
                problem = "The steer and drive axle weights are needed for the pin weight."
            elif truck["lb"] <= alone_lb:
                problem = "The truck weighed no more with the RV hitched than without it, so these two weighings don't belong together."
            else:
                pin = _value(truck["lb"] - alone_lb, "calculated")
                weight = pin["lb"] + w.trailer_lb if w.trailer_lb is not None else total["lb"] - alone_lb if total else None
                trailer = _value(weight, "calculated")
    pin_pct = round(100 * pin["lb"] / trailer["lb"], 1) if pin and trailer else None
    if pin_pct is not None and not 10 <= pin_pct <= 35:
        notes.append(f"A pin weight of {pin_pct:g}% of the trailer is unusual for a fifth wheel. Check both tickets.")
    weights = {"truck": truck, "steer": _value(w.steer_lb, "measured"), "drive": _value(w.drive_lb, "measured"), "gross": total,
               "trailer_axles": _value(w.trailer_lb, "measured"), "trailer": trailer, "pin": pin}
    checks = [_check(c, weights, r) for c in CHECKS if not truck_only or c[0] in TRUCK_CHECKS]
    count = {s: sum(c["status"] == s for c in checks) for s in ("exceeded", "close", "ok", "unknown")}
    return {"total": total, "truck": truck, "truck_only": alone, "pin": pin, "pin_pct": pin_pct, "pin_problem": problem, "trailer": trailer,
            "notes": notes, "checks": checks, "count": count}


def _truck_only(w: Any, other: Any | None) -> tuple[int | None, str | None, list[str]]:
    """(the truck's weight without the RV, why it can't be used, remarks)"""
    notes: list[str] = []
    if w.truck_only_lb is not None:
        lb = w.truck_only_lb
    elif other is not None:
        lb = other.gross_lb if other.gross_lb is not None else other.steer_lb + other.drive_lb if None not in (other.steer_lb, other.drive_lb) else None
        if lb is None:
            return None, "The truck-only weighing has no total weight.", notes
        if w.fuel_pct is not None and other.fuel_pct is not None:
            if abs(w.fuel_pct - other.fuel_pct) > FUEL_APART:
                return lb, (f"The truck had {other.fuel_pct:g}% fuel in the truck-only weighing and {w.fuel_pct:g}% when hitched, "
                            "so the two can't be compared."), notes
        else:
            notes.append("The fuel level is not entered on both weighings, so the pin weight relies on the same load being confirmed.")
        days = abs((w.weighed_on - other.weighed_on).days)
        if days > 7:
            notes.append(f"The two weighings are {days} days apart.")
    else:
        return None, "The pin weight needs a truck-only weighing with the same fuel, passengers and cargo.", notes
    if not w.same_load:
        return lb, "Nobody confirmed that the truck carried the same fuel, passengers and cargo in both weighings.", notes
    return lb, None, notes


def _check(c: tuple, weights: dict[str, dict | None], r: Ratings) -> dict[str, Any]:
    key, label, what, rating, name = c
    actual, (limit, limit_source) = weights[what], r.of(rating)
    missing = [] if limit is not None else [name]
    note = None
    if actual is None:
        missing.append(_MISSING[what])
        axles = weights["trailer_axles"]
        if what == "trailer" and axles and limit is not None and axles["lb"] > limit:  # more than its axles is certain
            actual, missing, note = axles, [], "The trailer's axles alone are over it, without the pin weight."
    out = {"key": key, "label": label, "actual": actual, "limit": limit, "limit_source": limit_source, "remaining": None, "percent": None,
           "status": "unknown", "missing": missing, "note": note}
    if actual is not None and limit is not None:
        pct = 100 * actual["lb"] / limit
        out |= {"remaining": round(limit - actual["lb"]), "percent": round(pct, 1),
                "status": "exceeded" if actual["lb"] > limit else "close" if pct >= CLOSE_PCT else "ok"}
    return out


def fresh_water(rv: RvInfoSettings, level_pct: float | None) -> dict[str, Any] | None:
    """What a full freshwater tank weighs, and what filling it from the level now would add."""
    if not rv.fresh_gal:
        return None
    full = rv.fresh_gal * WATER_LB_PER_GAL
    return {"gallons": rv.fresh_gal, "full_lb": round(full), "level_pct": level_pct,
            "to_fill_lb": None if level_pct is None else round(full * (100 - level_pct) / 100)}
