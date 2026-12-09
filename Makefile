# Common commands. Production commands run from the repository root on the RV server.
COMPOSE = docker compose -f deploy/docker-compose.yml --env-file deploy/.env
VENV ?= .venv
PY = $(abspath $(VENV))/bin/python

.PHONY: help up down restart logs ps seed-demo create-admin backup restore \
        dev-setup dev-db dev-api dev-web test test-api test-web

help: ## List commands
	@grep -E '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | awk -F':.*?## ' '{printf "  %-14s %s\n", $$1, $$2}'

# ---- production (Docker Compose) -------------------------------------------
up: ## Build and start everything
	$(COMPOSE) up -d --build
down: ## Stop everything (data is kept)
	$(COMPOSE) down
restart: ## Restart all containers
	$(COMPOSE) restart
logs: ## Follow logs
	$(COMPOSE) logs -f --tail=100
ps: ## Show container status
	$(COMPOSE) ps
seed-demo: ## Add placeholder demo users (demo mode only)
	$(COMPOSE) exec api python -m rvcc.cli seed-demo
create-admin: ## Create an extra admin: make create-admin NAME=username
	$(COMPOSE) exec api python -m rvcc.cli create-admin $(NAME)
backup: ## Write a database backup to backups/
	@mkdir -p backups
	$(COMPOSE) exec -T db pg_dump -U rvcc -Fc rvcc > backups/rvcc-$$(date +%Y%m%d-%H%M%S).dump
	@ls -1t backups | head -1
restore: ## Restore a backup: make restore FILE=backups/rvcc-....dump
	@test -n "$(FILE)" || (echo "Usage: make restore FILE=backups/<file>.dump" && exit 1)
	$(COMPOSE) stop api
	$(COMPOSE) exec -T db pg_restore -U rvcc -d rvcc --clean --if-exists --no-owner < $(FILE)
	$(COMPOSE) start api

# ---- development -----------------------------------------------------------
dev-setup: ## Create the Python venv and install web dependencies
	python3 -m venv $(VENV)
	$(VENV)/bin/pip install -e 'apps/api[dev]'
	cd apps/web && npm install
dev-db: ## Start only Postgres for development on port 5432
	docker run -d --name rvcc-dev-db -e POSTGRES_USER=rvcc -e POSTGRES_PASSWORD=rvcc -e POSTGRES_DB=rvcc -p 5432:5432 postgres:16-alpine
	@echo "Create the test database once: docker exec rvcc-dev-db createdb -U rvcc rvcc_test"
dev-api: ## Run the API with reload on :8000
	cd apps/api && $(PY) -m alembic upgrade head && $(PY) -m uvicorn rvcc.asgi:app --reload
dev-web: ## Run the web app with hot reload on :5173 (proxies /api to :8000)
	cd apps/web && npm run dev
test: test-api test-web ## Run all tests
test-api: ## Backend tests (needs the rvcc_test database)
	cd apps/api && $(PY) -m pytest -q
test-web: ## Front-end typecheck and tests
	cd apps/web && npm run typecheck && npm test
