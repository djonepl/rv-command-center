# Architecture

RV Command Center is a **modular monolith**: one backend process, one database and one web app. The modules inside it are cleanly separated. Requirements come from [handoff/](handoff/).

```
Browser (PWA: desktop, wall tablet, phone)
   │  HTTPS
Your reverse proxy (e.g. Nginx Proxy Manager: hostname + certificate)
   │  HTTP, one port (default 8088); REST + WebSocket (/api, /api/ws)
web container: Caddy (static web app, passes /api through)
   │
FastAPI process ──────────────────────────────────────────────
   │  Shared core (always on)          Modules (switchable)
   │   users, roles, sessions           control_center (app 1)
   │   module registry + settings       checklist      (app 2)
   │   audit log                        later: location, weather,
   │   event bus + outbox                reservations, network,
   │   WebSocket hub                     power, rv_sensors …
   │
PostgreSQL (each module owns its tables, prefixed with its id)
```

## Core

| Part | Where | Notes |
| --- | --- | --- |
| Users and roles | `rvcc/core/models.py`, `routes/users.py` | Roles are `admin` > `adult` > `member` > `viewer`. People are deactivated, never deleted, so history keeps its authors. |
| Sessions | `routes/auth.py` | Random token in an httpOnly SameSite=Lax cookie. Only a SHA-256 hash is stored. Sessions are revoked on password reset or deactivation. |
| Module registry | `core/registry.py`, `routes/modules.py` | Stores whether each module is enabled, its settings (secrets kept in a separate column) and its health. |
| Audit log | `core/audit.py` | Every security- or configuration-relevant change, written in the same transaction as the change itself. |
| Events | `core/events.py` | `emit()` writes to `core_outbox` in the caller's transaction. A dispatcher then delivers each event to handlers of enabled modules and to every connected browser. |
| Realtime | `core/realtime.py`, `/api/ws` | One WebSocket per browser. The web app refreshes its cached data when it receives an event, and refreshes everything after a reconnect. |

## Checklist module

Tables are prefixed `checklist_`. Templates keep an editable JSON draft, and publishing creates an immutable version. A travel cycle pins one version and copies its stages and tasks into instance rows, and every change is appended to an event log. Each change locks the cycle row and checks the task version, and a partial unique index allows only one active cycle. See [CHECKLIST.md](CHECKLIST.md) for the rules and [decisions/0002-checklist-data-model.md](decisions/0002-checklist-data-model.md) for the reasoning.

Events published: `checklist.cycle.started`, `checklist.task.updated`, `checklist.task.completed`, `checklist.stage.completed`, `checklist.cycle.completed`, `checklist.cycle.cancelled`, `checklist.template.updated`, `checklist.template.published`, `travel.cycle.completed`.

## Rules modules follow

- A module reads and writes only its own tables. It talks to other modules through typed events (for example `checklist.task.completed`) or their versioned API, never through their tables.
- Event handlers are idempotent, because an event can be delivered twice after a crash.
- A module must work when any module it does not declare in `depends_on` is missing or disabled.
- Authorization is always checked on the server.

## Data states

The Control Center (Phase 3) labels every reading as **live**, **stale**, **offline**, **demo** or **unconfigured**, and shows when it was last updated. A missing value is never shown as zero or as safe.

## Offline behaviour

The server on the RV LAN is the source of truth. The PWA caches the app shell only. When the server is unreachable, the app shows a red **Disconnected** banner, and any write fails with "Nothing was saved" rather than pretending to succeed. An offline write queue is deliberately left for later.

## Why not microservices

One household, one server and a handful of users do not need network hops between services. Module boundaries are enforced in code (see [MODULES.md](MODULES.md)), so a module could be split out later if that ever became necessary. See [decisions/0001-modular-monolith.md](decisions/0001-modular-monolith.md).
