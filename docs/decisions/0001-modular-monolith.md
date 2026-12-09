# 0001: Modular monolith, one stack

Date: 2026-12-09 · Status: accepted

## Decision

Build both applications as modules of a single FastAPI + PostgreSQL + React deployment, run with Docker Compose. Lukas approved the stack, the single stack and the x86 target on 2026-12-09.

## Details

- **One process and one worker.** The module registry and the event dispatcher live in memory, and a single worker easily handles a family's traffic. If multiple workers are ever needed, registry changes would be broadcast via Postgres `LISTEN/NOTIFY`.
- **One Alembic history** with table names prefixed by module, rather than one migration branch per module (the proposal suggested branches). With a few in-tree modules, branches add ordering complexity for no benefit. Revisit this if modules are ever shipped separately.
- **Session cookies rather than JWT**, so sessions can be revoked instantly and nothing needs a separate auth service.
- **Transactional outbox** for events, because cross-module reactions (such as a checklist prompt from a reservation) must not be lost when the server restarts.

## Consequences

Adding a module requires a code deploy, which is intended: modules are trusted code. Disabling a module is runtime configuration and never touches its data.
