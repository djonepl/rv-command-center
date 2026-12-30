"""Equipment API: the truck, the hitched rig, and scale weighings. Everybody may look, adults keep weighings, admins edit specs."""

import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core import audit, files
from rvcc.core.deps import current_user, require_role
from rvcc.core.events import emit
from rvcc.core.models import Role, User, role_at_least
from rvcc.db import get_db

from . import service
from .models import EquipmentFile, EquipmentProfile, Weighing
from .specs import RigSpecs, Source, TruckSpecs

router = APIRouter(prefix="/api/equipment")
Admin, Adult = Depends(require_role(Role.admin)), Depends(require_role(Role.adult))


def bad(code: str, message: str, status: int = 400) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})


async def _done(db: AsyncSession, user: User, action: str, target: str, detail: dict | None = None) -> None:
    audit.record(db, f"equipment.{action}", actor_id=user.id, target=target, detail=detail)
    emit(db, "equipment.updated", {"what": target})
    await db.commit()


@router.get("")
async def everything(request: Request, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    reg = request.app.state.registry
    b = await service.load(db, reg)
    return service.view(b, user.role) | {"mileage": await service.mileage(db, reg, b), "maintenance_on": reg.is_enabled("maintenance")}


@router.get("/levels")
async def levels(request: Request, _: User = Adult, db: AsyncSession = Depends(get_db)) -> dict:
    return await service.tank_levels(db, request.app.state.registry)


# ---- specs ---------------------------------------------------------------------------------
class TruckIn(BaseModel):
    version: int = Field(ge=0)
    specs: TruckSpecs
    sources: dict[str, Source] = Field(default_factory=dict)


class RigIn(BaseModel):
    version: int = Field(ge=0)
    specs: RigSpecs


async def _profile(db: AsyncSession, key: str) -> EquipmentProfile:
    """The row, locked until the change is saved. Made on first use."""
    row = await db.get(EquipmentProfile, key, with_for_update=True)
    if row is None:
        row = EquipmentProfile(id=key, data={}, sources={}, version=0)
        db.add(row)
        try:
            await db.flush()
        except IntegrityError as exc:  # another screen made it at the same moment
            await db.rollback()
            raise bad("version_conflict", "Somebody else changed this first.", 409) from exc
    return row


async def _save(db: AsyncSession, key: str, version: int, data: dict) -> EquipmentProfile:
    row = await _profile(db, key)
    if row.version != version:
        raise bad("version_conflict", "Somebody else changed this first.", 409)
    row.data, row.version = data, version + 1
    return row


@router.put("/truck", status_code=204)
async def save_truck(request: Request, body: TruckIn, user: User = Admin, db: AsyncSession = Depends(get_db)) -> None:
    row = await _save(db, "truck", body.version, body.specs.model_dump(mode="json"))
    row.sources = service.clean_sources(body.specs, body.sources)
    if row.maintenance_id and request.app.state.registry.is_enabled("maintenance"):
        await _sync_maintenance(db, row.maintenance_id, body.specs)
    await _done(db, user, "truck_saved", "truck")


@router.put("/rig", status_code=204)
async def save_rig(body: RigIn, user: User = Admin, db: AsyncSession = Depends(get_db)) -> None:
    await _save(db, "rig", body.version, body.specs.model_dump(mode="json"))
    await _done(db, user, "rig_saved", "rig")


# ---- maintenance ---------------------------------------------------------------------------
class LinkIn(BaseModel):
    vehicle_id: uuid.UUID | None = None
    create: bool = False


async def _sync_maintenance(db: AsyncSession, vehicle_id: uuid.UUID, t: TruckSpecs) -> None:
    from rvcc.modules.maintenance.models import Vehicle

    v = await db.get(Vehicle, vehicle_id)
    if v is not None:
        v.year, v.make, v.model = t.year or v.year, (t.manufacturer or v.make or "")[:60] or None, (t.model or v.model or "")[:60] or None
        emit(db, "maintenance.updated", {"vehicle_id": str(v.id)})


@router.put("/truck/maintenance")
async def link_maintenance(request: Request, body: LinkIn, user: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    """Say which vehicle in Maintenance is the truck, add it there, or (with neither) undo the link. Nothing is deleted."""
    if not request.app.state.registry.is_enabled("maintenance"):
        raise bad("maintenance_off", "Turn on the Maintenance module first.")
    from rvcc.modules.maintenance.models import GENERAL_KIND, Vehicle

    row = await _profile(db, "truck")
    vehicle_id = body.vehicle_id
    if body.create:
        t = service._known(TruckSpecs, row.data)
        name = " ".join(x for x in (t.manufacturer, t.model) if x) or "Truck"
        v = Vehicle(id=uuid.uuid4(), name=name[:120], kind="truck", distance_unit="mi", tracks_hours=False, extra={})
        db.add(v)
        await db.flush()
        vehicle_id = v.id
        audit.record(db, "maintenance.vehicle_add", actor_id=user.id, target=str(v.id), detail={"name": v.name})
    elif vehicle_id is not None:
        v = await db.get(Vehicle, vehicle_id)
        if v is None or v.kind == GENERAL_KIND:
            raise bad("not_found", "That vehicle is not in Maintenance.", 404)
    row.maintenance_id = vehicle_id
    if vehicle_id is not None:
        await _sync_maintenance(db, vehicle_id, service._known(TruckSpecs, row.data))
    await _done(db, user, "truck_linked", "truck", {"vehicle_id": str(vehicle_id) if vehicle_id else None})
    return {"vehicle_id": vehicle_id}


# ---- files ---------------------------------------------------------------------------------
async def _store(request: Request, db: AsyncSession, name: str, *, pdf: bool) -> EquipmentFile:
    data, ct = await files.read(request, pdf=pdf)
    f = EquipmentFile(id=uuid.uuid4(), name=files.clean_name(name, ct, "ticket" if pdf else "truck"), content_type=ct, size=len(data), data=data)
    db.add(f)
    await db.flush()
    return f


async def _drop(db: AsyncSession, file_id: uuid.UUID | None) -> None:
    if file_id is not None and (f := await db.get(EquipmentFile, file_id)) is not None:
        await db.delete(f)


async def _send(db: AsyncSession, file_id: uuid.UUID | None) -> Response:
    row = (await db.execute(select(EquipmentFile.data, EquipmentFile.content_type, EquipmentFile.name).where(EquipmentFile.id == file_id))).first()
    if row is None:
        raise bad("not_found", "There is no file.", 404)
    return files.serve(*row)


@router.get("/truck/photo")
async def truck_photo(_: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> Response:
    row = await db.get(EquipmentProfile, "truck")
    return await _send(db, row.photo_id if row else None)


@router.put("/truck/photo")
async def upload_photo(request: Request, user: User = Admin, db: AsyncSession = Depends(get_db)) -> dict:
    f = await _store(request, db, "truck", pdf=False)
    row = await _profile(db, "truck")
    old, row.photo_id = row.photo_id, f.id
    await db.flush()
    await _drop(db, old)
    await _done(db, user, "photo_saved", "truck", {"bytes": f.size})
    return {"photo_id": f.id}


@router.delete("/truck/photo", status_code=204)
async def delete_photo(user: User = Admin, db: AsyncSession = Depends(get_db)) -> None:
    row = await _profile(db, "truck")
    old, row.photo_id = row.photo_id, None
    await db.flush()
    await _drop(db, old)
    await _done(db, user, "photo_removed", "truck")


# ---- weighings -----------------------------------------------------------------------------
def _lb():
    return Field(None, gt=0, le=200_000)


def _pct():
    return Field(None, ge=0, le=100)


class WeighingIn(BaseModel):
    kind: Literal["hitched", "truck_only"]
    weighed_on: date
    location: str = Field("", max_length=160)
    steer_lb: int | None = _lb()
    drive_lb: int | None = _lb()
    trailer_lb: int | None = _lb()
    gross_lb: int | None = _lb()
    truck_only_lb: int | None = _lb()
    compare_id: uuid.UUID | None = None
    same_load: bool = False
    fresh_pct: float | None = _pct()
    gray_pct: float | None = _pct()
    black_pct: float | None = _pct()
    fuel_pct: float | None = _pct()
    notes: str = Field("", max_length=4000)

    @model_validator(mode="after")
    def _fits(self):
        if not any((self.steer_lb, self.drive_lb, self.trailer_lb, self.gross_lb)):
            raise ValueError("Enter at least one weight from the ticket.")
        if self.kind == "truck_only":
            if self.trailer_lb:
                raise ValueError("A truck-only weighing has no trailer axles.")
            self.truck_only_lb, self.compare_id, self.same_load = None, None, False
        if self.truck_only_lb:
            self.compare_id = None  # the ticket of the same visit wins
        if self.truck_only_lb is None and self.compare_id is None:
            self.same_load = False
        return self


async def _weighing(db: AsyncSession, weighing_id: uuid.UUID) -> Weighing:
    w = await db.get(Weighing, weighing_id)
    if w is None:
        raise bad("not_found", "That weighing is gone.", 404)
    return w


async def _apply(db: AsyncSession, w: Weighing, body: WeighingIn) -> None:
    if body.compare_id is not None:
        other = await db.get(Weighing, body.compare_id)
        if other is None or other.kind != "truck_only" or other.id == w.id:
            raise bad("bad_compare", "Pick a truck-only weighing to compare with.")
    for k, v in body.model_dump().items():
        setattr(w, k, v)


@router.post("/weighings", status_code=201)
async def add_weighing(body: WeighingIn, user: User = Adult, db: AsyncSession = Depends(get_db)) -> dict:
    w = Weighing(id=uuid.uuid4(), created_by=user.id)
    await _apply(db, w, body)
    db.add(w)
    await _done(db, user, "weighing_added", str(w.id))
    return {"id": w.id}


@router.put("/weighings/{weighing_id}", status_code=204)
async def update_weighing(weighing_id: uuid.UUID, body: WeighingIn, user: User = Adult, db: AsyncSession = Depends(get_db)) -> None:
    w = await _weighing(db, weighing_id)
    await _apply(db, w, body)
    if w.kind == "hitched":  # nothing can be compared with it as a truck-only weighing any more
        await db.execute(update(Weighing).where(Weighing.compare_id == w.id).values(compare_id=None, same_load=False))
    await _done(db, user, "weighing_changed", str(w.id))


@router.delete("/weighings/{weighing_id}", status_code=204)
async def delete_weighing(weighing_id: uuid.UUID, user: User = Adult, db: AsyncSession = Depends(get_db)) -> None:
    w = await _weighing(db, weighing_id)
    await db.execute(update(Weighing).where(Weighing.compare_id == w.id).values(compare_id=None, same_load=False))
    ticket = w.ticket_id
    await db.delete(w)
    await db.flush()
    await _drop(db, ticket)
    await _done(db, user, "weighing_deleted", str(weighing_id), {"weighed_on": w.weighed_on.isoformat(), "gross_lb": w.gross_lb})


@router.get("/weighings/{weighing_id}/ticket")
async def ticket(weighing_id: uuid.UUID, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> Response:
    if not role_at_least(user.role, Role.member):  # tickets carry names and plates; wall displays sign in as viewers
        raise bad("forbidden", "Your role does not allow this.", 403)
    return await _send(db, (await _weighing(db, weighing_id)).ticket_id)


@router.put("/weighings/{weighing_id}/ticket")
async def upload_ticket(request: Request, weighing_id: uuid.UUID, name: str = "", user: User = Adult, db: AsyncSession = Depends(get_db)) -> dict:
    """The ticket's picture or PDF as the request body. Replaces an earlier one."""
    w = await _weighing(db, weighing_id)
    f = await _store(request, db, name, pdf=True)
    old, w.ticket_id = w.ticket_id, f.id
    await db.flush()
    await _drop(db, old)
    await _done(db, user, "ticket_saved", str(w.id), {"bytes": f.size})
    return {"ticket_id": f.id}


@router.delete("/weighings/{weighing_id}/ticket", status_code=204)
async def delete_ticket(weighing_id: uuid.UUID, user: User = Adult, db: AsyncSession = Depends(get_db)) -> None:
    w = await _weighing(db, weighing_id)
    old, w.ticket_id = w.ticket_id, None
    await db.flush()
    await _drop(db, old)
    await _done(db, user, "ticket_removed", str(w.id))
