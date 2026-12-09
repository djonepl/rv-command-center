# Development

You need Python 3.12+, Node 22+ and Docker (for Postgres).

```bash
make dev-setup          # .venv + npm install
make dev-db             # Postgres on localhost:5432 (user/password rvcc)
docker exec rvcc-dev-db createdb -U rvcc rvcc_test
make dev-api            # http://localhost:8000  (API docs at /docs)
make dev-web            # http://localhost:5173  (proxies /api to :8000)
```

The API reads `RVCC_*` environment variables (see `apps/api/rvcc/config.py`). The defaults match `make dev-db`.

## Tests

```bash
make test-api           # pytest against the rvcc_test database (it is wiped each run)
make test-web           # TypeScript check + Vitest
```

The backend tests cover login and first-run setup, roles, optimistic version checks, module enable/disable with dependencies and cascade, settings that survive a disable, redaction of secrets, the audit trail, event delivery and retry, registry state that survives a restart, and the checklist rules: template validation, version pinning, dependencies, safety-critical roles, skip and block reasons, reopen invalidation, stage completion, finish and cancel, simultaneous edits and simultaneous starts, restart persistence, and data kept when the module is disabled.

## Migrations

```bash
cd apps/api
../../.venv/bin/alembic revision --autogenerate -m "checklist: templates"
../../.venv/bin/alembic upgrade head
```

Review every generated migration before you commit it.

## Conventions

- Record every user-visible change in `CHANGELOG.md` under **Unreleased**.
- Table names are prefixed with the owning module's id (`core_`, `checklist_`, …).
- API errors use `{"detail": {"code": "...", ...}}` so that the web app can show a friendly message.
