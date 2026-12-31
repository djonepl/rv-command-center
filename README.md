# RV Command Center

A self-hosted, local-first platform for running an RV. It has two applications that share one login and one server:

- **Control Center**: shows location, weather, reservations, a trip map of places stayed, internet, power and sensors at a glance. It only reads data, and it never operates equipment.
- **Checklist**: setup and breakdown procedures, family task assignments, travel stages and a history of completed cycles.

Everything runs on one Linux machine in the RV and works without internet. Each feature is a module that an admin can turn on or off at runtime, and turning a module off keeps its data.

> **Status:** Phases 1 to 4 are done: the foundation, the Checklist, the Control Center with a wall-tablet display, read-only integrations for Starlink, GL.iNet routers and UniFi Wi-Fi, and trip tools (places stayed and a travel map). Other equipment (power, tanks, sensors) still uses simulators until its hardware is connected. See [CHANGELOG.md](CHANGELOG.md).

## Quick start (on the RV server)

The stack publishes one HTTP port (default `8088`) and is meant to sit behind an existing reverse proxy such as Nginx Proxy Manager. Deploy it as a **Portainer stack** from this repository (compose path `deploy/docker-compose.yml`), or from the command line:

```bash
git clone https://github.com/djonepl/rv-command-center.git
cd rv-command-center
cp deploy/env.example deploy/.env      # then set POSTGRES_PASSWORD
make up
```

Open `http://<server-ip>:8088`. The first visit asks you to create the admin account. [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) covers the Portainer steps, a local hostname (AdGuard Home or Pi-hole), HTTPS through Nginx Proxy Manager, and backups.

## Common commands

| Command | What it does |
| --- | --- |
| `make up` | Build and start everything |
| `make down` | Stop everything (data is kept) |
| `make logs` | Follow logs |
| `make backup` | Save a database backup to `backups/` |
| `make restore FILE=backups/<file>.dump` | Restore a backup |
| `make seed-demo` | Add placeholder demo users (demo mode only) |
| `make test` | Run all tests (development) |

## Documentation

- [docs/CHECKLIST.md](docs/CHECKLIST.md): how the Checklist works (for the family)
- [docs/CONTROL-CENTER.md](docs/CONTROL-CENTER.md): setting up equipment, stays, alerts and the wall tablet
- [docs/TV-MODE.md](docs/TV-MODE.md): RVCC on a television with only the remote: setup on each TV, ambient pictures, settings
- [docs/MAINTENANCE.md](docs/MAINTENANCE.md): vehicles, scheduled maintenance, the service log and reminders
- [docs/HOME-ASSISTANT.md](docs/HOME-ASSISTANT.md): connecting Home Assistant (Argus) and the propane module
- [docs/TBB-POWER.md](docs/TBB-POWER.md): the TBB solar charger and inverter through Home Assistant
- [docs/COMPASS.md](docs/COMPASS.md): Grand Design Compass Connect lights, holding tanks and gateway health through Home Assistant
- [docs/NOTIFICATIONS.md](docs/NOTIFICATIONS.md): Atlas notifications on phones, screens and speakers: set-up, rules, limits, going back
- [docs/PRESENCE.md](docs/PRESENCE.md): who is home, where Atlas speaks, leaving and coming home, Pet Mode and its limits
- [docs/AWNINGS.md](docs/AWNINGS.md): the awnings: set-up, calibration, wind warnings, travel check, and what RVCC refuses to move
- [integrations/onecontrol](integrations/onecontrol/README.md): a read-only test copy of the OneControl integration for Argus, separate from RVCC
- [docs/WATER.md](docs/WATER.md): the water flow meter through Home Assistant: how gallons are counted, history, deploying and going back
- [docs/SHOPPING-AND-CAMERAS.md](docs/SHOPPING-AND-CAMERAS.md): Buy Me a Pie shopping lists and Blink security cameras through Home Assistant
- [docs/SMART-OUTLETS.md](docs/SMART-OUTLETS.md): smart plugs of any make (Wyze Outdoor Plug first) through Home Assistant: control, energy, Wi-Fi, schedules, checklist
- [docs/ATLAS.md](docs/ATLAS.md): talking to Atlas with the microphone, and his offline voice for announcements: personality, phrase library, family profiles, optional OpenAI with a budget, voice set-up, fallback to Piper, rollback
- [docs/ANNOUNCEMENTS.md](docs/ANNOUNCEMENTS.md): spoken alerts on Home Assistant speakers (Piper TTS, Sonos announce): filters, quiet hours, repeats, manual and test announcements, history
- [docs/EMAIL-REPORTS.md](docs/EMAIL-REPORTS.md): weekly and stay reports by email through Mailgun: setup, schedule, retries
- [docs/SONOS.md](docs/SONOS.md): Sonos Now Playing card through Home Assistant: artwork, progress, speaker selector, playback controls
- [docs/NETWORK-USAGE.md](docs/NETWORK-USAGE.md): Starlink and Cellular data usage, device traffic, data plans and stays, read-only from the rvcc-archive collector (mount, permissions, SELinux)
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): how the system fits together
- [docs/MODULES.md](docs/MODULES.md): the module contract and how to add a module
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md): installing, updating, backups, HTTPS
- [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md): running locally and testing
- [docs/decisions/](docs/decisions/): short records of key design decisions
- [docs/handoff/](docs/handoff/): the original requirements and mockup

## Safety

The integrations are read-only, with one exception: the Compass Connect module can switch and dim the RV's lights (and, from a later version, the water pump and tank heater) through Home Assistant, after checking each request against its settings. The system never operates slides, awnings, jacks, the leveler, the generator, propane or any other equipment. The checklist demo templates are examples and are not approved procedures. Weather alerts supplement your official warnings and do not replace them.
