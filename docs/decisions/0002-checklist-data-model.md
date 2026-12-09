# 0002: Checklist data model

Date: 2026-12-09 · Status: accepted

## Decision

- **Template drafts are one validated JSON document** (`checklist_templates.draft`), checked against the `TemplateContent` schema. Stages and tasks inside it carry stable string ids.
- **Publishing copies the draft into `checklist_template_versions`**, which is immutable. Each publish gets the next version number.
- **Starting a cycle copies each stage and task definition into instance rows** (`checklist_stage_instances` and `checklist_task_instances`), and the cycle records which version it pinned.
- **Every change is appended to `checklist_task_events`.** That log is the history and the audit trail.
- **Every mutation locks the cycle row** (`SELECT … FOR UPDATE`) and checks the task's `version`. A mismatch returns `409 version_conflict` with the current task.
- **A partial unique index** (`status = 'active'`) guarantees at most one active cycle, even if two devices press Start at the same moment.

## Why

The template editor saves the whole structure at once, so a single document avoids a dozen draft tables and their ordering columns. Validation runs in one place, and a draft may contain problems that are only reported, not blocked, until publish. Copying definitions into instances means history stays readable even after a template changes or is archived, and the task screens need no joins against version JSON.

## Consequences

- Reporting across tasks uses the instance tables, not the template JSON.
- Renaming a task in a template affects only cycles started after the next publish. This is intended.
