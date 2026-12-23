.PHONY: check test integration validate up dev down

COMPOSE = docker compose --env-file .env -f docker/compose.yaml
COMPOSE_DEV = $(COMPOSE) -f docker/compose.dev.yaml

check:
	uv run ruff check . && uv run mypy && uv run pytest

test:
	uv run pytest

# Against the stack started by `make dev`.
integration:
	mkdir -p var
	port=$$($(COMPOSE_DEV) port sftp 2222) && port=$${port##*:} && \
	$(COMPOSE_DEV) exec -T sftp sh -c 'cat /config/ssh_host_keys/*.pub' \
		| awk -v port="$$port" '{print "[127.0.0.1]:" port " " $$1 " " $$2}' > var/known_hosts && \
	DATABASE_URL="postgresql://sync:$$($(COMPOSE_DEV) exec -T db printenv POSTGRES_PASSWORD)@$$($(COMPOSE_DEV) port db 5432)/sync" \
	SFTP_HOST=127.0.0.1 SFTP_PORT="$$port" SFTP_USERNAME=transport \
	SFTP_PASSWORD="$$($(COMPOSE_DEV) exec -T sftp printenv USER_PASSWORD)" \
	SFTP_PRIVATE_KEY_PATH= SFTP_KNOWN_HOSTS_PATH=var/known_hosts \
	uv run pytest -m integration -v

validate:
	uv run python -m kit validate

up:
	$(COMPOSE) up -d --build --wait

dev:
	$(COMPOSE_DEV) up -d --build --wait

# The deployed stack and the dev one are two Compose projects.
down:
	$(COMPOSE_DEV) down
	$(COMPOSE) down
