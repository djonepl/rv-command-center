# Changelog

All notable changes are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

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
