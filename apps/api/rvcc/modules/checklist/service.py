"""Checklist rules. Every mutation locks the cycle row, so changes to one cycle are serialized."""

import re
import uuid
from datetime import UTC, datetime

from fastapi import HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core import audit
from rvcc.core.events import emit
from rvcc.core.models import Role, User, role_at_least

from .models import Cycle, StageInstance, TaskEvent, TaskInstance, Template, TemplateVersion
from .schemas import (
    CycleOut, CycleSummary, StageOut, TaskOut, TemplateContent, validate_content,
)

SATISFIED = {"complete", "skipped"}

# What must be true before the RV drives off. Other modules add a check: fn(db, cycle, stage, next stage) -> why not, or None.
# Asked when the stage before the travel stage is completed. Such a check never completes anything by itself.
TRAVEL = re.compile(r"\b(travel(l?ing)?|driv(e|ing)|on the road|en route|transit)\b", re.I)
_before_travel: list = []


def before_travel(fn) -> None:
    if fn not in _before_travel:
        _before_travel.append(fn)


def is_travel(stage: StageInstance) -> bool:
    return bool(TRAVEL.search(stage.name) or TRAVEL.fullmatch(stage.stage_def_id))


def conflict(code: str, message: str, **extra) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, detail={"code": code, "message": message, **extra})


def forbidden(message: str) -> HTTPException:
    return HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "forbidden", "message": message})


def not_found(what: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, detail={"code": "not_found", "message": f"{what} not found"})


def now() -> datetime:
    return datetime.now(UTC)


# ---- templates -----------------------------------------------------------------
async def publish(db: AsyncSession, template: Template, user: User, notes: str) -> TemplateVersion:
    content = TemplateContent.model_validate(template.draft)
    issues = validate_content(content)
    if issues:
        raise HTTPException(
            422,
            detail={"code": "template_invalid", "message": "Fix the listed problems before publishing.",
                    "issues": [i.model_dump() for i in issues]},
        )
    next_version = (template.latest_version or 0) + 1
    version = TemplateVersion(
        template_id=template.id, version=next_version, name=template.name,
        content=content.model_dump(mode="json"), notes=notes, published_by=user.id,
    )
    db.add(version)
    template.latest_version = next_version
    template.draft_dirty = False
    audit.record(db, "checklist.template.published", actor_id=user.id, target=f"template:{template.id}",
                 detail={"version": next_version})
    emit(db, "checklist.template.published", {"template_id": str(template.id), "version": next_version})
    return version


# ---- cycles --------------------------------------------------------------------
async def active_cycle_id(db: AsyncSession) -> uuid.UUID | None:
    return await db.scalar(select(Cycle.id).where(Cycle.status == "active"))


async def lock_cycle(db: AsyncSession, cycle_id: uuid.UUID) -> Cycle:
    cycle = await db.get(Cycle, cycle_id, with_for_update=True, populate_existing=True)
    if cycle is None:
        raise not_found("Cycle")
    return cycle


def require_active(cycle: Cycle) -> None:
    if cycle.status != "active":
        raise conflict("cycle_not_active", "This travel cycle is already finished.")


async def start_cycle(db: AsyncSession, template_id: uuid.UUID, user: User, name: str | None,
                      reservation_ref: str | None) -> Cycle:
    template = await db.get(Template, template_id)
    if template is None or template.archived:
        raise not_found("Template")
    if template.latest_version is None:
        raise conflict("template_unpublished", "Publish this template before starting a cycle with it.")
    if await active_cycle_id(db) is not None:
        raise conflict("cycle_already_active", "Finish or cancel the current travel cycle first.")
    version = await db.scalar(select(TemplateVersion).where(
        TemplateVersion.template_id == template.id, TemplateVersion.version == template.latest_version))
    content = TemplateContent.model_validate(version.content)
    cycle = Cycle(
        template_id=template.id, template_version_id=version.id, started_by=user.id,
        name=name or f"{template.name} · {now():%b %-d, %Y}", reservation_ref=reservation_ref,
    )
    db.add(cycle)
    await db.flush()
    for si, stage_def in enumerate(content.stages):
        stage = StageInstance(
            cycle_id=cycle.id, stage_def_id=stage_def.id, position=si, name=stage_def.name,
            description=stage_def.description, groups=list(stage_def.groups),
            status="active" if si == 0 else "pending", started_at=now() if si == 0 else None,
        )
        db.add(stage)
        await db.flush()
        for ti, t in enumerate(stage_def.tasks):
            db.add(TaskInstance(
                cycle_id=cycle.id, stage_id=stage.id, task_def_id=t.id, position=ti, title=t.title,
                instructions=t.instructions, group=t.group, required=t.required, safety_critical=t.safety_critical,
                completion_policy=t.completion_policy, depends_on=list(t.depends_on),
                assign_role=t.assign_role.value if t.assign_role else None, assign_user_id=t.assign_user_id,
            ))
    db.add(TaskEvent(cycle_id=cycle.id, kind="cycle.started", actor_id=user.id,
                     note=f"{template.name} v{version.version}"))
    audit.record(db, "checklist.cycle.started", actor_id=user.id, target=f"cycle:{cycle.id}")
    emit(db, "checklist.cycle.started", {"cycle_id": str(cycle.id)})
    return cycle


async def set_task_state(db: AsyncSession, task_id: uuid.UUID, user: User, state: str, expected_version: int,
                         note: str | None, source: str = "manual") -> TaskInstance:
    task = await db.get(TaskInstance, task_id)
    if task is None:
        raise not_found("Task")
    cycle = await lock_cycle(db, task.cycle_id)
    require_active(cycle)
    task = await db.get(TaskInstance, task_id, with_for_update=True, populate_existing=True)
    if task.version != expected_version:
        raise conflict("version_conflict", "Someone else updated this task first.", current=TaskOut.model_validate(task).model_dump(mode="json"))
    if task.state == state:
        return task
    stage = await db.get(StageInstance, task.stage_id)
    if stage.status == "complete":
        raise conflict("stage_completed", f"'{stage.name}' is already complete.")

    # Who may do what.
    if not role_at_least(user.role, Role.member):
        raise forbidden("Viewers cannot change tasks.")
    if task.safety_critical:
        if source != "manual":
            raise forbidden("Safety-critical tasks must be confirmed by a person.")
        if state == "complete" and not role_at_least(user.role, Role.adult):
            raise forbidden("An adult must confirm safety-critical tasks.")
    if source == "sensor" and task.completion_policy != "sensor_may_complete":
        raise forbidden("This task does not accept sensor completion.")

    # Rules per target state.
    tasks = (await db.execute(select(TaskInstance).where(TaskInstance.cycle_id == cycle.id))).scalars().all()
    by_def = {t.task_def_id: t for t in tasks}
    if state == "complete":
        unmet = [by_def[d].title for d in task.depends_on if d in by_def and by_def[d].state not in SATISFIED]
        if unmet:
            raise conflict("dependencies_unmet", "Finish these first: " + ", ".join(unmet), waiting_for=unmet)
    if state == "skipped":
        if task.required:
            raise conflict("task_required", "Required tasks cannot be skipped.")
        if not (note and note.strip()):
            raise HTTPException(422, detail={"code": "reason_required", "message": "Say why it was skipped."})
    if state == "blocked" and not (note and note.strip()):
        raise HTTPException(422, detail={"code": "reason_required", "message": "Say what is blocking it."})

    previous = task.state
    _apply(db, task, state, user, note, source, previous)

    # Reopening a satisfied task invalidates everything that depended on it.
    if previous in SATISFIED and state not in SATISFIED:
        await _invalidate_dependents(db, task, tasks, by_def, user)

    if state == "complete":
        emit(db, "checklist.task.completed", {"cycle_id": str(cycle.id), "task_id": str(task.id), "title": task.title})
    emit(db, "checklist.task.updated", {"cycle_id": str(cycle.id), "task_id": str(task.id), "state": state})
    cycle.version += 1
    return task


def _apply(db, task: TaskInstance, state: str, user: User | None, note: str | None, source: str, previous: str,
           kind: str = "task.state_changed") -> None:
    task.state = state
    task.state_by = user.id if user else None
    task.state_at = now()
    task.source = source
    if note is not None:
        task.note = note.strip()
    task.version += 1
    db.add(TaskEvent(cycle_id=task.cycle_id, task_id=task.id, stage_id=task.stage_id, kind=kind,
                     from_state=previous, to_state=state, actor_id=user.id if user else None,
                     source=source, note=(note or "").strip()))


async def _invalidate_dependents(db, reopened: TaskInstance, tasks, by_def, user: User) -> None:
    dependents: dict[str, list[TaskInstance]] = {}
    for t in tasks:
        for dep in t.depends_on:
            dependents.setdefault(dep, []).append(t)
    queue = [reopened.task_def_id]
    seen = set()
    while queue:
        current = queue.pop()
        for t in dependents.get(current, []):
            if t.task_def_id in seen:
                continue
            seen.add(t.task_def_id)
            queue.append(t.task_def_id)
            if t.state in SATISFIED:
                stage = await db.get(StageInstance, t.stage_id)
                if stage.status == "complete":
                    continue
                locked = await db.get(TaskInstance, t.id, with_for_update=True, populate_existing=True)
                _apply(db, locked, "pending", user, f"Reset because '{reopened.title}' was reopened.", "manual",
                       locked.state, kind="task.invalidated")
                audit.record(db, "checklist.task.invalidated", actor_id=user.id, target=f"task:{t.id}",
                             detail={"because": str(reopened.id)})


async def assign_task(db: AsyncSession, task_id: uuid.UUID, user: User, expected_version: int,
                      assignee: uuid.UUID | None) -> TaskInstance:
    task = await db.get(TaskInstance, task_id)
    if task is None:
        raise not_found("Task")
    cycle = await lock_cycle(db, task.cycle_id)
    require_active(cycle)
    task = await db.get(TaskInstance, task_id, with_for_update=True, populate_existing=True)
    if task.version != expected_version:
        raise conflict("version_conflict", "Someone else updated this task first.")
    if assignee is not None and await db.get(User, assignee) is None:
        raise not_found("User")
    task.assign_user_id = assignee
    task.version += 1
    db.add(TaskEvent(cycle_id=cycle.id, task_id=task.id, stage_id=task.stage_id, kind="task.assigned",
                     actor_id=user.id, note=str(assignee) if assignee else "unassigned"))
    emit(db, "checklist.task.updated", {"cycle_id": str(cycle.id), "task_id": str(task.id)})
    cycle.version += 1
    return task


async def complete_stage(db: AsyncSession, cycle_id: uuid.UUID, stage_id: uuid.UUID, user: User) -> Cycle:
    cycle = await lock_cycle(db, cycle_id)
    require_active(cycle)
    if not role_at_least(user.role, Role.member):
        raise forbidden("Viewers cannot complete stages.")
    stages = (await db.execute(select(StageInstance).where(StageInstance.cycle_id == cycle.id)
                               .order_by(StageInstance.position))).scalars().all()
    stage = next((s for s in stages if s.id == stage_id), None)
    if stage is None:
        raise not_found("Stage")
    if stage.position != cycle.current_stage:
        raise conflict("not_current_stage", "Only the current stage can be completed.")
    tasks = (await db.execute(select(TaskInstance).where(TaskInstance.stage_id == stage.id))).scalars().all()
    open_required = [t.title for t in tasks if t.required and t.state not in SATISFIED]
    if open_required:
        raise conflict("stage_incomplete", "These required tasks are still open: " + ", ".join(open_required),
                       open_tasks=open_required)
    if stage.position + 1 < len(stages) and is_travel(stages[stage.position + 1]) and not is_travel(stage):
        reasons = [r for fn in _before_travel if (r := await fn(db, cycle, stage, stages[stage.position + 1]))]
        if reasons:
            raise conflict("not_ready_to_travel", " ".join(reasons), reasons=reasons)
    stage.status, stage.completed_by, stage.completed_at = "complete", user.id, now()
    db.add(TaskEvent(cycle_id=cycle.id, stage_id=stage.id, kind="stage.completed", actor_id=user.id, note=stage.name))
    if stage.position + 1 < len(stages):
        nxt = stages[stage.position + 1]
        nxt.status, nxt.started_at = "active", now()
        cycle.current_stage = nxt.position
    else:
        cycle.current_stage = len(stages)  # all stages done; waiting for explicit finish
    cycle.version += 1
    emit(db, "checklist.stage.completed", {"cycle_id": str(cycle.id), "stage_id": str(stage.id), "name": stage.name})
    return cycle


async def finish_cycle(db: AsyncSession, cycle_id: uuid.UUID, user: User, notes: str) -> Cycle:
    """Archive a fully completed cycle. The checklist then returns to 'camped'."""
    cycle = await lock_cycle(db, cycle_id)
    require_active(cycle)
    if not role_at_least(user.role, Role.adult):
        raise forbidden("An adult finishes the travel cycle.")
    pending = await db.scalar(select(func.count()).select_from(StageInstance).where(
        StageInstance.cycle_id == cycle.id, StageInstance.status != "complete"))
    if pending:
        raise conflict("stages_incomplete", "Complete every stage before finishing.")
    cycle.status, cycle.finished_by, cycle.finished_at = "completed", user.id, now()
    cycle.notes = notes
    cycle.version += 1
    db.add(TaskEvent(cycle_id=cycle.id, kind="cycle.completed", actor_id=user.id, note=notes))
    audit.record(db, "checklist.cycle.completed", actor_id=user.id, target=f"cycle:{cycle.id}")
    emit(db, "checklist.cycle.completed", {"cycle_id": str(cycle.id)})
    emit(db, "travel.cycle.completed", {"cycle_id": str(cycle.id), "reservation_ref": cycle.reservation_ref})
    return cycle


async def cancel_cycle(db: AsyncSession, cycle_id: uuid.UUID, user: User, reason: str) -> Cycle:
    cycle = await lock_cycle(db, cycle_id)
    require_active(cycle)
    if not role_at_least(user.role, Role.admin):
        raise forbidden("Only an admin can cancel a travel cycle.")
    cycle.status, cycle.finished_by, cycle.finished_at, cycle.cancel_reason = "cancelled", user.id, now(), reason
    cycle.version += 1
    db.add(TaskEvent(cycle_id=cycle.id, kind="cycle.cancelled", actor_id=user.id, note=reason))
    audit.record(db, "checklist.cycle.cancelled", actor_id=user.id, target=f"cycle:{cycle.id}", detail={"reason": reason})
    emit(db, "checklist.cycle.cancelled", {"cycle_id": str(cycle.id)})
    return cycle


# ---- read models -----------------------------------------------------------------
async def summaries(db: AsyncSession, cycles: list[Cycle]) -> list[CycleSummary]:
    if not cycles:
        return []
    ids = [c.id for c in cycles]
    counts = {
        row.cycle_id: (row.total, row.done)
        for row in await db.execute(
            select(TaskInstance.cycle_id, func.count().label("total"),
                   func.count().filter(TaskInstance.state.in_(SATISFIED)).label("done"))
            .where(TaskInstance.cycle_id.in_(ids)).group_by(TaskInstance.cycle_id))
    }
    stage_counts = dict((await db.execute(
        select(StageInstance.cycle_id, func.count()).where(StageInstance.cycle_id.in_(ids))
        .group_by(StageInstance.cycle_id))).all())
    versions = {v.id: v for v in (await db.execute(select(TemplateVersion).where(
        TemplateVersion.id.in_([c.template_version_id for c in cycles])))).scalars()}
    out = []
    for c in cycles:
        total, done = counts.get(c.id, (0, 0))
        v = versions[c.template_version_id]
        out.append(CycleSummary(
            id=c.id, template_id=c.template_id, template_version_id=c.template_version_id,
            template_version=v.version, template_name=v.name, name=c.name, status=c.status,
            current_stage=c.current_stage, stage_count=stage_counts.get(c.id, 0), tasks_total=total,
            tasks_done=done, started_by=c.started_by, started_at=c.started_at, finished_by=c.finished_by,
            finished_at=c.finished_at, cancel_reason=c.cancel_reason, notes=c.notes,
            reservation_ref=c.reservation_ref, version=c.version,
        ))
    return out


async def cycle_detail(db: AsyncSession, cycle: Cycle) -> CycleOut:
    (summary,) = await summaries(db, [cycle])
    stages = (await db.execute(select(StageInstance).where(StageInstance.cycle_id == cycle.id)
                               .order_by(StageInstance.position))).scalars().all()
    tasks = (await db.execute(select(TaskInstance).where(TaskInstance.cycle_id == cycle.id)
                              .order_by(TaskInstance.position))).scalars().all()
    stage_out = []
    for s in stages:
        so = StageOut.model_validate(s)
        so.tasks = [TaskOut.model_validate(t) for t in tasks if t.stage_id == s.id]
        stage_out.append(so)
    return CycleOut(**summary.model_dump(), stages=stage_out)


async def clear_default(db: AsyncSession) -> None:
    await db.execute(update(Template).values(is_default=False).where(Template.is_default.is_(True)))
