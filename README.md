# RV Command Center

A self-hosted, local-first platform for running an RV. It has two applications that share one login and one server:

- **Control Center**: shows location, weather, reservations, internet, power and sensors at a glance. It only reads data, and it never operates equipment.
- **Checklist**: setup and breakdown procedures, family task assignments, travel stages and a history of completed cycles.

Everything runs on one Linux machine in the RV and works without internet. Each feature is a module that an admin can turn on or off at runtime, and turning a module off keeps its data.

> **Status:** Phase 1 (foundation) is done. The Checklist engine is Phase 2, and Control Center cards with simulated data are Phase 3. See [CHANGELOG.md](CHANGELOG.md).

## Quick start (on the RV server)

```bash
git clone https://github.com/djonepl/rv-command-center.git
cd rv-command-center
cp deploy/env.example deploy/.env      # then edit POSTGRES_PASSWORD and the hostname
make up
```

Open `https://rv.home.arpa` (or the hostname you chose). The first visit asks you to create the admin account. Full instructions, including how to trust the local HTTPS certificate on phones and tablets, are in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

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

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): how the system fits together
- [docs/MODULES.md](docs/MODULES.md): the module contract and how to add a module
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md): installing, updating, backups, HTTPS
- [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md): running locally and testing
- [docs/decisions/](docs/decisions/): short records of key design decisions
- [docs/handoff/](docs/handoff/): the original requirements and mockup

## Safety

The integrations are read-only, and the system never operates slides, awnings, jacks, propane or any other equipment. The checklist demo templates are examples and are not approved procedures. Weather alerts supplement your official warnings and do not replace them.
