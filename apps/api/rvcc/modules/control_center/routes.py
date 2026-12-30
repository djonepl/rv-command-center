import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core import audit
from rvcc.core.deps import current_user, require_demo_mode, require_role
from rvcc.core.events import emit
from rvcc.core.models import Role, User
from rvcc.db import get_db

from . import telemetry
from .models import Equipment, Layout
from .schemas import (
    KIND_MODULE, EquipmentIn, EquipmentOut, EquipmentReadingOut, LayoutIn, LayoutOut, MobilePrefs, ReadingOut,
)

router = APIRouter(prefix="/api/control-center", tags=["control-center"])
Admin = Depends(require_role(Role.admin))


def reading_out(v: telemetry.ReadingView) -> ReadingOut:
    return ReadingOut(entity_id=v.entity_id, value=v.value, unit=v.unit, status=v.status,
                      observed_at=v.observed_at, source=v.source)


async def equipment_with_readings(db: AsyncSession, module: str | None = None, request: Request | None = None
                                  ) -> list[EquipmentReadingOut]:
    q = select(Equipment).where(Equipment.enabled.is_(True)).order_by(Equipment.position, Equipment.name)
    if module:
        q = q.where(Equipment.module == module)
    items = (await db.execute(q)).scalars().all()
    rows = await telemetry.latest(db, [e.id for e in items])
    at = telemetry.now()
    out = []
    for e in items:
        v = telemetry.view(e.id, rows.get(e.id), at)
        if request is not None and not request.app.state.registry.is_enabled(e.module):
            v.status, v.value = "unconfigured", None  # its provider module is turned off
        out.append(EquipmentReadingOut(**EquipmentOut.model_validate(e).model_dump(), reading=reading_out(v)))
    return out


@router.get("/status")
async def status_(_: User = Depends(current_user)) -> dict:
    return {"module": "control_center"}


@router.get("/settings")
async def public_settings(request: Request, _: User = Depends(current_user)) -> dict:
    """Display preferences every screen needs (units, kiosk behaviour). Editable by admins in Modules."""
    return request.app.state.registry.settings_for("control_center")


# ---- equipment ---------------------------------------------------------------------
@router.get("/equipment", response_model=list[EquipmentReadingOut])
async def list_equipment(request: Request, module: str | None = None, _: User = Depends(current_user),
                         db: AsyncSession = Depends(get_db)):
    return await equipment_with_readings(db, module, request)


@router.get("/equipment/all", response_model=list[EquipmentOut])
async def list_all_equipment(_: User = Admin, db: AsyncSession = Depends(get_db)):
    return (await db.execute(select(Equipment).order_by(Equipment.module, Equipment.position))).scalars().all()


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48] or "item"


@router.post("/equipment", response_model=EquipmentOut, status_code=201)
async def create_equipment(body: EquipmentIn, user: User = Admin, db: AsyncSession = Depends(get_db)):
    eid = body.id or _slug(body.name)
    if not body.id and await db.get(Equipment, eid):
        eid = f"{eid}-{uuid.uuid4().hex[:4]}"  # a second "Fresh tank" gets a unique id
    if await db.get(Equipment, eid):
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"code": "id_taken", "message": "That id is already used."})
    position = (await db.scalar(select(func.max(Equipment.position)))) or 0
    e = Equipment(id=eid, name=body.name, kind=body.kind, module=body.owner(),
                  config=body.config.model_dump(exclude_none=True), source_key=body.source_key,
                  enabled=body.enabled, position=position + 1)
    db.add(e)
    audit.record(db, "control_center.equipment.created", actor_id=user.id, target=f"equipment:{eid}")
    emit(db, "control_center.equipment.updated", {"id": eid})
    await db.commit()
    await db.refresh(e)
    return e


@router.put("/equipment/{equipment_id}", response_model=EquipmentOut)
async def update_equipment(equipment_id: str, body: EquipmentIn, user: User = Admin, db: AsyncSession = Depends(get_db)):
    e = await db.get(Equipment, equipment_id)
    if e is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"code": "not_found"})
    e.name, e.kind, e.module = body.name, body.kind, body.owner()
    e.config, e.source_key, e.enabled = body.config.model_dump(exclude_none=True), body.source_key, body.enabled
    audit.record(db, "control_center.equipment.updated", actor_id=user.id, target=f"equipment:{equipment_id}")
    emit(db, "control_center.equipment.updated", {"id": equipment_id})
    await db.commit()
    await db.refresh(e)
    return e


@router.delete("/equipment/{equipment_id}", status_code=204)
async def delete_equipment(equipment_id: str, user: User = Admin, db: AsyncSession = Depends(get_db)):
    """Removes the equipment from the dashboard. Its recorded history is kept."""
    e = await db.get(Equipment, equipment_id)
    if e is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"code": "not_found"})
    await db.delete(e)
    audit.record(db, "control_center.equipment.deleted", actor_id=user.id, target=f"equipment:{equipment_id}")
    emit(db, "control_center.equipment.updated", {"id": equipment_id})
    await db.commit()


@router.post("/equipment/reorder", status_code=204)
async def reorder_equipment(ids: list[str], _: User = Admin, db: AsyncSession = Depends(get_db)):
    for i, eid in enumerate(ids):
        e = await db.get(Equipment, eid)
        if e:
            e.position = i
    emit(db, "control_center.equipment.updated", {})
    await db.commit()


@router.post("/equipment/demo", response_model=list[EquipmentOut], status_code=201)
async def add_demo_equipment(user: User = Admin, db: AsyncSession = Depends(get_db),
                             _demo: None = Depends(require_demo_mode)):
    """Add a sample set of equipment so the simulator has something to show. Edit or delete freely."""
    from .demo import DEMO_EQUIPMENT

    created = []
    for i, spec in enumerate(DEMO_EQUIPMENT):
        if await db.get(Equipment, spec["id"]):
            continue
        spec = dict(spec)
        module = spec.pop("module", None) or KIND_MODULE[spec["kind"]]
        e = Equipment(**spec, module=module, position=i)
        db.add(e)
        created.append(e)
    audit.record(db, "control_center.equipment.demo_added", actor_id=user.id, detail={"count": len(created)})
    emit(db, "control_center.equipment.updated", {})
    await db.commit()
    for e in created:
        await db.refresh(e)
    return created


# ---- readings ----------------------------------------------------------------------
@router.get("/readings", response_model=list[ReadingOut])
async def readings(entity: list[str] = Query(default=[]), _: User = Depends(current_user),
                   db: AsyncSession = Depends(get_db)):
    rows = await telemetry.latest(db, entity)
    return [reading_out(telemetry.view(e, rows.get(e))) for e in entity]


@router.get("/history/{entity_id}")
async def reading_history(entity_id: str, hours: int = Query(24, ge=1, le=24 * 7), _: User = Depends(current_user),
                          db: AsyncSession = Depends(get_db)) -> dict:
    points = await telemetry.history(db, entity_id, hours)
    # Thin to at most ~300 points for small screens.
    step = max(1, len(points) // 300)
    return {"entity_id": entity_id, "points": [[t.isoformat(), v] for t, v in points[::step]]}


# ---- dashboard layout ----------------------------------------------------------------
@router.get("/layout", response_model=LayoutOut)
async def get_layout(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    layout = await db.get(Layout, user.id)
    return LayoutOut(order=layout.order if layout else [], hidden=layout.hidden if layout else [],
                     wide=layout.wide if layout else None, half=layout.half if layout else None)


@router.put("/layout", response_model=LayoutOut)
async def put_layout(body: LayoutIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    layout = await db.get(Layout, user.id)
    if layout is None:
        layout = Layout(user_id=user.id)
        db.add(layout)
    half = [c for c in body.half if c not in (body.wide or [])] if body.half is not None else None
    layout.order, layout.hidden, layout.wide, layout.half = body.order, body.hidden, body.wide, half
    await db.commit()
    return LayoutOut(order=layout.order, hidden=layout.hidden, wide=layout.wide, half=layout.half)


@router.get("/mobile", response_model=MobilePrefs)
async def get_mobile(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    layout = await db.get(Layout, user.id)
    return MobilePrefs(**((layout.mobile if layout else None) or {}))


@router.patch("/mobile", response_model=MobilePrefs)
async def patch_mobile(body: MobilePrefs, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Changes only the fields that were sent: favorites and floor plan layers are saved from different places."""
    layout = await db.get(Layout, user.id)
    if layout is None:
        layout = Layout(user_id=user.id, order=[], hidden=[])
        db.add(layout)
    sent = {k: list(dict.fromkeys(v)) for k, v in body.model_dump(exclude_unset=True).items()}
    layout.mobile = {**(layout.mobile or {}), **sent}
    await db.commit()
    return MobilePrefs(**layout.mobile)
