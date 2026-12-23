.PHONY: check test run up down

COMPOSE = docker compose -f docker/compose.yaml

check:
	uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest -q

test:
	uv run pytest -q

# make run FLOW=to_hubspot.companies ; make run FLOW=from_hubspot.deals ARGS="--since 2026-01-01T00:00:00Z"
run:
	uv run --env-file .env python -m flows.$(FLOW) $(ARGS)

up:
	$(COMPOSE) up -d --build

down:
	$(COMPOSE) down
