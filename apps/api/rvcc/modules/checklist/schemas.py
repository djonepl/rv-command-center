import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from rvcc.core.models import Role

TaskState = Literal["pending", "in_progress", "complete", "skipped", "blocked"]
CompletionPolicy = Literal["manual", "sensor_may_complete"]
ID = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")


# ---- template content (the editable document) -------------------------------
class TaskDef(BaseModel):
    id: str = ID
    title: str = Field(min_length=1, max_length=200)
    instructions: str = Field(default="", max_length=5000)
    group: str | None = Field(default=None, max_length=60)
    required: bool = True
    safety_critical: bool = False
    # manual: a person ticks it. sensor_may_complete: a sensor reading may suggest
    # completion (never allowed for safety-critical tasks).
    completion_policy: CompletionPolicy = "manual"
    depends_on: list[str] = Field(default_factory=list)
    assign_role: Role | None = None
    assign_user_id: uuid.UUID | None = None


class StageDef(BaseModel):
    id: str = ID
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    # Parallel task groups within the stage, for example Interior and Exterior.
    groups: list[str] = Field(default_factory=list)
    tasks: list[TaskDef] = Field(default_factory=list)


class TemplateContent(BaseModel):
    stages: list[StageDef] = Field(default_factory=list)


class Issue(BaseModel):
    path: str
    message: str


def validate_content(content: TemplateContent) -> list[Issue]:
    """Semantic checks. Drafts may have issues; publishing requires none."""
    issues: list[Issue] = []
    if not content.stages:
        issues.append(Issue(path="stages", message="Add at least one stage."))
    stage_ids: set[str] = set()
    task_stage: dict[str, int] = {}
    for si, stage in enumerate(content.stages):
        if stage.id in stage_ids:
            issues.append(Issue(path=f"stages[{si}].id", message=f"Duplicate stage id {stage.id}."))
        stage_ids.add(stage.id)
        if not stage.tasks:
            issues.append(Issue(path=f"stages[{si}]", message=f"Stage '{stage.name}' has no tasks."))
        for ti, task in enumerate(stage.tasks):
            where = f"stages[{si}].tasks[{ti}]"
            if task.id in task_stage:
                issues.append(Issue(path=f"{where}.id", message=f"Duplicate task id {task.id}."))
            task_stage[task.id] = si
            if task.group and stage.groups and task.group not in stage.groups:
                issues.append(Issue(path=f"{where}.group", message=f"'{task.title}' uses group '{task.group}', which the stage does not list."))
            if task.safety_critical and task.completion_policy != "manual":
                issues.append(Issue(path=f"{where}.completion_policy", message=f"Safety-critical task '{task.title}' must be confirmed by a person."))
            if task.safety_critical and not task.required:
                issues.append(Issue(path=f"{where}.required", message=f"Safety-critical task '{task.title}' must be required."))
    titles = {t.id: t.title for s in content.stages for t in s.tasks}
    graph: dict[str, list[str]] = {}
    for si, stage in enumerate(content.stages):
        for ti, task in enumerate(stage.tasks):
            graph[task.id] = task.depends_on
            for dep in task.depends_on:
                where = f"stages[{si}].tasks[{ti}].depends_on"
                if dep not in task_stage:
                    issues.append(Issue(path=where, message=f"'{task.title}' depends on a task that does not exist."))
                elif task_stage[dep] > si:
                    issues.append(Issue(path=where, message=f"'{task.title}' depends on '{titles[dep]}' in a later stage."))
                elif dep == task.id:
                    issues.append(Issue(path=where, message=f"'{task.title}' depends on itself."))
    # Cycle detection (depth-first search).
    visiting, done = set(), set()

    def visit(node: str, chain: list[str]) -> None:
        if node in done or node not in graph:
            return
        if node in visiting:
            loop = chain[chain.index(node):] + [node]
            issues.append(Issue(path="stages", message="Circular dependency: " + " → ".join(titles.get(n, n) for n in loop)))
            return
        visiting.add(node)
        for dep in graph[node]:
            if dep != node:
                visit(dep, chain + [node])
        visiting.discard(node)
        done.add(node)

    for node in graph:
        visit(node, [])
    return issues


# ---- template API ----------------------------------------------------------------
class TemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: str = Field(default="custom", max_length=40)
    description: str = Field(default="", max_length=2000)
    content: TemplateContent = Field(default_factory=TemplateContent)


class TemplateUpdateIn(TemplateIn):
    draft_version: int


class PublishIn(BaseModel):
    notes: str = Field(default="", max_length=2000)


class TemplateSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    kind: str
    description: str
    is_default: bool
    archived: bool
    draft_version: int
    draft_dirty: bool
    latest_version: int | None
    updated_at: datetime


class TemplateOut(TemplateSummary):
    content: TemplateContent
    issues: list[Issue]


class VersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    template_id: uuid.UUID
    version: int
    name: str
    notes: str
    published_by: uuid.UUID | None
    published_at: datetime


class VersionDetailOut(VersionOut):
    content: TemplateContent


# ---- cycle API -------------------------------------------------------------------
class CycleStartIn(BaseModel):
    template_id: uuid.UUID
    name: str | None = Field(default=None, max_length=160)
    reservation_ref: str | None = Field(default=None, max_length=120)


class TaskStateIn(BaseModel):
    state: TaskState
    version: int
    note: str | None = Field(default=None, max_length=2000)


class TaskAssignIn(BaseModel):
    version: int
    assign_user_id: uuid.UUID | None = None


class CycleCancelIn(BaseModel):
    reason: str = Field(min_length=3, max_length=2000)


class CycleFinishIn(BaseModel):
    notes: str = Field(default="", max_length=4000)


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    stage_id: uuid.UUID
    task_def_id: str
    position: int
    title: str
    instructions: str
    group: str | None
    required: bool
    safety_critical: bool
    completion_policy: str
    depends_on: list[str]
    assign_role: str | None
    assign_user_id: uuid.UUID | None
    state: TaskState
    state_by: uuid.UUID | None
    state_at: datetime | None
    source: str
    note: str
    version: int


class StageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    stage_def_id: str
    position: int
    name: str
    description: str
    groups: list[str]
    status: str
    started_at: datetime | None
    completed_by: uuid.UUID | None
    completed_at: datetime | None
    tasks: list[TaskOut] = Field(default_factory=list)


class CycleSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    template_id: uuid.UUID
    template_version_id: uuid.UUID
    template_version: int
    template_name: str
    name: str
    status: str
    current_stage: int
    stage_count: int
    tasks_total: int
    tasks_done: int
    started_by: uuid.UUID | None
    started_at: datetime
    finished_by: uuid.UUID | None
    finished_at: datetime | None
    cancel_reason: str | None
    notes: str
    reservation_ref: str | None
    version: int


class CycleOut(CycleSummary):
    stages: list[StageOut]


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    task_id: uuid.UUID | None
    stage_id: uuid.UUID | None
    kind: str
    from_state: str | None
    to_state: str | None
    actor_id: uuid.UUID | None
    source: str
    note: str
    at: datetime
