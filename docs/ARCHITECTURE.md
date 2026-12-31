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
   │   users, roles, sessions           control_center (app 1: telemetry, equipment, layouts)
   │   module registry + settings       checklist      (app 2)
   │   audit log                        power, rv_sensors, location, weather,
   │   event bus + outbox               network, alerts (need control_center)
   │   WebSocket hub                    reservations (stands alone)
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

## Control Center modules

`control_center` owns the **telemetry store** and the **equipment list**. Provider modules depend on it and use its Python API (`telemetry.write`, `telemetry.latest`, `providers.polling_job`, `equipment_for`) instead of reaching into its tables directly.

| Module | Provides | Phase 3 provider |
| --- | --- | --- |
| `power` | Batteries, solar, shore, loads, voltage, inverter state | Simulated |
| `rv_sensors` | Tanks, temperatures, humidity, leak and door sensors | Simulated |
| `location` | Position, place name, moving or parked, time zone, elevation, map link | Simulated, manual, router GPS (gpsd), Starlink GPS, or a phone; place lookup via OpenStreetMap Nominatim and Open-Meteo (cached) |
| `weather` | Conditions, wind, 3-day forecast, weather alerts | Simulated, or Open-Meteo at the current position with weather.gov alerts (cached). On a travel day the `trips` module also asks a Valhalla server for the route and Open-Meteo for the weather along it |
| `network` | Active WAN, failover, cellular signal, latency, speed, usage | Simulated, or GL.iNet 4.x router |
| `starlink` | Dish state, latency, speed, obstructions, alerts, GPS | Simulated, or the dish's local gRPC API |
| `unifi` | Wi-Fi access points and clients | Simulated, or a UniFi controller (API key) |
| `alerts` | Raises and clears alerts from thresholds, weather, internet failover, Starlink and Wi-Fi | Built in |
| `reservations` | Campground stays, nights and countdowns | Entered by hand |

**Telemetry contract.** Every reading has `entity_id`, `value`, `unit`, `observed_at`, `received_at`, `quality`, `source` and `freshness_seconds`. The latest value per entity is kept in `cc_readings`, and numeric values keep 7 days of history in `cc_reading_history`. Canonical units are °C, %, W and V; screens convert to the household's display units.

**Real devices** are read through clients in `rvcc/adapters/` (`glinet.py`, `starlink.py`, `unifi.py`). They only call read methods and never change device settings. Passwords and API keys are module settings of type `SecretStr`: stored apart, never returned by the API, and passed only to the module's own polling job. A real provider that is selected but not set up reports "Not set up yet" as module health instead of an error.

**Equipment is data.** Tanks, batteries and sensors are rows in `cc_equipment`, managed under Control Center > Readings. Nothing about a particular RV is in the code. Each row's `source_key` will tell a real adapter where to read it (Phase 4).

**Live updates.** Providers write readings, then broadcast a `telemetry.updated` event straight to browsers (telemetry is high volume and replaceable, so it skips the outbox). Alerts and reservations use the durable outbox (`alert.raised`, `alert.cleared`, `alert.acknowledged`, `reservation.updated`). Screens also poll once a minute as a safety net.

**Wall display.** `/kiosk` is a full-screen, always-dark dashboard with a large clock. It dims during the night window, keeps the screen awake where the browser allows it, and reloads itself after a server update. A device marked as the wall display returns to `/kiosk` after a period with no touches. Sessions slide (each use extends them), so the tablet stays signed in.

## Rules modules follow

- A module reads and writes only its own tables. It talks to other modules through typed events (for example `checklist.task.completed`) or their versioned API, never through their tables.
- Event handlers are idempotent, because an event can be delivered twice after a crash.
- A module must work when any module it does not declare in `depends_on` is missing or disabled.
- Authorization is always checked on the server.

## Data states

The Control Center labels every reading as **live**, **demo** (simulated), **stale** (older than its freshness limit, shown with its age), **offline** (bad reading) or **not set up** (nothing provides it, or its module is off). A missing value is never shown as zero or as safe, and alerts are never raised from stale or missing values.

## Offline behaviour

The server on the RV LAN is the source of truth. The PWA caches the app shell only. When the server is unreachable, the app shows a red **Disconnected** banner, and any write fails with "Nothing was saved" rather than pretending to succeed. An offline write queue is deliberately left for later.

## Why not microservices

One household, one server and a handful of users do not need network hops between services. Module boundaries are enforced in code (see [MODULES.md](MODULES.md)), so a module could be split out later if that ever became necessary. See [decisions/0001-modular-monolith.md](decisions/0001-modular-monolith.md).
