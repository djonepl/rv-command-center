"""Maintenance: vehicles, scheduled maintenance items, a service log and due/overdue reminders.

Everything is entered by the owner: vehicles (RV, tow car, trailer, generator, ...), and items
that repeat by time (days/weeks/months/years), distance (the vehicle's miles or km) and/or
engine hours, whichever comes first. Logging a service resets the items it covered.
General reminders that belong to no vehicle (water softener, water filters, cleaning the
roof vents...) live in one built-in "Reminders" list and repeat by time.

Reminders show on the Maintenance page, a dashboard and wall display card, and (optionally)
as Control Center alerts. Status changes are emitted as maintenance.due_soon,
maintenance.overdue and maintenance.ok events with a ready-made message, and
GET /api/maintenance/reminders returns the current list, so a notification hook
(for example Home Assistant) can be added without changing this module.
"""

import logging
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core import audit, files
from rvcc.core.contract import CardSpec, JobContext, JobSpec, ModuleManifest, NavEntry
from rvcc.core.deps import current_user, require_role
from rvcc.core.events import emit
from rvcc.core.models import Role, User
from rvcc.db import db as database
from rvcc.db import get_db

from . import schedule
from .models import GENERAL_KIND, GENERAL_NAME, Document, Item, Reading, Service, ServiceItem, Vehicle
from .service import ItemState, MaintenanceSettings, attention, event_payload, is_general, refresh, snapshot

log = logging.getLogger("rvcc.maintenance")

KINDS = ("rv", "car", "truck", "trailer", "motorcycle", "boat", "generator", "other")


def settings_of(request: Request) -> MaintenanceSettings:
    return MaintenanceSettings.model_validate(request.app.state.registry.settings_for("maintenance"))


def bad(code: str, message: str) -> HTTPException:
    return HTTPException(400, detail={"code": code, "message": message})


# ---- background job ------------------------------------------------------------------------
async def run_job(ctx: JobContext) -> None:
    """Re-check every item (dates move on by themselves) and announce what became due."""
    s = MaintenanceSettings.model_validate(ctx.settings)
    async with database.session() as session:
        try:
            if await refresh(session, s):
                emit(session, "maintenance.updated", {})
            await session.commit()
        except Exception:  # noqa: BLE001 - logged; the next run tries again
            await session.rollback()
            log.exception("maintenance check failed")


# ---- API models ----------------------------------------------------------------------------
class VehicleIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: str = Field("other", min_length=1, max_length=24)
    year: int | None = Field(None, ge=1900, le=2100)
    make: str | None = Field(None, max_length=60)
    model: str | None = Field(None, max_length=60)
    identifier: str | None = Field(None, max_length=60)
    distance_unit: str | None = Field(None, pattern="^(mi|km)$")
    tracks_hours: bool = False
    notes: str = Field("", max_length=4000)
    sort_order: int = 0


class DoneIn(BaseModel):
    performed_on: date | None = None  # today when left out
    notes: str = Field("", max_length=4000)


class ItemIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    notes: str = Field("", max_length=4000)
    every_time: int | None = Field(None, ge=1, le=10_000)
    time_unit: str = Field("months", pattern="^(days|weeks|months|years)$")
    every_distance: float | None = Field(None, gt=0, le=10_000_000)
    every_hours: float | None = Field(None, gt=0, le=1_000_000)
    remind_days: int | None = Field(None, ge=0, le=365)
    remind_distance: float | None = Field(None, ge=0, le=100_000)
    remind_hours: float | None = Field(None, ge=0, le=10_000)
    baseline_on: date | None = None
    baseline_odometer: float | None = Field(None, ge=0)
    baseline_hours: float | None = Field(None, ge=0)
    active: bool = True
    sort_order: int = 0

    @model_validator(mode="after")
    def _some_interval(self):
        if not (self.every_time or self.every_distance or self.every_hours):
            raise ValueError("Give at least one interval: time, distance or engine hours.")
        return self


class ReadingIn(BaseModel):
    read_on: date | None = None  # today when left out
    odometer: float | None = Field(None, ge=0)
    engine_hours: float | None = Field(None, ge=0)

    @model_validator(mode="after")
    def _something(self):
        if self.odometer is None and self.engine_hours is None:
            raise ValueError("Enter the odometer, the engine hours, or both.")
        return self


class ServiceIn(BaseModel):
    performed_on: date
    title: str = Field("", max_length=160)  # defaults to the names of the items covered
    item_ids: list[uuid.UUID] = Field(default_factory=list, max_length=100)
    odometer: float | None = Field(None, ge=0)
    engine_hours: float | None = Field(None, ge=0)
    performed_by: str | None = Field(None, max_length=120)
    cost: Decimal | None = Field(None, ge=0, le=Decimal("99999999.99"), decimal_places=2)
    notes: str = Field("", max_length=4000)


class DueOut(BaseModel):
    status: str
    detail: str
    due_on: date | None
    days_left: int | None
    due_odometer: float | None
    distance_left: float | None
    due_hours: float | None
    hours_left: float | None
    estimated_on: date | None
    reasons: list[str]
    missing: list[str]


class ItemOut(ItemIn):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    vehicle_id: uuid.UUID
    last_done_on: date | None
    last_done_odometer: float | None
    last_done_hours: float | None
    due: DueOut


class VehicleOut(VehicleIn):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    odometer: float | None
    engine_hours: float | None
    meters_on: date | None
    distance_per_day: float | None
    hours_per_day: float | None
    demo: bool
    status: str  # worst status of its items
    items: list[ItemOut]


class ReminderOut(BaseModel):
    item_id: uuid.UUID
    item: str
    vehicle_id: uuid.UUID
    vehicle: str
    general: bool  # a general reminder, not tied to a vehicle
    status: str
    detail: str
    message: str
    due_on: date | None
    days_left: int | None
    distance_left: float | None
    distance_unit: str | None
    hours_left: float | None
    estimated_on: date | None


class ServiceOut(BaseModel):
    id: uuid.UUID
    vehicle_id: uuid.UUID
    vehicle: str
    performed_on: date
    title: str
    odometer: float | None
    engine_hours: float | None
    performed_by: str | None
    cost: Decimal | None
    notes: str
    items: list[dict[str, Any]]  # [{"id", "name"}]


def item_out(st: ItemState) -> ItemOut:
    d = st.due
    return ItemOut(
        **ItemIn.model_validate(st.item, from_attributes=True).model_dump(), id=st.item.id, vehicle_id=st.item.vehicle_id,
        last_done_on=st.done.on, last_done_odometer=st.done.odometer, last_done_hours=st.done.hours,
        due=DueOut(status=d.status, detail=st.detail, due_on=d.due_on, days_left=d.days_left, due_odometer=d.due_odometer,
                   distance_left=d.distance_left, due_hours=d.due_hours, hours_left=d.hours_left,
                   estimated_on=d.estimated_on, reasons=d.reasons, missing=d.missing),
    )


def reminder_out(st: ItemState) -> ReminderOut:
    p = event_payload(st)
    return ReminderOut(**{k: v for k, v in p.items() if k not in ("due_on",)}, due_on=st.due.due_on,
                       estimated_on=st.due.estimated_on)


router = APIRouter(prefix="/api/maintenance", tags=["maintenance"])
Adult = Depends(require_role(Role.adult))


@router.get("/overview")
async def overview(request: Request, _: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Vehicles with their items and due status, plus the items that need attention."""
    s = settings_of(request)
    snap = await snapshot(db, s)
    vehicles, general = [], None
    for v in snap.vehicles:
        states = snap.items.get(v.id, [])
        worst = max((st.due.status for st in states), key=schedule.STATUS_RANK.__getitem__, default="ok")
        m = snap.meters[v.id]
        out = VehicleOut(
            **VehicleIn.model_validate(v, from_attributes=True).model_dump(), id=v.id, odometer=v.odometer,
            engine_hours=v.engine_hours, meters_on=v.meters_on,
            distance_per_day=round(m.distance_per_day, 1) if m.distance_per_day else None,
            hours_per_day=round(m.hours_per_day, 2) if m.hours_per_day else None,
            demo=bool((v.extra or {}).get("demo")), status=worst if worst in ("overdue", "due_soon") else "ok",
            items=[item_out(st) for st in states])
        if is_general(v):
            general = general or out  # only one is ever made; ignore any stray copy
        else:
            vehicles.append(out)
    need = attention(snap)
    return {
        "vehicles": vehicles,
        "general": general,  # the general reminders list, or null until the first reminder is added
        "attention": [reminder_out(st) for st in need],
        "counts": {"overdue": sum(st.due.status == "overdue" for st in need),
                   "due_soon": sum(st.due.status == "due_soon" for st in need),
                   "items": sum(1 for st in snap.all() if st.due.status != "inactive"),
                   "unknown": sum(st.due.status == "unknown" for st in snap.all())},
        "next": [reminder_out(st) for st in sorted(
            (st for st in snap.all() if st.due.status == "ok" and st.due.estimated_on),
            key=lambda st: st.due.estimated_on)[:3]],
        "kinds": KINDS,
    }


@router.get("/reminders", response_model=list[ReminderOut])
async def reminders(request: Request, level: str = Query("due_soon", pattern="^(overdue|due_soon)$"),
                    _: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Items due soon or overdue, worst first. Small and stable, for notification hooks."""
    return [reminder_out(st) for st in attention(await snapshot(db, settings_of(request)), level)]


async def _vehicle(db: AsyncSession, vehicle_id: uuid.UUID) -> Vehicle:
    v = await db.get(Vehicle, vehicle_id)
    if v is None:
        raise HTTPException(404, detail={"code": "not_found", "message": "Vehicle not found."})
    return v


async def _real_vehicle(db: AsyncSession, vehicle_id: uuid.UUID) -> Vehicle:
    """A vehicle, not the general reminders list (which has no vehicle details to edit)."""
    v = await _vehicle(db, vehicle_id)
    if is_general(v):
        raise bad("general_list", "This is the general reminders list, not a vehicle. Edit or delete its reminders instead.")
    return v


def _no_reserved_kind(body: VehicleIn) -> None:
    if body.kind.strip().lower() == GENERAL_KIND:
        raise bad("reserved_kind", f'"{GENERAL_KIND}" is used for general reminders. Pick another type.')


async def _general(db: AsyncSession) -> Vehicle:
    """The general reminders list, made on first use."""
    v = (await db.execute(select(Vehicle).where(Vehicle.kind == GENERAL_KIND).order_by(Vehicle.created_at).limit(1))
         ).scalar_one_or_none()
    if v is None:
        v = Vehicle(id=uuid.uuid4(), name=GENERAL_NAME, kind=GENERAL_KIND, distance_unit=None, tracks_hours=False,
                    sort_order=-1, extra={})
        db.add(v)
        await db.flush()
    return v


async def _item(db: AsyncSession, item_id: uuid.UUID) -> Item:
    it = await db.get(Item, item_id)
    if it is None:
        raise HTTPException(404, detail={"code": "not_found", "message": "Maintenance item not found."})
    return it


def _check_item_fits(v: Vehicle, body: ItemIn) -> None:
    if (body.every_distance or body.baseline_odometer is not None) and not v.distance_unit:
        raise bad("no_odometer", f"{v.name} has no odometer. Set its distance unit first, or use a time interval.")
    if (body.every_hours or body.baseline_hours is not None) and not v.tracks_hours:
        raise bad("no_hours", f"{v.name} does not track engine hours. Turn that on first, or use another interval.")


def _raise_meters(v: Vehicle, on: date, odometer: float | None, hours: float | None) -> None:
    """Meters only go up: a newer, higher reading replaces the current one."""
    if odometer is not None and (v.odometer is None or odometer >= v.odometer):
        v.odometer = odometer
    if hours is not None and (v.engine_hours is None or hours >= v.engine_hours):
        v.engine_hours = hours
    if (odometer is not None or hours is not None) and (v.meters_on is None or on >= v.meters_on):
        v.meters_on = on


async def _changed(db: AsyncSession, request: Request, what: dict) -> None:
    await refresh(db, settings_of(request))
    emit(db, "maintenance.updated", what)
    await db.commit()


# ---- vehicles ------------------------------------------------------------------------------
@router.post("/vehicles", status_code=201)
async def add_vehicle(request: Request, body: VehicleIn, user: User = Adult, db: AsyncSession = Depends(get_db)) -> dict:
    _no_reserved_kind(body)
    v = Vehicle(id=uuid.uuid4(), **body.model_dump(), extra={})
    db.add(v)
    audit.record(db, "maintenance.vehicle_add", actor_id=user.id, target=str(v.id), detail={"name": v.name})
    await _changed(db, request, {"vehicle_id": str(v.id)})
    return {"id": str(v.id)}


@router.put("/vehicles/{vehicle_id}", status_code=204)
async def update_vehicle(request: Request, vehicle_id: uuid.UUID, body: VehicleIn, user: User = Adult,
                         db: AsyncSession = Depends(get_db)) -> None:
    _no_reserved_kind(body)
    v = await _real_vehicle(db, vehicle_id)
    items = (await db.execute(select(Item).where(Item.vehicle_id == v.id))).scalars().all()
    if not body.distance_unit and any(i.every_distance for i in items):
        raise bad("odometer_in_use", "Some items repeat by distance. Change or delete them before removing the odometer.")
    if not body.tracks_hours and any(i.every_hours for i in items):
        raise bad("hours_in_use", "Some items repeat by engine hours. Change or delete them before turning hours off.")
    for k, val in body.model_dump().items():
        setattr(v, k, val)
    audit.record(db, "maintenance.vehicle_update", actor_id=user.id, target=str(v.id))
    await _changed(db, request, {"vehicle_id": str(v.id)})


@router.delete("/vehicles/{vehicle_id}", status_code=204)
async def delete_vehicle(request: Request, vehicle_id: uuid.UUID, user: User = Adult,
                         db: AsyncSession = Depends(get_db)) -> None:
    v = await _real_vehicle(db, vehicle_id)
    await db.delete(v)
    audit.record(db, "maintenance.vehicle_delete", actor_id=user.id, target=str(vehicle_id), detail={"name": v.name})
    await _changed(db, request, {"vehicle_id": str(vehicle_id)})


@router.post("/vehicles/{vehicle_id}/readings", status_code=204)
async def add_reading(request: Request, vehicle_id: uuid.UUID, body: ReadingIn,
                      user: User = Depends(require_role(Role.member)), db: AsyncSession = Depends(get_db)) -> None:
    """Update the odometer and/or hour meter. Anyone from member up can do this."""
    v = await _real_vehicle(db, vehicle_id)
    if body.odometer is not None and not v.distance_unit:
        raise bad("no_odometer", f"{v.name} has no odometer.")
    if body.engine_hours is not None and not v.tracks_hours:
        raise bad("no_hours", f"{v.name} does not track engine hours.")
    on = body.read_on or date.today()
    if body.odometer is not None and v.odometer is not None and body.odometer < v.odometer and on >= (v.meters_on or on):
        raise bad("odometer_backwards", f"The odometer was already {v.odometer:g} {v.distance_unit}. "
                                        "Correct an older entry in the service log instead.")
    db.add(Reading(vehicle_id=v.id, read_on=on, odometer=body.odometer, engine_hours=body.engine_hours, source="manual"))
    _raise_meters(v, on, body.odometer, body.engine_hours)
    audit.record(db, "maintenance.reading", actor_id=user.id, target=str(v.id))
    await _changed(db, request, {"vehicle_id": str(v.id)})


# ---- items ---------------------------------------------------------------------------------
@router.post("/vehicles/{vehicle_id}/items", status_code=201)
async def add_item(request: Request, vehicle_id: uuid.UUID, body: ItemIn, user: User = Adult,
                   db: AsyncSession = Depends(get_db)) -> dict:
    v = await _vehicle(db, vehicle_id)
    _check_item_fits(v, body)
    it = Item(id=uuid.uuid4(), vehicle_id=v.id, **body.model_dump(), last_status="unknown", status_detail="")
    db.add(it)
    audit.record(db, "maintenance.item_add", actor_id=user.id, target=str(it.id), detail={"name": it.name})
    await _changed(db, request, {"item_id": str(it.id)})
    return {"id": str(it.id)}


@router.put("/items/{item_id}", status_code=204)
async def update_item(request: Request, item_id: uuid.UUID, body: ItemIn, user: User = Adult,
                      db: AsyncSession = Depends(get_db)) -> None:
    it = await _item(db, item_id)
    _check_item_fits(await _vehicle(db, it.vehicle_id), body)
    for k, val in body.model_dump().items():
        setattr(it, k, val)
    audit.record(db, "maintenance.item_update", actor_id=user.id, target=str(it.id))
    await _changed(db, request, {"item_id": str(it.id)})


@router.delete("/items/{item_id}", status_code=204)
async def delete_item(request: Request, item_id: uuid.UUID, user: User = Adult, db: AsyncSession = Depends(get_db)) -> None:
    it = await _item(db, item_id)
    await db.delete(it)
    audit.record(db, "maintenance.item_delete", actor_id=user.id, target=str(item_id), detail={"name": it.name})
    await _changed(db, request, {"item_id": str(item_id)})


@router.post("/general/items", status_code=201)
async def add_general_item(request: Request, body: ItemIn, user: User = Adult, db: AsyncSession = Depends(get_db)) -> dict:
    """Add a general reminder that belongs to no vehicle, e.g. water softener salt every 4 weeks."""
    v = await _general(db)
    _check_item_fits(v, body)
    it = Item(id=uuid.uuid4(), vehicle_id=v.id, **body.model_dump(), last_status="unknown", status_detail="")
    db.add(it)
    audit.record(db, "maintenance.item_add", actor_id=user.id, target=str(it.id), detail={"name": it.name, "general": True})
    await _changed(db, request, {"item_id": str(it.id)})
    return {"id": str(it.id), "list_id": str(v.id)}


@router.post("/items/{item_id}/done", status_code=201)
async def mark_done(request: Request, item_id: uuid.UUID, body: DoneIn | None = None, user: User = Adult,
                    db: AsyncSession = Depends(get_db)) -> dict:
    """One-tap "done": logs a service entry for just this item (today unless a date is given).

    Only for items that repeat by time alone; distance and hour items need the reading, so they
    go through the full service form.
    """
    body = body or DoneIn()
    it = await _item(db, item_id)
    if it.every_distance or it.every_hours:
        raise bad("needs_reading", "This item repeats by distance or engine hours. Log the service with the reading.")
    v = await _vehicle(db, it.vehicle_id)
    on = body.performed_on or date.today()
    s = Service(id=uuid.uuid4(), vehicle_id=v.id, created_by=user.id, performed_on=on, title="")
    db.add(s)
    await db.flush()
    await _save_service(db, v, s, ServiceIn(performed_on=on, item_ids=[it.id], notes=body.notes))
    audit.record(db, "maintenance.service_add", actor_id=user.id, target=str(s.id), detail={"title": s.title})
    await _changed(db, request, {"service_id": str(s.id)})
    return {"id": str(s.id)}


# ---- service log ---------------------------------------------------------------------------
async def _services_out(db: AsyncSession, services: list[Service]) -> list[ServiceOut]:
    if not services:
        return []
    ids = [s.id for s in services]
    links = (await db.execute(select(ServiceItem.service_id, Item.id, Item.name).join(Item, Item.id == ServiceItem.item_id)
                              .where(ServiceItem.service_id.in_(ids)))).all()
    names = {v.id: v.name for v in (await db.execute(
        select(Vehicle).where(Vehicle.id.in_({s.vehicle_id for s in services})))).scalars()}
    by: dict[uuid.UUID, list[dict]] = {}
    for sid, iid, name in links:
        by.setdefault(sid, []).append({"id": str(iid), "name": name})
    return [ServiceOut(id=s.id, vehicle_id=s.vehicle_id, vehicle=names.get(s.vehicle_id, ""), performed_on=s.performed_on,
                       title=s.title, odometer=s.odometer, engine_hours=s.engine_hours, performed_by=s.performed_by,
                       cost=s.cost, notes=s.notes, items=sorted(by.get(s.id, []), key=lambda i: i["name"]))
            for s in services]


@router.get("/services", response_model=list[ServiceOut])
async def list_services(vehicle_id: uuid.UUID | None = None, item_id: uuid.UUID | None = None,
                        limit: int = Query(200, ge=1, le=1000),
                        _: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    q = select(Service)
    if vehicle_id:
        q = q.where(Service.vehicle_id == vehicle_id)
    if item_id:
        q = q.where(Service.id.in_(select(ServiceItem.service_id).where(ServiceItem.item_id == item_id)))
    rows = list((await db.execute(q.order_by(Service.performed_on.desc(), Service.created_at.desc()).limit(limit))).scalars())
    return await _services_out(db, rows)


async def _save_service(db: AsyncSession, v: Vehicle, s: Service, body: ServiceIn) -> None:
    items = []
    if body.item_ids:
        items = list((await db.execute(select(Item).where(Item.id.in_(body.item_ids)))).scalars())
        if len(items) != len(set(body.item_ids)) or any(i.vehicle_id != v.id for i in items):
            raise bad("wrong_items", "Some items are not on this vehicle.")
    if body.odometer is not None and not v.distance_unit:
        raise bad("no_odometer", f"{v.name} has no odometer.")
    if body.engine_hours is not None and not v.tracks_hours:
        raise bad("no_hours", f"{v.name} does not track engine hours.")
    title = body.title.strip() or ", ".join(i.name for i in sorted(items, key=lambda i: i.name))[:160]
    if not title:
        raise bad("no_title", "Say what was done, or pick the items it covered.")
    s.performed_on, s.title, s.odometer, s.engine_hours = body.performed_on, title, body.odometer, body.engine_hours
    s.performed_by, s.cost, s.notes = body.performed_by or None, body.cost, body.notes
    await db.execute(delete(ServiceItem).where(ServiceItem.service_id == s.id))
    for i in items:
        db.add(ServiceItem(service_id=s.id, item_id=i.id))
    await db.execute(delete(Reading).where(Reading.vehicle_id == v.id, Reading.source == f"service:{s.id}"))
    if body.odometer is not None or body.engine_hours is not None:
        db.add(Reading(vehicle_id=v.id, read_on=body.performed_on, odometer=body.odometer,
                       engine_hours=body.engine_hours, source=f"service:{s.id}"))
        _raise_meters(v, body.performed_on, body.odometer, body.engine_hours)


@router.post("/vehicles/{vehicle_id}/services", status_code=201)
async def add_service(request: Request, vehicle_id: uuid.UUID, body: ServiceIn, user: User = Adult,
                      db: AsyncSession = Depends(get_db)) -> dict:
    """Log work done. The items it covers count as done on that date and reading."""
    v = await _vehicle(db, vehicle_id)
    s = Service(id=uuid.uuid4(), vehicle_id=v.id, created_by=user.id, performed_on=body.performed_on, title="")
    db.add(s)
    await db.flush()
    await _save_service(db, v, s, body)
    audit.record(db, "maintenance.service_add", actor_id=user.id, target=str(s.id), detail={"title": s.title})
    await _changed(db, request, {"service_id": str(s.id)})
    return {"id": str(s.id)}


@router.put("/services/{service_id}", status_code=204)
async def update_service(request: Request, service_id: uuid.UUID, body: ServiceIn, user: User = Adult,
                         db: AsyncSession = Depends(get_db)) -> None:
    s = await db.get(Service, service_id)
    if s is None:
        raise HTTPException(404, detail={"code": "not_found", "message": "Service entry not found."})
    await _save_service(db, await _vehicle(db, s.vehicle_id), s, body)
    audit.record(db, "maintenance.service_update", actor_id=user.id, target=str(s.id))
    await _changed(db, request, {"service_id": str(s.id)})


@router.delete("/services/{service_id}", status_code=204)
async def delete_service(request: Request, service_id: uuid.UUID, user: User = Adult,
                         db: AsyncSession = Depends(get_db)) -> None:
    s = await db.get(Service, service_id)
    if s is None:
        raise HTTPException(404, detail={"code": "not_found", "message": "Service entry not found."})
    await db.execute(delete(Reading).where(Reading.source == f"service:{s.id}"))
    await db.delete(s)
    audit.record(db, "maintenance.service_delete", actor_id=user.id, target=str(service_id), detail={"title": s.title})
    await _changed(db, request, {"service_id": str(service_id)})


# ---- documents -----------------------------------------------------------------------------
class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    vehicle_id: uuid.UUID
    service_id: uuid.UUID | None  # None: about the vehicle itself, such as its registration
    name: str
    content_type: str
    size: int
    created_at: datetime


@router.get("/vehicles/{vehicle_id}/documents", response_model=list[DocumentOut])
async def list_documents(vehicle_id: uuid.UUID, _: User = Depends(require_role(Role.member)), db: AsyncSession = Depends(get_db)):
    """The names of the documents. The files themselves are fetched one at a time."""
    return list((await db.execute(select(Document).where(Document.vehicle_id == vehicle_id).order_by(Document.created_at.desc()))).scalars())


@router.post("/vehicles/{vehicle_id}/documents", status_code=201)
async def add_document(request: Request, vehicle_id: uuid.UUID, name: str = "", service_id: uuid.UUID | None = None, user: User = Adult,
                       db: AsyncSession = Depends(get_db)) -> dict:
    """The file (PDF, PNG, JPEG or WebP) as the request body."""
    v = await _vehicle(db, vehicle_id)
    if service_id is not None:
        s = await db.get(Service, service_id)
        if s is None or s.vehicle_id != v.id:
            raise HTTPException(404, detail={"code": "not_found", "message": "Service entry not found."})
    data, ct = await files.read(request)
    d = Document(id=uuid.uuid4(), vehicle_id=v.id, service_id=service_id, name=files.clean_name(name, ct, "document"), content_type=ct,
                 size=len(data), data=data)
    db.add(d)
    audit.record(db, "maintenance.document_add", actor_id=user.id, target=str(d.id), detail={"bytes": d.size})
    emit(db, "maintenance.updated", {"vehicle_id": str(v.id)})
    await db.commit()
    return {"id": str(d.id)}


@router.get("/documents/{document_id}")
async def get_document(document_id: uuid.UUID, _: User = Depends(require_role(Role.member)), db: AsyncSession = Depends(get_db)) -> Response:
    row = (await db.execute(select(Document.data, Document.content_type, Document.name).where(Document.id == document_id))).first()
    if row is None:
        raise HTTPException(404, detail={"code": "not_found", "message": "Document not found."})
    return files.serve(*row)


@router.delete("/documents/{document_id}", status_code=204)
async def delete_document(document_id: uuid.UUID, user: User = Adult, db: AsyncSession = Depends(get_db)) -> None:
    d = await db.get(Document, document_id)
    if d is None:
        raise HTTPException(404, detail={"code": "not_found", "message": "Document not found."})
    await db.delete(d)
    audit.record(db, "maintenance.document_delete", actor_id=user.id, target=str(document_id))
    emit(db, "maintenance.updated", {"vehicle_id": str(d.vehicle_id)})
    await db.commit()


# ---- demo ----------------------------------------------------------------------------------
@router.post("/demo", status_code=201)
async def add_demo(request: Request, user: User = Depends(require_role(Role.admin)),
                   db: AsyncSession = Depends(get_db)) -> dict:
    """A sample motorhome and tow car with a few items, to try the page. Removable with one call."""
    if any((v.extra or {}).get("demo") for v in (await db.execute(select(Vehicle))).scalars()):
        raise HTTPException(409, detail={"code": "demo_exists", "message": "The demo vehicles are already there."})
    today = date.today()
    rv = Vehicle(id=uuid.uuid4(), name="Demo: Motorhome", kind="rv", distance_unit="mi", tracks_hours=True,
                 odometer=42_150, engine_hours=812, meters_on=today, extra={"demo": True})
    car = Vehicle(id=uuid.uuid4(), name="Demo: Tow car", kind="car", distance_unit="mi", odometer=61_400,
                  meters_on=today, sort_order=1, extra={"demo": True})
    db.add_all([rv, car])
    await db.flush()
    for v, odo, hrs in ((rv, 41_100, 790), (car, 60_200, None)):
        db.add(Reading(vehicle_id=v.id, read_on=today - timedelta(days=60), odometer=odo, engine_hours=hrs))
        db.add(Reading(vehicle_id=v.id, read_on=today, odometer=v.odometer, engine_hours=v.engine_hours))
    items = [
        Item(vehicle_id=rv.id, name="Engine oil and filter", every_time=12, time_unit="months", every_distance=5000,
             baseline_on=today - timedelta(days=200), baseline_odometer=37_600),
        Item(vehicle_id=rv.id, name="Generator oil change", every_hours=150, every_time=1, time_unit="years",
             baseline_on=today - timedelta(days=300), baseline_hours=700),
        Item(vehicle_id=rv.id, name="Roof and seal inspection", every_time=6, time_unit="months",
             baseline_on=today - timedelta(days=170)),
        Item(vehicle_id=rv.id, name="Tire replacement (age)", every_time=6, time_unit="years",
             baseline_on=today - timedelta(days=900)),
        Item(vehicle_id=car.id, name="Oil change", every_time=6, time_unit="months", every_distance=5000,
             baseline_on=today - timedelta(days=150), baseline_odometer=57_000),
        Item(vehicle_id=car.id, name="Tire rotation", every_distance=7500, baseline_odometer=58_500),
    ]
    for i in items:
        i.id, i.last_status, i.status_detail = uuid.uuid4(), "unknown", ""
        db.add(i)
    await _changed(db, request, {"demo": True})
    return {"vehicles": [str(rv.id), str(car.id)]}


@router.delete("/demo", status_code=204)
async def remove_demo(request: Request, user: User = Depends(require_role(Role.admin)),
                      db: AsyncSession = Depends(get_db)) -> None:
    for v in (await db.execute(select(Vehicle))).scalars().all():
        if (v.extra or {}).get("demo"):
            await db.delete(v)
    await _changed(db, request, {"demo": False})


manifest = ModuleManifest(
    id="maintenance", name="Maintenance", version="0.9.0",
    description="Vehicles, scheduled maintenance by time, mileage or engine hours, general reminders "
                "(water softener, filters, vents), a service log and due reminders.",
    settings_model=MaintenanceSettings,
    nav=[NavEntry(id="maintenance.page", label="Maintenance", path="/maintenance", icon="wrench")],
    cards=[CardSpec(id="maintenance.card", title="Maintenance", default_order=50)],
    router=router, jobs=[JobSpec(name="check", interval_seconds=3600, run=run_job, interval_setting="check_seconds")],
)
