# Application 2 — RV Checklist
Independent local application, usable with all Control Center modules disabled. Goal: repeatable family setup and breakdown routine, shared progress, configurable templates, travel history.

## Workflow
Camped → T-24 preparation → T-12 preparation → breakdown → hitch/final inspection → traveling → arrival/exterior setup → interior setup → camped.
These are editable example stages, not approved equipment instructions. Allow interior/exterior parallel task groups and explicit dependencies. Support overnight, full hookup, boondocking and storage templates. Start a cycle manually or offer a prompt based on optional reservation events. Time and GPS may suggest stages, never silently complete safety gates.

## Data model
Template, immutable published template version, stage definition, task definition (title, instructions, group, order, dependencies, role/user assignment, required, safety-critical, completion policy), cycle instance, task instance, task event, user, optional reservation reference. Running cycles pin a template version; editing templates does not alter history. States: pending, in_progress, complete, skipped (optional only, with reason), blocked. Record actor, timestamp, manual/sensor source and notes. Use server transactions and optimistic concurrency/version checks. Real-time updates via WebSocket/SSE or polling fallback.

## Reset and progression
When all required tasks in a stage are satisfied, offer Complete stage. Safety-critical tasks require explicit authorized adult confirmation. Reopening a prerequisite invalidates dependent confirmations as appropriate and records audit event. Finish setup explicitly archives the entire cycle and returns to camped; create a fresh cycle with unchecked tasks when next departure is started. Never erase completed history or silently reset an unfinished cycle. Admin cancellation requires reason. Optional reservation integration suggests T-24/T-12 reminders based on configured planned departure (checkout is fallback), not mandatory deadlines.

## Screens
- Today: current mode, active stage, next stage, progress, assigned tasks, blockers.
- Active checklist: filter by person or group, large checkboxes, instructions, dependency status, stage completion.
- Template editor: reorder stages/tasks, add/remove tasks, assign roles, dependencies, required/safety flags, publish version.
- History: completed/cancelled cycles, timestamps, actor, duration, notes, export.
- Settings: family users, default template, reminder preferences, optional integrations.

## Seed content (placeholder only)
T-24: review route/reservation; prepare travel supplies.
T-12: pack loose belongings; prepare school/office equipment.
Breakdown: secure interior; prepare utilities; confirm slide clearance.
Hitch/final inspection: follow approved hitch procedure; adult verification; independent walkarounds.
Travel: confirm arrival and site assignment.
Arrival: follow approved positioning, chocking, leveling and utility procedures.
Interior setup: restore living areas; final inspection.

Do not treat this seed as a complete operational checklist. User will refine actual task order, equipment-specific instructions and family assignments separately. Sensor observations can suggest eligible noncritical completion; never substitute for hitch/slide/leveling safety confirmation.
