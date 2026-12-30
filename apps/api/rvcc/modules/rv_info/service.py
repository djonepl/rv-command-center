"""Reading and putting together everything the Equipment pages and Atlas show."""

import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core.models import Role, role_at_least

from . import rig
from .models import EquipmentProfile, Weighing
from .specs import NUMBERS, PRIVATE, RigSpecs, RvInfoSettings, TruckSpecs


@dataclass
class Bundle:
    rv: RvInfoSettings
    truck: TruckSpecs
    truck_sources: dict[str, str]
    truck_row: EquipmentProfile | None
    rig: RigSpecs
    rig_row: EquipmentProfile | None
    weighings: list[Weighing]  # newest first
    analyses: dict[uuid.UUID, dict[str, Any]] = field(default_factory=dict)

    def last(self, kind: str) -> Weighing | None:
        return next((w for w in self.weighings if w.kind == kind), None)

    def truck_alone(self) -> tuple[dict, Weighing] | None:
        """The newest weight of the truck without the RV, from whichever ticket has one."""
        return next(((a["truck_only"], w) for w in self.weighings if (a := self.analyses[w.id])["truck_only"] and
                     (w.kind == "truck_only" or w.truck_only_lb is not None)), None)

    def last_with(self, what: str) -> tuple[dict, Weighing] | None:
        return next(((v, w) for w in self.weighings if w.kind == "hitched" and (v := self.analyses[w.id][what])), None)


def rv_specs(registry) -> RvInfoSettings:
    return RvInfoSettings.model_validate(registry.settings_for("rv_info"))


def _known(model, data: dict) -> Any:
    """Stored values, without keys another version wrote."""
    return model.model_validate({k: v for k, v in (data or {}).items() if k in model.model_fields})


async def load(session: AsyncSession, registry) -> Bundle:
    truck, rig_row = await session.get(EquipmentProfile, "truck"), await session.get(EquipmentProfile, "rig")
    rows = list((await session.execute(select(Weighing).order_by(Weighing.weighed_on.desc(), Weighing.created_at.desc()))).scalars())
    b = Bundle(rv_specs(registry), _known(TruckSpecs, truck.data if truck else {}), dict(truck.sources) if truck else {}, truck,
               _known(RigSpecs, rig_row.data if rig_row else {}), rig_row, rows)
    by_id, ratings = {w.id: w for w in rows}, rig.Ratings(b.truck, b.truck_sources, b.rv)
    b.analyses = {w.id: rig.analyse(w, by_id.get(w.compare_id), ratings) for w in rows}
    return b


async def mileage(session: AsyncSession, registry, b: Bundle) -> dict[str, Any] | None:
    """The truck's odometer, which the maintenance module keeps."""
    if b.truck_row is None or b.truck_row.maintenance_id is None or not registry.is_enabled("maintenance"):
        return None
    from rvcc.modules.maintenance.models import Vehicle

    v = await session.get(Vehicle, b.truck_row.maintenance_id)
    if v is None:
        return None
    return {"vehicle_id": str(v.id), "name": v.name, "odometer": v.odometer, "unit": v.distance_unit, "on": v.meters_on}


async def tank_levels(session: AsyncSession, registry) -> dict[str, float | None]:
    """The tank levels right now, to fill in on a new weighing. Unknown stays None."""
    out: dict[str, float | None] = {"fresh_pct": None, "gray_pct": None, "black_pct": None}
    if not registry.is_enabled("compass"):
        return out
    from rvcc.modules import compass

    snap = await compass.snapshot(session, registry, "admin")
    if snap["connection"]["state"] != "connected":
        return out
    for key, kind in (("fresh_pct", "fresh"), ("gray_pct", "grey"), ("black_pct", "black")):
        levels = [v.get("value") for v in snap["devices"] if v["kind"] == "holding_tank" and v.get("tank_type") == kind]
        if levels and None not in levels:
            out[key] = round(sum(levels) / len(levels))
    return out


def weighing_view(w: Weighing, analysis: dict) -> dict[str, Any]:
    keys = ("id", "kind", "weighed_on", "location", "steer_lb", "drive_lb", "trailer_lb", "gross_lb", "truck_only_lb", "compare_id", "same_load",
            "fresh_pct", "gray_pct", "black_pct", "fuel_pct", "notes", "ticket_id")
    return {k: getattr(w, k) for k in keys} | {"analysis": analysis}


def view(b: Bundle, role: str) -> dict[str, Any]:
    truck, private = b.truck.model_dump(), role_at_least(role, Role.adult)
    if not private:
        truck |= dict.fromkeys(PRIVATE)
    row, rr = b.truck_row, b.rig_row
    return {
        "rv": b.rv,
        "truck": {"specs": truck, "sources": b.truck_sources, "version": row.version if row else 0, "private_hidden": not private,
                  "photo_id": row.photo_id if row else None, "maintenance_id": row.maintenance_id if row else None},
        "rig": {"specs": b.rig, "version": rr.version if rr else 0},
        "weighings": [weighing_view(w, b.analyses[w.id]) for w in b.weighings],
        "water": rig.fresh_water(b.rv, None),
    }


def clean_sources(specs: TruckSpecs, sources: dict[str, str]) -> dict[str, str]:
    """A source belongs to a number that is filled in."""
    return {k: v for k, v in sources.items() if k in NUMBERS and getattr(specs, k) is not None}
