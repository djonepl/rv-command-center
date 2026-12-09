import csv
import io
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core import audit
from rvcc.core.deps import current_user, require_role
from rvcc.core.events import emit
from rvcc.core.models import Role, User
from rvcc.db import get_db

from . import service
from .demo import demo_templates
from .models import Cycle, TaskEvent, Template, TemplateVersion
from .schemas import (
    CycleCancelIn, CycleFinishIn, CycleOut, CycleStartIn, CycleSummary, EventOut, PublishIn, TaskAssignIn,
    TaskOut, TaskStateIn, TemplateContent, TemplateIn, TemplateOut, TemplateSummary, TemplateUpdateIn,
    VersionDetailOut, VersionOut, validate_content,
)

router = APIRouter(prefix="/api/checklist", tags=["checklist"])
Adult = Depends(require_role(Role.adult))
Member = Depends(require_role(Role.member))
Anyone = Depends(current_user)


def template_out(t: Template) -> TemplateOut:
    content = TemplateContent.model_validate(t.draft or {})
    return TemplateOut(**TemplateSummary.model_validate(t).model_dump(), content=content,
                       issues=validate_content(content))


async def get_template(db: AsyncSession, template_id: uuid.UUID, lock: bool = False) -> Template:
    t = await db.get(Template, template_id, with_for_update=lock, populate_existing=lock)
    if t is None:
        raise service.not_found("Template")
    return t


# ---- status (used by the Control Center card) ---------------------------------
@router.get("/status")
async def status(_: User = Anyone, db: AsyncSession = Depends(get_db)) -> dict:
    cycle_id = await service.active_cycle_id(db)
    if cycle_id is None:
        return {"mode": "camped", "active_cycle": None}
    cycle = await db.get(Cycle, cycle_id)
    (summary,) = await service.summaries(db, [cycle])
    return {"mode": "in_cycle", "active_cycle": summary.model_dump(mode="json")}


# ---- templates ---------------------------------------------------------------
@router.get("/templates", response_model=list[TemplateSummary])
async def list_templates(include_archived: bool = False, _: User = Anyone, db: AsyncSession = Depends(get_db)):
    q = select(Template).order_by(Template.is_default.desc(), Template.name)
    if not include_archived:
        q = q.where(Template.archived.is_(False))
    return (await db.execute(q)).scalars().all()


@router.post("/templates", response_model=TemplateOut, status_code=201)
async def create_template(body: TemplateIn, user: User = Adult, db: AsyncSession = Depends(get_db)):
    has_default = await db.scalar(select(Template.id).where(Template.is_default.is_(True), Template.archived.is_(False)))
    t = Template(name=body.name, kind=body.kind, description=body.description,
                 draft=body.content.model_dump(mode="json"), updated_by=user.id, is_default=has_default is None)
    db.add(t)
    await db.flush()
    audit.record(db, "checklist.template.created", actor_id=user.id, target=f"template:{t.id}")
    emit(db, "checklist.template.updated", {"template_id": str(t.id)})
    await db.commit()
    return template_out(t)


@router.post("/templates/demo", response_model=list[TemplateSummary], status_code=201)
async def add_demo_templates(user: User = Adult, db: AsyncSession = Depends(get_db)):
    """Add the example templates (published as version 1) so the family can try the checklist."""
    created = []
    has_default = await db.scalar(select(Template.id).where(Template.is_default.is_(True), Template.archived.is_(False)))
    for i, spec in enumerate(demo_templates()):
        t = Template(name=spec["name"], kind=spec["kind"], description=spec["description"],
                     draft={"stages": spec["stages"]}, updated_by=user.id,
                     is_default=has_default is None and i == 0)
        db.add(t)
        await db.flush()
        await service.publish(db, t, user, "Demonstration template")
        created.append(t)
    emit(db, "checklist.template.updated", {})
    await db.commit()
    for t in created:
        await db.refresh(t)
    return created


@router.get("/templates/{template_id}", response_model=TemplateOut)
async def read_template(template_id: uuid.UUID, _: User = Anyone, db: AsyncSession = Depends(get_db)):
    return template_out(await get_template(db, template_id))


@router.put("/templates/{template_id}", response_model=TemplateOut)
async def save_template(template_id: uuid.UUID, body: TemplateUpdateIn, user: User = Adult,
                        db: AsyncSession = Depends(get_db)):
    """Save the draft. Drafts may contain issues; they are reported but only block publishing."""
    t = await get_template(db, template_id, lock=True)
    if t.draft_version != body.draft_version:
        raise service.conflict("version_conflict", "Someone else saved this template first.",
                               current=template_out(t).model_dump(mode="json"))
    t.name, t.kind, t.description = body.name, body.kind, body.description
    t.draft = body.content.model_dump(mode="json")
    t.draft_version += 1
    t.draft_dirty = True
    t.updated_by = user.id
    emit(db, "checklist.template.updated", {"template_id": str(t.id)})
    await db.commit()
    await db.refresh(t)
    return template_out(t)


@router.post("/templates/{template_id}/publish", response_model=VersionOut)
async def publish_template(template_id: uuid.UUID, body: PublishIn, user: User = Adult,
                           db: AsyncSession = Depends(get_db)):
    t = await get_template(db, template_id, lock=True)
    version = await service.publish(db, t, user, body.notes)
    await db.commit()
    return version


@router.post("/templates/{template_id}/duplicate", response_model=TemplateOut, status_code=201)
async def duplicate_template(template_id: uuid.UUID, user: User = Adult, db: AsyncSession = Depends(get_db)):
    src = await get_template(db, template_id)
    t = Template(name=f"{src.name} (copy)", kind=src.kind, description=src.description, draft=src.draft,
                 updated_by=user.id)
    db.add(t)
    await db.flush()
    emit(db, "checklist.template.updated", {"template_id": str(t.id)})
    await db.commit()
    return template_out(t)


@router.post("/templates/{template_id}/default", response_model=TemplateSummary)
async def make_default(template_id: uuid.UUID, user: User = Adult, db: AsyncSession = Depends(get_db)):
    t = await get_template(db, template_id, lock=True)
    await service.clear_default(db)
    t.is_default = True
    emit(db, "checklist.template.updated", {"template_id": str(t.id)})
    await db.commit()
    await db.refresh(t)
    return t


@router.post("/templates/{template_id}/archive", response_model=TemplateSummary)
async def archive_template(template_id: uuid.UUID, archived: bool = True, user: User = Adult,
                           db: AsyncSession = Depends(get_db)):
    """Archive hides a template from the start list. History keeps pointing at its versions."""
    t = await get_template(db, template_id, lock=True)
    t.archived = archived
    if archived:
        t.is_default = False
    audit.record(db, "checklist.template.archived" if archived else "checklist.template.restored",
                 actor_id=user.id, target=f"template:{t.id}")
    emit(db, "checklist.template.updated", {"template_id": str(t.id)})
    await db.commit()
    await db.refresh(t)
    return t


@router.get("/templates/{template_id}/versions", response_model=list[VersionOut])
async def list_versions(template_id: uuid.UUID, _: User = Anyone, db: AsyncSession = Depends(get_db)):
    return (await db.execute(select(TemplateVersion).where(TemplateVersion.template_id == template_id)
                             .order_by(TemplateVersion.version.desc()))).scalars().all()


@router.get("/templates/{template_id}/versions/{version}", response_model=VersionDetailOut)
async def read_version(template_id: uuid.UUID, version: int, _: User = Anyone, db: AsyncSession = Depends(get_db)):
    v = await db.scalar(select(TemplateVersion).where(TemplateVersion.template_id == template_id,
                                                      TemplateVersion.version == version))
    if v is None:
        raise service.not_found("Version")
    return v


@router.post("/templates/{template_id}/restore/{version}", response_model=TemplateOut)
async def restore_version(template_id: uuid.UUID, version: int, user: User = Adult, db: AsyncSession = Depends(get_db)):
    """Copy a published version back into the draft (the draft can then be edited and republished)."""
    t = await get_template(db, template_id, lock=True)
    v = await db.scalar(select(TemplateVersion).where(TemplateVersion.template_id == template_id,
                                                      TemplateVersion.version == version))
    if v is None:
        raise service.not_found("Version")
    t.draft, t.draft_version, t.draft_dirty, t.updated_by = v.content, t.draft_version + 1, True, user.id
    emit(db, "checklist.template.updated", {"template_id": str(t.id)})
    await db.commit()
    await db.refresh(t)
    return template_out(t)


# ---- cycles ----------------------------------------------------------------------
@router.get("/cycles/active", response_model=CycleOut | None)
async def active_cycle(_: User = Anyone, db: AsyncSession = Depends(get_db)):
    cycle_id = await service.active_cycle_id(db)
    if cycle_id is None:
        return None
    return await service.cycle_detail(db, await db.get(Cycle, cycle_id))


@router.post("/cycles", response_model=CycleOut, status_code=201)
async def start_cycle(body: CycleStartIn, user: User = Adult, db: AsyncSession = Depends(get_db)):
    try:
        cycle = await service.start_cycle(db, body.template_id, user, body.name, body.reservation_ref)
        await db.commit()
    except IntegrityError as exc:  # another device started one at the same moment
        await db.rollback()
        raise service.conflict("cycle_already_active", "A travel cycle was just started on another device.") from exc
    return await service.cycle_detail(db, cycle)


@router.get("/cycles", response_model=list[CycleSummary])
async def list_cycles(status: list[str] = Query(default=["completed", "cancelled"]), limit: int = Query(50, le=500),
                      _: User = Anyone, db: AsyncSession = Depends(get_db)):
    cycles = (await db.execute(select(Cycle).where(Cycle.status.in_(status))
                               .order_by(Cycle.started_at.desc()).limit(limit))).scalars().all()
    return await service.summaries(db, list(cycles))


@router.get("/cycles/{cycle_id}", response_model=CycleOut)
async def read_cycle(cycle_id: uuid.UUID, _: User = Anyone, db: AsyncSession = Depends(get_db)):
    cycle = await db.get(Cycle, cycle_id)
    if cycle is None:
        raise service.not_found("Cycle")
    return await service.cycle_detail(db, cycle)


@router.get("/cycles/{cycle_id}/events", response_model=list[EventOut])
async def cycle_events(cycle_id: uuid.UUID, _: User = Anyone, db: AsyncSession = Depends(get_db)):
    return (await db.execute(select(TaskEvent).where(TaskEvent.cycle_id == cycle_id)
                             .order_by(TaskEvent.id))).scalars().all()


@router.get("/cycles/{cycle_id}/export")
async def export_cycle(cycle_id: uuid.UUID, format: str = Query("csv", pattern="^(csv|json)$"),
                       _: User = Anyone, db: AsyncSession = Depends(get_db)):
    cycle = await db.get(Cycle, cycle_id)
    if cycle is None:
        raise service.not_found("Cycle")
    detail = await service.cycle_detail(db, cycle)
    users = {u.id: u.display_name for u in (await db.execute(select(User))).scalars()}
    filename = f"checklist-{cycle.started_at:%Y%m%d}-{str(cycle.id)[:8]}.{format}"
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
    if format == "json":
        return Response(detail.model_dump_json(indent=2), media_type="application/json", headers=headers)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["cycle", "stage", "task", "group", "required", "safety_critical", "state", "by", "at", "source", "note"])
    for s in detail.stages:
        for t in s.tasks:
            w.writerow([detail.name, s.name, t.title, t.group or "", t.required, t.safety_critical, t.state,
                        users.get(t.state_by, ""), t.state_at.isoformat() if t.state_at else "", t.source, t.note])
    return Response(buf.getvalue(), media_type="text/csv", headers=headers)


@router.post("/tasks/{task_id}/state", response_model=TaskOut)
async def set_task_state(task_id: uuid.UUID, body: TaskStateIn, user: User = Member, db: AsyncSession = Depends(get_db)):
    task = await service.set_task_state(db, task_id, user, body.state, body.version, body.note)
    await db.commit()
    return task


@router.post("/tasks/{task_id}/assign", response_model=TaskOut)
async def assign_task(task_id: uuid.UUID, body: TaskAssignIn, user: User = Adult, db: AsyncSession = Depends(get_db)):
    task = await service.assign_task(db, task_id, user, body.version, body.assign_user_id)
    await db.commit()
    return task


@router.post("/cycles/{cycle_id}/stages/{stage_id}/complete", response_model=CycleOut)
async def complete_stage(cycle_id: uuid.UUID, stage_id: uuid.UUID, user: User = Member,
                         db: AsyncSession = Depends(get_db)):
    cycle = await service.complete_stage(db, cycle_id, stage_id, user)
    await db.commit()
    return await service.cycle_detail(db, cycle)


@router.post("/cycles/{cycle_id}/finish", response_model=CycleOut)
async def finish_cycle(cycle_id: uuid.UUID, body: CycleFinishIn, user: User = Adult, db: AsyncSession = Depends(get_db)):
    cycle = await service.finish_cycle(db, cycle_id, user, body.notes)
    await db.commit()
    return await service.cycle_detail(db, cycle)


@router.post("/cycles/{cycle_id}/cancel", response_model=CycleOut)
async def cancel_cycle(cycle_id: uuid.UUID, body: CycleCancelIn, user: User = Depends(require_role(Role.admin)),
                       db: AsyncSession = Depends(get_db)):
    cycle = await service.cancel_cycle(db, cycle_id, user, body.reason)
    await db.commit()
    return await service.cycle_detail(db, cycle)
