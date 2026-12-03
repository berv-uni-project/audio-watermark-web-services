# Root task runner. Targets are stubs; later tasks fill them in.
# COMPOSE can be set to `podman compose` or `docker-compose`.
COMPOSE ?= docker compose

.PHONY: up down test lint schema migrate deploy

up:
	@echo "stub: $(COMPOSE) up --build (implemented with the compose task)"

down:
	@echo "stub: $(COMPOSE) down (implemented with the compose task)"

test:
	@echo "stub: run backend tests"

lint:
	@echo "stub: run linters"

schema:
	@echo "stub: export the OpenAPI schema"

migrate:
	@echo "stub: run Alembic migrations"

deploy:
	@echo "stub: deploy through infra/"
