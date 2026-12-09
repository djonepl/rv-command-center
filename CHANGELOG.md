# Changelog

All notable changes are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.2.1] - 2026-12-09

### Fixed
- Portainer's **Pull and redeploy** now rebuilds the images. Before, it reused the images from the first deploy, so updates never reached the server. Images are now named `rvcc-api:local` and `rvcc-web:local` and rebuilt on every deploy.
- Browsers and the kiosk tablet now pick up new versions on their own. The app shell is never cached by the browser, and the app checks the server version every five minutes (and when the screen wakes) and reloads once when it changes.

### Added
- **Account** shows both the server and the app version.
- A test that keeps the API and web versions in step.

## [0.2.0] - 2026-12-09

Phase 2: Checklist MVP.

### Added
- Checklist templates with stages, parallel groups (for example Interior and Exterior) and tasks. Each task has instructions, a group, an assignment (a role or a person), required and safety-critical flags, a completion policy and "must wait for" dependencies.
- A template editor: reorder, add and remove stages and tasks, save drafts with live validation (circular or invalid dependencies, empty stages, safety rules), publish numbered immutable versions with notes, copy an old version back into the draft, duplicate, archive, and set a default.
- Travel cycles that pin a template version. Only one cycle runs at a time, and editing a template never changes a running or past cycle.
- Task states (not started, in progress, done, skipped, blocked), with reasons for skip and block, and a record of who and when.
- Safety-critical tasks that only an adult can confirm and a sensor never can.
- Reopening a task resets the tasks that depended on it, and the reset is logged.
- Stage completion once all required tasks are done, then an explicit **Finish and archive** that returns the checklist to camped. Admins can cancel a cycle with a reason.
- A Today screen with the current stage, next stage, progress, blockers, a filter by person or group, and large touch checkboxes.
- Live sync across devices, and a "first change wins" conflict check with an automatic reload.
- History of finished and cancelled cycles, with durations, a per-task record, a timeline, and CSV or JSON export.
- Four editable example templates (full hookup, overnight, boondocking, storage). They are clearly labelled as examples and are not approved procedures.
- `docs/CHECKLIST.md` user guide and ADR 0002.

## [0.1.0] - 2026-12-09

Phase 1: shared foundation.

### Added
- First-run setup that creates the admin account, sign in and out, and password change.
- Household users with roles (admin, adult, member, viewer), colours, and deactivation that keeps history. The last active admin is protected.
- Module registry: enable and disable at runtime, dependency checks with an optional cascade, per-module settings validated against a schema, secrets stored apart and redacted, a health status and a "Test connection" hook. Disabling a module keeps all of its data.
- Control Center and Checklist registered as two independent apps (placeholder pages until Phases 2 and 3).
- An audit log of logins, user changes and module changes.
- Typed events with a transactional outbox, retries and idempotent delivery.
- Live updates over WebSocket, with a connection indicator and a "server unreachable, nothing saved" banner.
- A responsive web app (PWA): sidebar on desktop and tablet, bottom navigation on phones, and dark, light or device theme.
- Docker Compose deployment (Postgres, API, web) that publishes a single HTTP port (default 8088), so it fits behind an existing reverse proxy such as Nginx Proxy Manager. It can be deployed as a Portainer stack straight from the repository. Standalone HTTPS with Caddy's local CA is optional. There is also an optional MQTT profile.
- Sign-in cookies are marked Secure automatically when the browser uses HTTPS, including behind a reverse proxy.
- `make backup` and `make restore`, plus a demo user seed.
- Backend tests (pytest), front-end tests (Vitest) and a GitHub Actions CI workflow.
- Documentation: architecture, modules, deployment, development and decision records.
