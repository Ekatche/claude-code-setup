.PHONY: check test integration validate up dev down

check:
	uv run ruff check . && uv run mypy && uv run pytest

test:
	uv run pytest

integration:
	uv run pytest -m integration

validate:
	uv run python -m kit validate

up:
	@echo "make up: the Docker stack is not there yet" >&2; exit 1

dev:
	@echo "make dev: the Docker stack is not there yet" >&2; exit 1

down:
	@echo "make down: the Docker stack is not there yet" >&2; exit 1
