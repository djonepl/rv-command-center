# Architecture
Suggested defaults (not mandatory): Debian or Proxmox host, Docker Compose, FastAPI, React/TypeScript PWA, PostgreSQL, optional MQTT broker, separate Home Assistant OS instance. Use HTTPS for secure browser features; local DNS rv.home.arpa with trusted certificate or another locally trusted hostname. No public inbound exposure by default. Remote access via VPN if needed.

## Module contract
Each trusted, locally installed module declares a stable ID, version, dependencies, settings schema, permissions, navigation entries, dashboard cards, API routes, background jobs and migrations. Registry stores installed/enabled/configured/health state. Enable validates dependencies; disable stops jobs/subscriptions, removes navigation and cards, rejects module API access and preserves data. Block disabling required dependencies or offer explicit cascade. Do not support arbitrary uploaded executable plugins in MVP. Shared core remains enabled. Separate configuration from secrets; encrypt or restrict secret storage and redact logs.

Core owns users, roles (admin/adult/member/viewer), module registry, settings, audit, notifications, dashboard layout, database and backups. Modules own their data and migrations. Communicate via versioned interfaces and typed events rather than cross-module table writes. Example events: reservation.updated, telemetry.updated, checklist.task.completed, travel.cycle.completed. Optional consumers must tolerate absent modules. Use transactional outbox or equivalent durable delivery for important events, idempotent handlers and authorization server-side.

Suggested layout: apps/web, apps/api, modules/control_center, modules/checklist, modules/location, modules/weather, modules/reservations, modules/network, modules/power, modules/rv_sensors, packages/contracts, deploy, tests. Use a modular monolith initially, not microservices. Module enable/disable is runtime configuration; adding code requires a trusted deployment.

## UI
Dark/light theme, large touch targets, responsive grid, sidebar or mobile bottom navigation. Dashboard cards can be reordered/hidden per user; module settings are admin-only. Clearly distinguish live, stale, offline, demo and unconfigured data. Never represent missing sensor values as zero or safe. Use last updated timestamps. Local server is source of truth; PWA caches assets and read-only snapshots; if LAN unavailable show disconnected state and do not pretend writes succeeded. Offline write queue is optional later with explicit conflict handling.

## Delivery
1. Shared shell, authentication, module registry, database, demo fixtures, backup/restore.
2. Checklist templates, instances, stages, assignments, history and concurrency tests.
3. Control Center cards with mock providers and settings.
4. Reservation/calendar, GPS, weather, router and Home Assistant adapters.
5. Optional notifications, maintenance and additional sensors.

Test disabling/re-enabling modules, dependency checks, simultaneous task edits, restart persistence, network loss, stale readings, backup restore, timezone changes and duplicate events. Provide compose config, env.example, migrations, seed script and documented commands. Avoid overbuilding before MVP.
