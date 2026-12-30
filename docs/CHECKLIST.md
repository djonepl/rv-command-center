# Checklist: how it works

The Checklist app is the family's shared setup and breakdown routine. It runs on its own and does not need the Control Center.

## Terms

| Term | Meaning |
| --- | --- |
| **Template** | A routine for one kind of stay, such as full hookup, overnight, boondocking or storage. It is made of stages, and each stage holds tasks. |
| **Draft** | The editable copy of a template. Saving a draft never affects anyone's checklist. |
| **Version** | A frozen copy of the draft, created when you **Publish**. Versions are numbered 1, 2, 3 and so on, and are never changed. |
| **Travel cycle** | One run through a template, from the first preparation task to the end of interior setup. It pins the template version it started with. |
| **Camped** | No travel cycle is running. |

## A travel cycle

1. **Start.** An adult picks a template on the **Today** tab and starts a cycle. Every task starts unchecked. Only one cycle can run at a time.
2. **Work through the stages.** Anyone with the member role or above can tick tasks, and every open device sees each change within a second or two. Tasks can be filtered by person or by group (for example Interior and Exterior), so that groups can work in parallel.
3. **Complete each stage.** Once every required task in the current stage is done, **Complete stage** becomes available and the next stage becomes active.
4. **Finish and archive.** After the last stage, an adult presses **Finish and archive**. The cycle moves to **History** and the checklist returns to **Camped**. The next departure starts a fresh cycle, and nothing is ever reset in place.

An admin can **cancel** an unfinished cycle. A reason is required, and the cancelled cycle stays in History.

## Task rules

| Rule | Detail |
| --- | --- |
| States | Not started, In progress, Done, Skipped, Blocked |
| Required tasks | Cannot be skipped. A stage cannot be completed while any are open. |
| Optional tasks | Can be skipped, but a reason is required. |
| Blocked | A reason is required, such as "waiting for laundry". The reason shows on the Today screen. |
| Dependencies ("must wait for") | A task can only be ticked once the tasks it waits for are done. They can be in the same stage or an earlier one. |
| Safety-critical | Only an **adult** or **admin** can confirm the task. A sensor can never complete it. Safety-critical tasks are always required. |
| Reopening | Unticking a task also resets every later task that depended on it, and records why. Tasks in completed stages are locked. |
| Assignments | A task can be assigned to a role (any adult, any member) or a person. Adults can reassign tasks during a cycle. |
| Conflicts | If two people change the same task at once, the first change wins. The second person's screen reloads and shows what happened, so nothing is silently overwritten. |

**Before travel:** the stage before a travel stage (named Travel, Driving, On the road, En route or Transit) also needs both awnings confirmed as retracted, if RVCC follows them ([AWNINGS.md](AWNINGS.md#travel)).

## Roles

| Role | Can do |
| --- | --- |
| Viewer | See everything, change nothing |
| Member | Tick, start, block and skip tasks, and complete stages |
| Adult | Everything a member can, plus confirm safety-critical tasks, start and finish cycles, edit and publish templates, and reassign tasks |
| Admin | Everything, plus cancel cycles, and manage users and modules |

## Editing templates

On the **Templates** tab, open a template and:

- rename, reorder, add or remove stages
- set parallel groups per stage (comma separated)
- add, reorder or remove tasks, and set the title, instructions, group, assignment, required, safety-critical and "must wait for" for each one

Then click **Save draft**. Any problems are listed, such as a circular dependency or a stage with no tasks. When the list is clear, click **Publish new version** and add a short note. New cycles use the newest version, while running and past cycles keep theirs. **Copy into draft** in the version history brings back an older version.

**Duplicate** makes a new template from an existing one. **Archive** hides a template from the start list, but history keeps it.

## Example templates

**Add examples** creates four demonstration templates: full hookup, overnight stop, boondocking and storage. Their tasks are placeholders based on the original handoff and **are not approved equipment procedures**. Edit them, or build your own, to match your RV and your family.

## History and export

The **History** tab lists finished and cancelled cycles with their duration and task counts. Each cycle shows who did what and when, plus a full timeline. **Export CSV** and **Export JSON** download the record.
